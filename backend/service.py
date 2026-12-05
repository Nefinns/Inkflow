import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from weakref import WeakValueDictionary

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import START
from langgraph.types import Command

from .config import Settings
from .corrections import OverlapError, catalog_target, creative_selection, creative_source_links, locate, matching_ranges, prepare_patches, stable_hash
from .documents import read_document, text_of
from .providers.base import LLMProvider
from .providers.codex import CodexProvider
from .rag import RagIndex
from .repository import Repository, new_id
from .schemas import AnalysisIn, ApprovalIn, CanonApprovalIn, ManualProposalIn, RewriteIn
from .tools import calcular_estadisticas, split_at_words
from .workflow import ROLES, compile_graph, decision_checkpoint, distinct_reports, narrative_candidates, report_observations

logger = logging.getLogger(__name__)


class Conflict(ValueError):
    """La operación no coincide con la fase o el candidato vigente."""


class Unavailable(RuntimeError):
    """El proveedor no está listo o falló una dependencia operativa."""


class Service:
    def __init__(self, settings: Settings, provider: LLMProvider | None = None, rag=None):
        self.settings = settings
        self.repo = Repository(settings.database)
        self.repo.initialize()
        if provider is None and (settings.provider != "codex" or settings.auth_mode != "chatgpt"):
            raise ValueError("Esta versión local requiere LLM_PROVIDER=codex y CODEX_AUTH_MODE=chatgpt.")
        self.provider = provider or CodexProvider(settings)
        self.rag = rag or RagIndex(settings, self.repo)
        self.lock = Lock()
        self.jobs_lock = Lock()
        self.analysis_locks = WeakValueDictionary()
        self.jobs: dict[str, dict] = {}
        settings.checkpoints.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(settings.checkpoints, check_same_thread=False, timeout=10)
        self.checkpointer = SqliteSaver(self.connection)
        self.graph = compile_graph(self.repo, self.provider, self.rag, settings, self.checkpointer, self._agent_progress)
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="inkflow-revision")

    def _analysis_lock(self, analysis_id: str):
        with self.jobs_lock:
            lock = self.analysis_locks.get(analysis_id)
            if lock is None:
                lock = Lock()
                self.analysis_locks[analysis_id] = lock
            return lock

    def close(self):
        self.worker.shutdown(wait=True)
        self.connection.close()

    @staticmethod
    def graph_config(analysis_id: str) -> dict:
        return {"configurable": {"thread_id": analysis_id}, "recursion_limit": 40}

    def status(self, diagnose: bool = False) -> dict:
        status = {"app": "InkFlow Studio", "version": "0.1.0", "rag_ready": self.rag.ready(),
                  "max_upload_bytes": self.settings.upload_bytes, "configured_model": self.settings.model,
                  "max_words": self.settings.words, "max_creative_words": self.settings.creative_words}
        if diagnose:
            status["llm"] = self.provider.status()
        return status

    def load(self, project_id: str, title: str, language: str, filename: str, data: bytes, keep_original: bool) -> dict:
        rows, warnings = read_document(filename, data, self.settings.upload_bytes)
        count = calcular_estadisticas(text_of(rows))["palabras"]
        if count > self.settings.words:
            raise ValueError(f"El documento tiene {count} palabras. El máximo es {self.settings.words}.")
        return self.repo.import_manuscript(project_id, title, language, filename, data if keep_original else None, rows, warnings)

    def _initial_state(self, request: AnalysisIn, *, background: bool) -> dict:
        if request.auto_rewrite and request.mode != "creativa":
            raise ValueError("La corrección automática requiere edición creativa.")
        source = self.repo.version(request.source_version_id)
        creative_prefix = None
        if request.mode == "creativa":
            words = calcular_estadisticas(text_of(source["paragraphs"]))["palabras"]
            if words > self.settings.creative_words:
                if not request.allow_creative_prefix:
                    raise ValueError(f"Confirma que deseas editar solo las primeras {self.settings.creative_words} palabras.")
                creative_prefix = self.settings.creative_words
            if not request.allowed_changes:
                raise ValueError("Selecciona al menos una categoría de cambio creativo.")
        if not self.rag.ready():
            raise Unavailable("Inicializa RAG con python -m scripts.build_rag.")
        model = request.model or self.settings.model
        if not background:
            status = self.provider.status()
            if not status["ready"]:
                raise Unavailable(status.get("hint", "El proveedor no está disponible."))
            model = model or status.get("default_model")
            if model and model not in status.get("models", []):
                raise ValueError(f"El modelo {model} no está disponible para esta cuenta.")
        analysis_id = new_id()
        self.repo.create_analysis(analysis_id, source["id"], request.mode, request.allowed_changes)
        return {"analysis_id": analysis_id, "source": source, "request": request.model_dump(),
                "status": "running", "cycle": 0, "background_checks": background, "creative_prefix": creative_prefix, "resolved_model": model}

    def start(self, request: AnalysisIn, *, background: bool = False) -> dict:
        if background:
            state = self._initial_state(request, background=True)
            self.graph.update_state(self.graph_config(state["analysis_id"]), state, as_node=START)
            return self._submit(state)
        with self.lock:
            state = self._initial_state(request, background=False)
            analysis_id = state["analysis_id"]
            with self._analysis_lock(analysis_id):
                self.graph.invoke(state, self.graph_config(analysis_id))
                return self.analysis(analysis_id)

    def _snapshot(self, analysis_id: str) -> dict:
        snapshot = self.graph.get_state(self.graph_config(analysis_id))
        if not snapshot.values:
            raise KeyError("Análisis desconocido o sin checkpoint.")
        return {**snapshot.values, "recoverable": bool(snapshot.next and not snapshot.interrupts),
                "pending_nodes": list(snapshot.next)}

    def analysis(self, analysis_id: str) -> dict:
        with self.jobs_lock:
            job = self.jobs.get(analysis_id)
            state = self._snapshot(analysis_id)
            if job:
                return {**state, "status": job["status"], "recoverable": False, "background_active": True}
        if state["status"] == "running" and state["recoverable"]:
            state["status"] = "interrupted"
        paragraphs = {row["id"]: row["text"] for row in state["source"]["paragraphs"]}
        early_nodes = {"initialize", "review", "supervise", "repair_review", "fail_review", "control_pending",
                       "creative", "repair_creative"}
        early_stop = state["status"] == "failed" or (
            state["status"] == "interrupted" and set(state["pending_nodes"]) <= early_nodes
        )
        pending_manual_gate = (state.get("phase") == "decisiones" and state["recoverable"]
                               and state["pending_nodes"] == ["control_gate"])
        if pending_manual_gate:
            state["manual_available"] = True
        if early_stop and paragraphs:
            state["manual_available"] = True
            reports = dict(state.get("results", {}))
            references = {item["id"]: item for item in state.get("references", [])}
            saved = self.repo.review_reports(analysis_id, state["cycle"])
            for role in ROLES:
                if role in saved:
                    report, refs = saved[role]
                    reports[role] = report
                    references.update((ref["id"], ref) for ref in refs)
            state.update(results=reports, references=list(references.values()))
            if not state.get("observations") or (saved and "review" in state["pending_nodes"]):
                evidence_ids = references.keys() | {ref["id"] for ref in state.get("rag", [])}
                distinct = distinct_reports(reports, paragraphs, state["request"]["verify_real_world"])
                state["observations"] = report_observations(distinct, paragraphs, evidence_ids)
        if state.get("creative_prefix") is not None:
            scoped, _, _ = split_at_words(state["source"]["paragraphs"], state["creative_prefix"])
            paragraphs = {row["id"]: row["text"] for row in scoped}
        facts = state.get("canon_candidates") or narrative_candidates(state.get("results", {}), paragraphs)
        if facts:
            state["bible_candidates"] = facts
            state["bible_hash"] = stable_hash([analysis_id, state["source"]["content_hash"], facts])
        if state.get("phase") == "decisiones" or state.get("manual_available"):
            locations = {}
            for item in state.get("observations", []):
                text = paragraphs.get(item["paragraph_id"])
                original = item["original"]
                if (not item.get("catalog_field") and text is not None and original is not None
                        and item["replacement"] is not None and original != item["replacement"]):
                    found = locate(item, paragraphs)
                    matches = [found] if found is not None else matching_ranges(text, original)
                    locations[item["id"]] = [{"start": start, "end": end, "text": text[start:end]}
                                             for start, end in matches]
            state["correction_locations"] = locations
            if any(item["category"] == "publicacion" for item in state.get("observations", [])):
                current = self.repo.version(state["source"]["id"])
                state["catalog_title"] = current["title"]
                fields = {}
                for item in state["observations"]:
                    target = catalog_target(item, state["source"])
                    if target and current[target[0]] == item["original"]:
                        fields[item["id"]] = target[0]
                state["catalog_fields"] = fields
                state["catalog_proposals"] = [key for key, field in fields.items() if field == "title"]
        if state["request"]["mode"] == "controlada" and (state.get("phase") == "final" or state["status"] == "completed"):
            decided = {item["proposal_id"] for item in state.get("decisions", [])}
            state["continue_available"] = state.get("phase") == "final" or any(
                item["id"] not in decided for item in state.get("observations", [])
            )
        if state["request"]["mode"] == "creativa" and state.get("diff"):
            state["creative_sources"] = creative_source_links(state)
        return state

    def _agent_progress(self, analysis_id, role, phase, cycle, status, latency_ms=None) -> None:
        with self.jobs_lock:
            job = self.jobs.get(analysis_id)
            if job is not None:
                key = (cycle, phase, role)
                job["agents"][key] = {"cycle": cycle, "phase": phase, "role": role,
                                      "status": status, "latency_ms": latency_ms}

    def active(self) -> list[dict]:
        with self.jobs_lock:
            return [{**job, "agents": list(job["agents"].values())} for job in self.jobs.values()]

    def open_manual_review(self, analysis_id: str) -> dict:
        with self._analysis_lock(analysis_id):
            state = self.analysis(analysis_id)
            if state.get("manual_available") and state.get("phase") == "decisiones" and state["recoverable"]:
                self.graph.invoke(None, self.graph_config(analysis_id))
                return self.analysis(analysis_id)
            if state.get("manual_origin") and state.get("phase") == "decisiones" and not state.get("background_active"):
                return state
            if not state.get("manual_available"):
                raise Conflict("La revisión manual requiere una ejecución detenida antes de la aprobación.")
            paragraphs = {row["id"]: row["text"] for row in state["source"]["paragraphs"]}
            observations = [{**item, "applicable": locate(item, paragraphs) is not None}
                            for item in state.get("observations", [])]
            manual = {key: state[key] for key in ("source", "request", "cycle", "results", "references",
                                                  "statistics", "rag", "supervisor", "resolved_model") if key in state}
            manual.update(analysis_id=analysis_id, observations=observations,
                          manual_origin=state.get("status_message") or "La ejecución se interrumpió antes de terminar.",
                          canon_candidates=state.get("bible_candidates", []))
            if state["request"]["mode"] != "controlada":
                identifier = stable_hash(["manual", analysis_id])[:32]
                if self.graph.get_state(self.graph_config(identifier)).values:
                    return self.analysis(identifier)
                with self.repo.connect(write=True) as db:
                    db.execute("INSERT OR IGNORE INTO analysis(id,source_version_id,mode) VALUES (?,?,'controlada')",
                               (identifier, state["source"]["id"]))
                manual.update(analysis_id=identifier, continued_from=analysis_id,
                              request={**state["request"], "mode": "controlada", "allowed_changes": []})
            config = self.graph_config(manual["analysis_id"])
            self.graph.update_state(config, {**manual, **decision_checkpoint(manual)}, as_node="control_pending")
            self.graph.invoke(None, config)
            return self.analysis(manual["analysis_id"])

    def add_manual_proposal(self, analysis_id: str, proposal: ManualProposalIn) -> dict:
        with self._analysis_lock(analysis_id):
            state = self.analysis(analysis_id)
            if (state.get("phase") != "decisiones" or state.get("background_active") or state.get("recoverable")
                    or state.get("approval_hash") != proposal.approval_hash):
                raise Conflict("La revisión cambió. Recarga antes de agregar la corrección.")
            paragraph = next((row["text"] for row in state["source"]["paragraphs"]
                              if row["id"] == proposal.paragraph_id), None)
            if paragraph is None:
                raise ValueError("Elige un párrafo del manuscrito.")
            if proposal.original == proposal.replacement:
                raise ValueError("El fragmento y el reemplazo son idénticos.")
            start = proposal.position
            if start is None:
                start = paragraph.find(proposal.original)
                if start < 0 or paragraph.find(proposal.original, start + 1) >= 0:
                    raise ValueError("Elige una aparición exacta del fragmento.")
            if not paragraph.startswith(proposal.original, start):
                raise ValueError("El fragmento no coincide con esa posición del manuscrito.")
            observations = list(state["observations"])
            if len(observations) >= 200:
                raise ValueError("Esta revisión alcanzó el límite de 200 propuestas.")
            observations.append({"id": "MAN-" + new_id(), "agent": "autor", "category": "manual",
                                 "paragraph_id": proposal.paragraph_id, "original": proposal.original,
                                 "replacement": proposal.replacement, "start": start, "applicable": True,
                                 "description": "Corrección del autor", "explanation": "Propuesta manual del autor.",
                                 "severity": "baja", "evidence_ids": []})
            config = self.graph_config(analysis_id)
            updated = {**state, "observations": observations}
            self.graph.update_state(config, {**decision_checkpoint(updated), "observations": observations},
                                    as_node="control_pending")
            self.graph.invoke(None, config)
            return self.analysis(analysis_id)

    def continue_review(self, analysis_id: str) -> dict:
        with self._analysis_lock(analysis_id):
            state = self.analysis(analysis_id)
            if not state.get("continue_available") or state.get("recoverable"):
                raise Conflict("La ejecución no tiene propuestas pendientes para continuar.")
            source = state["source"]
            identifier = new_id()
            self.repo.create_analysis(identifier, source["id"], "controlada", state["request"]["allowed_changes"])
            copied = {key: state[key] for key in (
                "source", "request", "cycle", "observations", "canon_candidates", "results", "references",
                "rag", "statistics", "supervisor", "resolved_model", "decisions", "manual_origin", "review_notice"
            ) if key in state}
            copied.update(analysis_id=identifier, continued_from=analysis_id,
                          canon_candidates=state.get("bible_candidates", []))
            copied.update(decision_checkpoint(copied))
            config = self.graph_config(identifier)
            self.graph.update_state(config, copied, as_node="control_pending")
            self.graph.invoke(None, config)
            return self.analysis(identifier)

    def approve_canon(self, analysis_id: str, approval: CanonApprovalIn) -> dict:
        state = self.analysis(analysis_id)
        if approval.candidates_hash != state.get("bible_hash"):
            raise Conflict("Los hechos detectados cambiaron. Recarga la ejecución.")
        wanted = set(approval.canon_ids)
        candidates = {item["id"]: item["fact"] for item in state["bible_candidates"]}
        if not wanted <= candidates.keys():
            raise ValueError("Seleccionaste un hecho de canon desconocido.")
        facts = [candidates[key] for key in sorted(wanted)]
        approval_id = self.repo.authorize_canon_review(state, facts)
        return self.repo.save_canon(state["source"]["project_id"], facts, approval_id)

    def _control_selection(self, analysis_id: str, selection: ApprovalIn) -> dict:
        state = self.analysis(analysis_id)
        if (state["request"]["mode"] != "controlada" or selection.phase != "decisiones" or not selection.approve
                or state.get("phase") != selection.phase or state.get("background_active")
                or selection.approval_hash != state.get("approval_hash")):
            raise Conflict("La selección de correcciones ya no corresponde a esta revisión.")
        return state

    def validate_control(self, analysis_id: str, selection: ApprovalIn, *, bulk=False) -> dict:
        state = self._control_selection(analysis_id, selection)
        rows, observations = state["source"]["paragraphs"], state["observations"]
        decisions = [decision.model_dump() for decision in selection.decisions]
        prepare_patches(rows, observations, decisions, state["source"])
        added, skipped = [], []
        if bulk:
            decided = {decision["proposal_id"] for decision in decisions}
            for item in observations:
                key = item["id"]
                positions = state["correction_locations"].get(key, [])
                if key in decided or key in state.get("catalog_fields", {}) or len(positions) != 1:
                    continue
                decision = {"proposal_id": key, "action": "aprobar", "position": positions[0]["start"]}
                try:
                    prepare_patches(rows, observations, [*decisions, *added, decision], state["source"])
                except OverlapError as exc:
                    skipped.append(str(exc))
                else:
                    added.append(decision)
        return {"added": added, "skipped": skipped}

    def draft_control(self, analysis_id: str, selection: ApprovalIn) -> dict:
        state = self._control_selection(analysis_id, selection)
        skipped = []
        candidate = prepare_patches(state["source"]["paragraphs"], state["observations"],
                                    [decision.model_dump() for decision in selection.decisions], state["source"],
                                    skipped_overlaps=skipped)
        if candidate == state["source"]["paragraphs"]:
            raise ValueError("Elige al menos una corrección que cambie el texto.")
        return {**state, "candidate": candidate, "skipped_overlaps": skipped}

    def draft_creative(self, analysis_id: str, selection: ApprovalIn) -> dict:
        state = self.analysis(analysis_id)
        if (state["request"]["mode"] != "creativa" or selection.phase != "final" or not selection.approve
                or state.get("phase") != "final" or state.get("background_active")
                or selection.approval_hash != state.get("approval_hash")):
            raise Conflict("La selección creativa ya no corresponde a esta revisión.")
        candidate, diff = creative_selection(state, selection.creative_diff_ids)
        return {**state, "candidate": candidate, "diff": diff}

    def _submit(self, state: dict, decision: ApprovalIn | RewriteIn | None = None) -> dict:
        analysis_id = state["analysis_id"]
        job = {"analysis_id": analysis_id, "title": state["source"]["title"],
               "mode": state["request"]["mode"], "status": "queued", "agents": {}}
        with self.jobs_lock:
            if analysis_id in self.jobs:
                raise Conflict("La revisión ya tiene una operación en curso.")
            self.jobs[analysis_id] = job
            try:
                self.worker.submit(self._run_background, analysis_id, decision)
            except RuntimeError as exc:
                del self.jobs[analysis_id]
                raise Unavailable("El ejecutor de revisiones se está cerrando.") from exc
            return {**job, "agents": []}

    def _run_background(self, analysis_id: str, decision: ApprovalIn | RewriteIn | None) -> None:
        try:
            with self.lock, self._analysis_lock(analysis_id):
                with self.jobs_lock:
                    self.jobs[analysis_id]["status"] = "running"
                state = self._snapshot(analysis_id)
                if decision is None and not state["recoverable"]:
                    raise Conflict("El checkpoint ya avanzó.")
                command = self._resume_command(state, decision) if decision is not None else None
                self.graph.invoke(command, self.graph_config(analysis_id))
        except Exception as exc:
            logger.warning("Análisis %s interrumpido: %s", analysis_id, type(exc).__name__)
        finally:
            with self.jobs_lock:
                self.jobs.pop(analysis_id, None)

    def _resume_command(self, state: dict, decision: ApprovalIn | RewriteIn) -> Command:
        phase = decision.phase if isinstance(decision, ApprovalIn) else "creativa"
        if state.get("background_active") or phase != state.get("phase") or decision.approval_hash != state.get("approval_hash"):
            raise Conflict("La revisión avanzó o tiene una operación en curso. Recarga y vuelve a confirmar.")
        payload = decision.model_dump()
        if decision.approve and phase == "decisiones":
            prepare_patches(state["source"]["paragraphs"], state["observations"], payload["decisions"], state["source"])
        if decision.approve and phase in {"final", "decisiones"}:
            decisions = state.get("decisions", []) if phase == "final" else payload["decisions"]
            catalog = [item for item in decisions if item["action"] == "catalogo"]
            if catalog:
                current = self.repo.version(state["source"]["id"])
                for item in catalog:
                    if current[item.get("catalog_field") or "title"] not in {item["anchor"], item["replacement"]}:
                        raise Conflict("La ficha del catálogo cambió. Continúa la revisión y ajusta esa decisión.")
        if decision.approve and phase == "final":
            if payload.get("creative_diff_ids") is not None:
                if state["request"]["mode"] != "creativa":
                    raise ValueError("La selección por grupos solo pertenece a una edición creativa.")
                creative_selection(state, payload["creative_diff_ids"])
            valid_ids = {item["id"] for item in state["canon_candidates"]}
            if not set(payload["canon_ids"]) <= valid_ids:
                raise ValueError("Seleccionaste una entrada de canon desconocida.")
        return Command(resume=payload)

    def resume(self, analysis_id: str, decision: ApprovalIn | RewriteIn, *, background: bool = False) -> dict:
        if background:
            state = self.analysis(analysis_id)
            self._resume_command(state, decision)
            return self._submit(state, decision)
        with self.lock, self._analysis_lock(analysis_id):
            state = self.analysis(analysis_id)
            command = self._resume_command(state, decision)
            try:
                self.graph.invoke(command, self.graph_config(analysis_id))
            except Exception as exc:
                if self.analysis(analysis_id)["recoverable"]:
                    raise Unavailable("La ejecución quedó interrumpida. Puedes reanudarla desde la revisión.") from exc
                raise
            return self.analysis(analysis_id)

    def recover(self, analysis_id: str, *, background: bool = False) -> dict:
        if background:
            state = self.analysis(analysis_id)
            if not state["recoverable"]:
                raise Conflict("Esta ejecución no tiene una operación de recuperación pendiente.")
            return self._submit(state)
        with self.lock, self._analysis_lock(analysis_id):
            if not self.analysis(analysis_id)["recoverable"]:
                raise Conflict("Esta ejecución no tiene una operación de recuperación pendiente.")
            try:
                self.graph.invoke(None, self.graph_config(analysis_id))
            except Exception as exc:
                raise Unavailable("La ejecución sigue interrumpida. Revisa la dependencia local y vuelve a intentar.") from exc
            return self.analysis(analysis_id)
