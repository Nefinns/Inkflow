"""Flujo editorial con checkpoints e interrupciones reales de LangGraph."""
import logging
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .corrections import catalog_target, creative_selection, differences, locate, prepare_patches, stable_hash
from .documents import number_rows, text_of, text_rows
from .mcp_servers.client import call_server
from .providers.base import LLMProvider, ProviderError
from .rag import RagIndex
from .repository import Repository
from .schemas import CreativeReport, CreativeText, EditorialResult, Plan, Verdict
from .tools import calcular_estadisticas, split_at_words

logger = logging.getLogger("uvicorn.error")

ROLES = ("coordinador", "editor", "narrativo", "editorial")
ROLE_PROMPTS = {
    "coordinador": "Define hasta tres prioridades breves de revisión según género y alcance. No reescribas.",
    "editor": ("Revisa gramática, ortografía, puntuación y tipografía. Prioriza hasta {edits} propuestas claras y "
               "relevantes según el plan. Evita preferencias de estilo, propuestas duplicadas o que se solapen. "
               "Solicita en paralelo calcular_estadisticas y detectar_repeticiones una vez cada una, sin enviar el texto a las herramientas. "
               "Usa la coincidencia literal más corta que deje el pasaje correcto, el ID, el offset Unicode si lo "
               "conoces y una frase de justificación. Incluye canon vacío. No reescribas la obra."),
    "narrativo": ("Revisa continuidad, contradicciones y canon. Da hasta {notes} observaciones con citas breves y "
                  "hasta {facts} hechos nuevos explícitos. Deja las ambigüedades como consultas; omite correcciones de "
                  "gramática y estilo. Llama una vez a consultar_canon con project_id y limite=12, una vez a buscar_menciones "
                  "con las entidades relevantes sin enviar párrafos y a comparar_atributos solo si encontraste valores "
                  "en disputa. Cuando sean independientes, solicita consultar_canon y buscar_menciones en paralelo. "
                  "Si se habilitó Wikimedia, verifica solo el hecho público más importante. Si buscas un artículo, consulta el resultado pertinente con consultar_referencia antes de afirmarlo. "
                  "Envía solo términos públicos breves, nunca citas del manuscrito ni datos personales. "
                  "Usa evidence_ids WIKI- seguido del identificador numérico de página de la referencia consultada."),
    "editorial": ("Para corregir título, autor o sinopsis usa catalog_field title, author o description, respectivamente. "
                  "Incluye el valor original completo tal como aparece en los metadatos y el reemplazo completo. "
                  "No inventes un nombre de autor ni atribuyas la obra a otra persona. Usa null para catalog_field en "
                  "sugerencias sobre el manuscrito. Llama a validar_estructura sin enviar el texto y a validar_metadatos. Revisa preparación "
                  "editorial y metadatos. Da hasta {publishing} observaciones breves y cita solo IDs de la evidencia RAG. "
                  "Incluye canon vacío."),
}
ROLE_TOOLS = {
    "coordinador": {},
    "editor": {"editorial": ("calcular_estadisticas", "detectar_repeticiones")},
    "narrativo": {"editorial": ("buscar_menciones", "comparar_atributos"), "canon": ("consultar_canon",)},
    "editorial": {"editorial": ("validar_estructura", "validar_metadatos")},
}


class State(TypedDict, total=False):
    analysis_id: str
    resolved_model: str | None
    source: dict
    request: dict
    status: str
    status_message: str
    cycle: int
    phase: str | None
    approval_hash: str | None
    results: dict
    references: list[dict]
    rag: list[dict]
    statistics: dict
    supervisor: dict
    observations: list[dict]
    canon_candidates: list[dict]
    selected_canon: list[dict]
    decisions: list[dict]
    candidate: list[dict]
    diff: list[dict]
    report: dict
    final_version_id: str | None
    background_checks: bool
    creative_prefix: int | None
    creative_draft: dict | None
    manual_origin: str
    continued_from: str
    review_notice: str
    review_errors: dict
    creative_selected_ids: list[str]


