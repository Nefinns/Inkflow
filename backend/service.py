import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import START
from langgraph.types import Command

from .config import Settings
from .corrections import locate, prepare_patches
from .documents import read_document, text_of
from .providers.base import LLMProvider
from .providers.codex import CodexProvider
from .rag import RagIndex
from .repository import Repository, new_id
from .schemas import AnalysisIn, ApprovalIn, RewriteIn
from .tools import calcular_estadisticas
from .workflow import compile_graph, decision_checkpoint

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
        self.jobs: dict[str, dict] = {}
        settings.checkpoints.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(settings.checkpoints, check_same_thread=False, timeout=10)
        self.checkpointer = SqliteSaver(self.connection)
        self.graph = compile_graph(self.repo, self.provider, self.rag, settings, self.checkpointer)
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="inkflow-revision")

    def close(self):
        self.worker.shutdown(wait=True)
        self.connection.close()

    @staticmethod
    def graph_config(analysis_id: str) -> dict:
        return {"configurable": {"thread_id": analysis_id}, "recursion_limit": 40}

    def status(self, diagnose: bool = False) -> dict:
        status = {"app": "InkFlow Studio", "version": "0.1.0", "rag_ready": self.rag.ready(),
                  "max_upload_bytes": self.settings.upload_bytes,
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
        if not background:
            status = self.provider.status()
            if not status["ready"]:
                raise Unavailable(status.get("hint", "El proveedor no está disponible."))
        analysis_id = new_id()
        self.repo.create_analysis(analysis_id, source["id"], request.mode, request.allowed_changes)
        return {"analysis_id": analysis_id, "source": source, "request": request.model_dump(),
                "status": "running", "cycle": 0, "background_checks": background, "creative_prefix": creative_prefix}

    def start(self, request: AnalysisIn, *, background: bool = False) -> dict:
        if background:
            state = self._initial_state(request, background=True)
            self.graph.update_state(self.graph_config(state["analysis_id"]), state, as_node=START)
            return self._submit(state)
        with self.lock:
            state = self._initial_state(request, background=False)
            analysis_id = state["analysis_id"]
            self.graph.invoke(state, self.graph_config(analysis_id))
            return self.analysis(analysis_id)

    def _snapshot(self, analysis_id: str) -> dict:
        snapshot = self.graph.get_state(self.graph_config(analysis_id))
        if not snapshot.values:
            raise KeyError("Análisis desconocido o sin checkpoint.")
        return {**snapshot.values, "recoverable": bool(snapshot.next and not snapshot.interrupts)}

    def analysis(self, analysis_id: str) -> dict:
        with self.jobs_lock:
            job = self.jobs.get(analysis_id)
            state = self._snapshot(analysis_id)
            if job:
                return {**state, "status": job["status"], "recoverable": False, "background_active": True}
        if state["status"] == "running" and state["recoverable"]:
            state["status"] = "interrupted"
        return state

    def active(self) -> list[dict]:
        with self.jobs_lock:
            return [job.copy() for job in self.jobs.values()]

    def open_manual_review(self, analysis_id: str) -> dict:
        with self.lock:
            state = self.analysis(analysis_id)
            if state.get("manual_origin") and state.get("phase") == "decisiones" and not state.get("background_active"):
                return state
            if (state["request"]["mode"] != "controlada" or state["status"] != "failed" or
                    not state.get("status_message", "").startswith("supervision ·")):
                raise Conflict("La revisión manual requiere una edición controlada detenida por el supervisor.")
            paragraphs = {row["id"]: row["text"] for row in state["source"]["paragraphs"]}
            observations = [{**item, "applicable": locate(item, paragraphs) is not None}
                            for item in state.get("observations", [])]
            if not any(item["applicable"] for item in observations):
                raise Conflict("No hay propuestas que coincidan de forma inequívoca con el manuscrito original.")
            config = self.graph_config(analysis_id)
            self.graph.update_state(
                config,
                {**decision_checkpoint({**state, "observations": observations}), "observations": observations,
                 "manual_origin": state["status_message"], "canon_candidates": []},
                as_node="control_pending",
            )
            self.graph.invoke(None, config)
            return self.analysis(analysis_id)

    def _submit(self, state: dict, decision: ApprovalIn | RewriteIn | None = None) -> dict:
        analysis_id = state["analysis_id"]
        job = {"analysis_id": analysis_id, "title": state["source"]["title"],
               "mode": state["request"]["mode"], "status": "queued"}
        with self.jobs_lock:
            if analysis_id in self.jobs:
                raise Conflict("La revisión ya tiene una operación en curso.")
            self.jobs[analysis_id] = job
            try:
                self.worker.submit(self._run_background, analysis_id, decision)
            except RuntimeError as exc:
                del self.jobs[analysis_id]
                raise Unavailable("El ejecutor de revisiones se está cerrando.") from exc
            return job.copy()

    def _run_background(self, analysis_id: str, decision: ApprovalIn | RewriteIn | None) -> None:
        try:
            with self.lock:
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
            prepare_patches(state["source"]["paragraphs"], state["observations"], payload["decisions"])
        if decision.approve and phase == "final":
            valid_ids = {item["id"] for item in state["canon_candidates"]}
            if not set(payload["canon_ids"]) <= valid_ids:
                raise ValueError("Seleccionaste una entrada de canon desconocida.")
        return Command(resume=payload)

    def resume(self, analysis_id: str, decision: ApprovalIn | RewriteIn, *, background: bool = False) -> dict:
        if background:
            state = self.analysis(analysis_id)
            self._resume_command(state, decision)
            return self._submit(state, decision)
        with self.lock:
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
        with self.lock:
            if not self.analysis(analysis_id)["recoverable"]:
                raise Conflict("Esta ejecución no tiene una operación de recuperación pendiente.")
            try:
                self.graph.invoke(None, self.graph_config(analysis_id))
            except Exception as exc:
                raise Unavailable("La ejecución sigue interrumpida. Revisa la dependencia local y vuelve a intentar.") from exc
            return self.analysis(analysis_id)