def state_error(code: str, message: str) -> dict:
    return {"status": "failed", "status_message": f"{code} · {message}", "phase": None, "approval_hash": None}


def decision_checkpoint(state: dict) -> dict:
    phase = "decisiones"
    payload = [state["source"]["content_hash"], state["observations"]]
    return {"status": "awaiting_decisiones", "phase": phase, "status_message": "",
            "approval_hash": stable_hash({"phase": phase, "id": state["analysis_id"], "payload": payload})}


def distinct_reports(results: dict, paragraphs: dict[str, str], verify_real_world: bool) -> dict:
    """Retira operaciones idénticas y conserva alternativas que requieren una decisión."""
    reports = dict(results)
    seen_patches = set()
    for role in ROLES[1:]:
        if role not in results:
            continue
        result = results[role]
        unique = []
        for observation in result["observations"]:
            if observation["category"] == "factual" and not verify_real_world:
                continue
            if (location := locate(observation, paragraphs)) is not None:
                key = (observation["paragraph_id"], location, observation["replacement"])
                if key in seen_patches:
                    continue
                seen_patches.add(key)
            unique.append(observation)
        reports[role] = {**result, "observations": unique}
    return reports


def report_observations(reports: dict, paragraphs: dict[str, str], evidence_ids: set[str]) -> list[dict]:
    observations = []
    for role in ROLES[1:]:
        for item in reports.get(role, {}).get("observations", []):
            evidence = [value for value in item["evidence_ids"] if value in evidence_ids]
            if item["category"] == "factual" and not any(value.startswith("WIKI-") for value in evidence):
                item = {**item, "original": None, "replacement": None, "start": None,
                        "explanation": "Pendiente de verificación externa. " + item["explanation"]}
            observations.append({
                **item, "agent": role, "id": f"COR-{len(observations) + 1:03}",
                "evidence_ids": evidence,
                "applicable": locate(item, paragraphs) is not None,
            })
    return observations


def narrative_candidates(results: dict, paragraphs: dict[str, str]) -> list[dict]:
    candidates, seen = [], set()
    for fact in results.get("narrativo", {}).get("canon", []):
        key = stable_hash(fact)
        if fact["paragraph_id"] in paragraphs and key not in seen:
            candidates.append({"id": f"CAN-{len(candidates) + 1:03}", "fact": fact})
            seen.add(key)
    return candidates


def compile_graph(repository: Repository, provider: LLMProvider, rag: RagIndex, settings, checkpointer, on_progress=None):
    def infer(state: State, role, phase, instructions, context, schema, tools=None):
        start = monotonic()
        logger.info("InkFlow %s · inicio · %s/%s · ciclo %s", state["analysis_id"][:8], role, phase, state["cycle"])
        entry: dict = {}
        if on_progress:
            on_progress(state["analysis_id"], role, phase, state["cycle"], "running")
        try:
            result = provider.infer(role=role, instructions=instructions, context=context, schema=schema,
                                    project_id=state["source"]["project_id"], tools=tools or {},
                                    model=state.get("resolved_model") or state["request"].get("model"))
            entry = {**result.trace, "status": "ok"}
            return result.data, result.references
        except ProviderError as exc:
            entry = {**exc.trace, "status": "error", "error_code": exc.code}
            raise
        finally:
            logger.info("InkFlow %s · fin · %s/%s · %.1f s · %s", state["analysis_id"][:8], role, phase, monotonic() - start,
                        entry.get("error_code", entry.get("status", "error")))
            duration = (monotonic() - start) * 1000
            repository.trace(state["analysis_id"], role, phase, state["cycle"],
                             {"status": "error", **entry, "latency_ms": duration})
            if on_progress:
                on_progress(state["analysis_id"], role, phase, state["cycle"],
                            entry.get("status", "error"), duration)

    def initialize(state: State):
        source = state["source"]
        model = state.get("resolved_model") or state["request"].get("model")
        if state.get("background_checks"):
            status = provider.status()
            if not status["ready"]:
                return state_error("codex_sesion", status.get("hint", "El proveedor no está disponible."))
            model = model or settings.model or status.get("default_model")
            if model and model not in status.get("models", []):
                return state_error("codex_modelo", f"El modelo {model} no está disponible para esta cuenta.")
        query = (f"Revisión editorial en español de {source['genre']}: gramática, estilo, canon, "
                 f"continuidad y preparación para publicación. Modalidad {state['request']['mode']}.")
        try:
            evidence = rag.search(query, state["analysis_id"])
        except (FileNotFoundError, OSError, ValueError) as exc:
            return state_error("rag_no_disponible", f"Inicializa o reconstruye el índice RAG ({type(exc).__name__}).")
        return {"rag": evidence, "resolved_model": model, "statistics": calcular_estadisticas(text_of(source["paragraphs"]))}

    def scoped_rows(state: State) -> tuple[list[dict], list[dict], bool]:
        rows = state["source"]["paragraphs"]
        limit = state.get("creative_prefix")
        return split_at_words(rows, limit) if limit is not None else (rows, [], False)

    def review(state: State):
        results = dict(state.get("results", {}))
        references = dict((ref["id"], ref) for ref in state.get("references", []))
        previous = state.get("supervisor", {})
        repair = set(previous.get("roles_to_repair", []))
        controlled = state["request"]["mode"] == "controlada"
        roles = [role for role in ROLES if role not in results or (not controlled and role in repair)]
        source = state["source"]
        rows, _, _ = scoped_rows(state)
        passages = [{"id": row["id"], "text": row["text"],
                     **({"heading": row["heading"]} if row["heading"] else {})} for row in rows]
        guides = [{key: guide[key] for key in ("id", "document", "excerpt") if key in guide} for guide in state["rag"]]
        context = {"project_id": source["project_id"], "paragraphs": passages,
                   "metadata": {k: source[k] for k in ("title", "author", "genre", "language", "description")},
                   "options": state["request"], "evidence_rag": guides}
        # Son máximos de salida, nunca objetivos que obliguen a inventar hallazgos.
        words = sum(len(row["text"].split()) for row in rows)
        units = max(1, (words + 499) // 500)
        limits = {"edits": min(18, 6 * units), "notes": min(6, 3 * units),
                  "facts": min(8, 4 * units), "publishing": min(8, 3 * units)}
        saved = repository.review_reports(state["analysis_id"], state["cycle"])

        def run_role(role, plan):
            if role in saved:
                return saved[role]
            role_context = context
            if role == "coordinador":
                outline = [{"id": row["id"], "text": row["text"][:120]} for row in rows if row.get("heading")][:20]
                opening = "\n".join(row["text"][:800] for row in rows[:2])[:1200]
                role_context = {key: val for key, val in context.items() if key != "paragraphs"}
                stats = {key: val for key, val in state.get("statistics", {}).items() if key != "longitudes_parrafos"}
                role_context.update(outline=outline, excerpt=opening, statistics=stats)
            if role == "editorial":
                role_context = {**context, "_editorial_rows": passages,
                                "paragraphs": [passage for passage in passages if passage.get("heading")],
                                "excerpt": " ".join(row["text"][:350] for row in rows[:2])}
            elif role == "narrativo":
                role_context = {**context, "metadata": {key: context["metadata"][key]
                                                      for key in ("title", "genre", "language")}}
            tools = ROLE_TOOLS[role].copy()
            if role == "narrativo" and state["request"]["verify_real_world"]:
                tools["wikimedia"] = ("buscar_referencias", "consultar_referencia")
            instructions = ROLE_PROMPTS[role].format(**limits)
            if role in {"editor", "narrativo"}:
                instructions += " Devuelve catalog_field como null para cada observación."
            if role == "narrativo" and state["cycle"] and state.get("references"):
                role_context = {**role_context, "prior_references": state["references"]}
                instructions += (" Reutiliza la referencia identificada cuando ya sustente el hecho. "
                                 "Consulta Wikimedia otra vez solo si falta evidencia pertinente.")
            if state["cycle"] and role in results:
                instructions += (" Corrige solo lo señalado para tu rol por el supervisor. Devuelve el informe "
                                 "actualizado y conserva las observaciones del informe previo que sigan siendo válidas.")
                role_context = {**role_context, "previous_result": results[role]}
            report, refs = infer(state, role, "review", instructions,
                                 {**role_context, "plan": plan, "feedback": previous.get("feedback")},
                                 Plan if role == "coordinador" else EditorialResult, tools)
            repository.save_review_report(state["analysis_id"], state["cycle"], role, report, refs)
            return report, refs

        failures = {}
        if "coordinador" in roles:
            try:
                results["coordinador"], _ = run_role("coordinador", results.get("coordinador"))
            except ProviderError as exc:
                failures["coordinador"] = exc
        if not failures:
            specialists = [role for role in roles if role != "coordinador"]
            plan = results.get("coordinador")
            if specialists:
                with ThreadPoolExecutor(max_workers=settings.review_workers) as pool:
                    futures = {role: pool.submit(run_role, role, plan) for role in specialists}
                    for role, future in futures.items():
                        try:
                            result, found = future.result()
                        except ProviderError as exc:
                            failures[role] = exc
                            continue
                        results[role] = result
                        references.update((ref["id"], ref) for ref in found)
        errors = {role: {"code": exc.code, "message": str(exc), "repairable": exc.repairable}
                  for role, exc in failures.items()}
        return {"results": results, "references": list(references.values()), "review_errors": errors}

    def supervise(state: State):
        results = state["results"]
        references = state.get("references", [])
        failures = state.get("review_errors", {})
        rows, _, _ = scoped_rows(state)
        paragraph_map = {row["id"]: row["text"] for row in rows}
        reports = distinct_reports(results, paragraph_map, state["request"]["verify_real_world"])
        operational_error = None
        try:
            if failures:
                error = next((err for err in failures.values() if not err["repairable"]), next(iter(failures.values())))
                raise ProviderError(error["code"], error["message"], repairable=error["repairable"])
            source = state["source"]
            cited_ids = {
                item["paragraph_id"] for role in ROLES[1:]
                for field in ("observations", "canon") for item in reports[role][field]
            }
            indexes = {index for index, passage in enumerate(rows) if passage["id"] in cited_ids}
            nearby = {neighbor for index in indexes for neighbor in (index - 1, index, index + 1)}
            supervision_context = {
                "metadata": {key: source[key] for key in ("title", "author", "genre", "language", "description")},
                "options": state["request"], "evidence_rag": state["rag"],
                "paragraphs": [{"id": row["id"], "text": row["text"], "heading": row["heading"]}
                               for index, row in enumerate(rows) if index in nearby or row["heading"]],
                "results": reports, "external_evidence": references,
            }
            verdict, _ = infer(state, "supervisor", "review",
                               "Valida pertinencia, evidencia, cambios exactos y contradicciones en los pasajes citados y su contexto. "
                               "Pide reparación solo para errores que impidan utilizar el informe. Identifica el "
                               "rol y el párrafo específico. Conserva como consultas las ambigüedades justificadas.",
                               supervision_context, Verdict)
        except ProviderError as exc:
            operational_error = exc
            verdict = {"approved": False, "feedback": str(exc), "roles_to_repair": list(failures)}

        observations = report_observations(reports, paragraph_map, {ref["id"] for ref in state["rag"] + references})
        canon = narrative_candidates(results, paragraph_map)
        output = {"supervisor": verdict, "observations": observations, "canon_candidates": canon}
        retry = (operational_error is not None and operational_error.repairable and bool(failures)
                 and state["cycle"] < settings.max_repairs)
        if state["request"]["mode"] == "controlada" and (operational_error is None or observations or canon) and not retry:
            if not verdict["approved"]:
                note = verdict["feedback"]
                if failures:
                    note = "Agentes sin informe: " + ", ".join(failures) + ". " + note
                output["review_notice"] = note
            return output
        if operational_error is not None and not operational_error.repairable:
            return {**output, **state_error(operational_error.code, str(operational_error))}
        if operational_error is None and not verdict["approved"] and not verdict["roles_to_repair"]:
            return {**output, **state_error("supervision", "Sin roles asignados para reparar el informe. " + verdict["feedback"])}
        return output

    def review_route(state: State) -> str:
        if state["status"] == "failed":
            return "stop"
        if state["request"]["mode"] == "controlada" and state.get("review_notice"):
            return "control_pending"
        if not state["supervisor"]["approved"]:
            return "repair_review" if state["cycle"] < settings.max_repairs else "fail_review"
        return {"analisis": "final_pending", "controlada": "control_pending",
                "creativa": "creative_pending"}[state["request"]["mode"]]

    def increment(state: State):
        return {"cycle": state["cycle"] + 1}

    def pending(state: State, phase: str, payload):
        return {"status": f"awaiting_{phase}", "phase": phase, "status_message": "",
                "approval_hash": stable_hash({"phase": phase, "id": state["analysis_id"], "payload": payload})}

    def control_pending(state: State):
        return decision_checkpoint(state)

    def creative_pending(state: State):
        return pending(state, "creativa", [state["source"]["content_hash"], state["request"]])

    def final_pending(state: State):
        return pending(state, "final", [state["source"]["content_hash"], state.get("candidate"),
                                       state.get("report"), state.get("diff"), state["canon_candidates"],
                                       state.get("supervisor"), state.get("decisions"),
                                       state["request"].get("auto_rewrite")])

    def cancel(state: State, phase: str):
        repository.decision(state["analysis_id"], phase, state["approval_hash"], False)
        return {"status": "rejected", "phase": None, "approval_hash": None,
                "status_message": "Se canceló la aprobación."}

    def control_gate(state: State):
        decision = interrupt({"phase": "decisiones", "approval_hash": state["approval_hash"]})
        if not decision["approve"]:
            return cancel(state, "decisiones")
        candidate = prepare_patches(state["source"]["paragraphs"], state["observations"], decision["decisions"], state["source"])
        repository.decision(state["analysis_id"], "decisiones", state["approval_hash"], True, decision["decisions"])
        return {"status": "running", "phase": None, "decisions": decision["decisions"], "candidate": candidate,
                "diff": differences(state["source"]["paragraphs"], candidate)}

    def creative_gate(state: State):
        if not state["request"].get("auto_rewrite"):
            decision = interrupt({"phase": "creativa", "approval_hash": state["approval_hash"]})
            if not decision["approve"]:
                return cancel(state, "creativa")
        repository.decision(state["analysis_id"], "creativa", state["approval_hash"], True)
        return {"status": "running", "phase": None}

    def creative(state: State):
        request = state["request"]
        rows, remainder, joins_paragraph = scoped_rows(state)
        sources = state.get("references", [])
        context = {"text": text_of(rows, markdown=True), "scope": request,
                   "observations": [item for item in state["observations"]
                                    if not item.get("catalog_field") and not catalog_target(item, state["source"])],
                   "references": sources,
                   "repair_feedback": state["supervisor"]["feedback"]}
        candidate, diff, report = [], [], {}
        draft = state.get("creative_draft") or {}
        stage = "rewrite"
        try:
            rewrite = draft.get("rewrite")
            if rewrite is None:
                rewrite, _ = infer(state, "editor", "rewrite",
                                   ("Reescribe únicamente el fragmento recibido. " if remainder else "Reescribe el manuscrito entero. ")
                                   + "Devuelve todo el texto reescrito en Markdown, con párrafos separados por una línea en blanco. "
                                   "Solo están permitidas las categorías enumeradas en allowed_changes. "
                                   "Respeta las restricciones del autor y los títulos. Para cambiar un hecho histórico exige "
                                   "que una observación aplicable tenga un ID de referencia presente y respete su extracto.",
                                   context, CreativeText)
            candidate = number_rows(text_rows(rewrite["text"], markdown=True))
            diff = differences(rows, candidate)
            if not candidate or not diff:
                raise ProviderError("sin_diferencias", "La candidata está vacía o no contiene diferencias.", repairable=True)
            if len(diff) > 240:
                raise ProviderError("demasiados_cambios", "La candidata supera 240 grupos de cambios.", repairable=True)
            draft = {"rewrite": rewrite}
            stage = "justify"
            report = (state.get("creative_draft") or {}).get("report")
            if report is None:
                report, _ = infer(state, "editor", "justify",
                                  "Justifica todos los IDs de diferencias una sola vez. "
                                  "Clasifica con precisión e indica el impacto narrativo de cada cambio. "
                                  "Para cambios factuales menciona el ID WIKI que sustenta el cambio cuando exista.",
                                  {"diff": diff, "scope": request, "references": sources, "feedback": state["supervisor"]["feedback"]}, CreativeReport)
            ids = [item["diff_id"] for item in report["justifications"]]
            if len(ids) != len(diff) or set(ids) != {item["id"] for item in diff}:
                raise ProviderError("justificaciones_incompletas", "El informe debe cubrir cada grupo del diff exactamente una vez.", repairable=True)
            if {item["category"] for item in report["justifications"]} - set(request["allowed_changes"]):
                stage = "rewrite"
                raise ProviderError("categoria_no_autorizada", "Hay cambios de categorías no autorizadas.", repairable=True)
            draft["report"] = report
            stage = "supervise"
            verdict, _ = infer(state, "supervisor", "rewrite",
                               "Comprueba que las diferencias y sus justificaciones respetan todas las restricciones del autor. "
                               "Rechaza cambios sin permiso, alteraciones de hechos históricos sin respaldo en las "
                               "referencias, informes falsos y cambios que violen las instrucciones.",
                               {"scope": request, "original": context["text"], "candidate": rewrite["text"], "references": sources,
                                "diff": [{k: v for k, v in item.items() if k not in {"original", "replacement"}}
                                         for item in diff], "report": report}, Verdict)
            # Un rechazo editorial requiere una reescritura nueva. Un fallo de formato permite reutilizarla.
            draft = None
        except ProviderError as exc:
            if not exc.repairable:
                return state_error(exc.code, str(exc))
            if stage == "rewrite":
                draft = None
            verdict = {"approved": False, "feedback": str(exc), "roles_to_repair": ["editor"]}
            report = report or {}
        if candidate and remainder:
            if joins_paragraph:
                candidate[-1]["text"] += remainder[0]["text"]
                remainder = remainder[1:]
            candidate = number_rows([{k: v for k, v in row.items() if k != "id"} for row in candidate + remainder])
        return {"candidate": candidate, "diff": diff, "report": report, "supervisor": verdict, "creative_draft": draft}

    def creative_route(state: State) -> str:
        if state["status"] == "failed":
            return "stop"
        if state["supervisor"]["approved"]:
            return "final_pending"
        return "repair_creative" if state["cycle"] < settings.max_repairs else "fail_review"

    def fail_review(state: State):
        return state_error("supervision", f"Revisión detenida en el ciclo {state['cycle']}. {state['supervisor']['feedback']}")

    def final_gate(state: State):
        decision = interrupt({"phase": "final", "approval_hash": state["approval_hash"]})
        if not decision["approve"]:
            return cancel(state, "final")
        wanted = set(decision["canon_ids"])
        update = {"status": "running", "phase": None,
                  "selected_canon": [item["fact"] for item in state["canon_candidates"] if item["id"] in wanted]}
        if state["request"]["mode"] == "creativa" and decision.get("creative_diff_ids") is not None:
            candidate, selected = creative_selection(state, decision["creative_diff_ids"])
            ids = [item["id"] for item in selected]
            update.update(candidate=candidate, diff=selected, creative_selected_ids=ids,
                          approval_hash=stable_hash([state["approval_hash"], ids, candidate]))
        return update


    def commit(state: State):
        version_id, approval_id = repository.commit_final(state)
        if approval_id:
            project_id = state["source"]["project_id"]
            start = monotonic()
            trace = {"status": "error", "error_code": "mcp_canon"}
            try:
                candidate = state.get("candidate")
                if candidate == state["source"]["paragraphs"]:
                    candidate = None
                payload = {"project_id": project_id, "approval_id": approval_id, "cambios": state["selected_canon"],
                           "candidata": candidate}
                info = call_server("canon", "guardar_canon", payload, settings, project_id)
                version_id = info.get("version_id")
                trace = {"status": "ok"} if info.get("status") in {"aplicado", "ya_aplicado"} else trace
                if trace["status"] != "ok":
                    raise RuntimeError("La herramienta no confirmó la escritura.")
            finally:
                repository.trace(state["analysis_id"], "servicio", "commit", state["cycle"],
                                 {**trace, "latency_ms": (monotonic() - start) * 1000,
                                  "tools": [{"server": "canon", "tool": "guardar_canon", "status": trace["status"],
                                             "detail": {"approved_facts": len(state["selected_canon"])}}]})
        return {"status": "completed", "phase": None, "approval_hash": None, "final_version_id": version_id}

    graph = StateGraph(State)
    nodes = {"initialize": initialize, "review": review, "supervise": supervise, "repair_review": increment, "fail_review": fail_review,
             "control_pending": control_pending, "control_gate": control_gate, "creative_pending": creative_pending,
             "creative_gate": creative_gate, "creative": creative, "repair_creative": increment,
             "final_pending": final_pending, "final_gate": final_gate, "commit": commit}
    for name, node in nodes.items():
        graph.add_node(name, node)
    graph.add_edge(START, "initialize")
    graph.add_conditional_edges("initialize", lambda s: END if s["status"] == "failed" else "review", [END, "review"])
    graph.add_edge("review", "supervise")
    graph.add_conditional_edges("supervise", review_route,
                                {"stop": END, "repair_review": "repair_review", "fail_review": "fail_review",
                                 "final_pending": "final_pending", "control_pending": "control_pending",
                                 "creative_pending": "creative_pending"})
    graph.add_edge("repair_review", "review")
    graph.add_edge("fail_review", END)
    graph.add_edge("control_pending", "control_gate")
    graph.add_conditional_edges("control_gate", lambda s: END if s["status"] == "rejected" else "final_pending",
                                [END, "final_pending"])
    graph.add_edge("creative_pending", "creative_gate")
    graph.add_conditional_edges("creative_gate", lambda s: END if s["status"] == "rejected" else "creative", [END, "creative"])
    graph.add_conditional_edges("creative", creative_route,
                                {"stop": END, "repair_creative": "repair_creative",
                                 "fail_review": "fail_review", "final_pending": "final_pending"})
    graph.add_edge("repair_creative", "creative")
    graph.add_edge("final_pending", "final_gate")
    graph.add_conditional_edges("final_gate", lambda s: END if s["status"] == "rejected" else "commit", [END, "commit"])
    graph.add_edge("commit", END)
    return graph.compile(checkpointer=checkpointer)
