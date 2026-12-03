"""Flujo editorial con checkpoints e interrupciones reales de LangGraph."""
import logging
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .corrections import differences, locate, prepare_patches, stable_hash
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
    "editor": ("Revisa gramática, ortografía, puntuación y tipografía. Prioriza hasta 18 propuestas claras y "
               "relevantes según el plan. Evita preferencias de estilo, propuestas duplicadas o que se solapen. "
               "Llama una vez a calcular_estadisticas y detectar_repeticiones, sin enviar el texto a las herramientas. "
               "Usa la coincidencia literal más corta que deje el pasaje correcto, el ID, el offset Unicode si lo "
               "conoces y una frase de justificación. Incluye canon vacío. No reescribas la obra."),
    "narrativo": ("Revisa continuidad, contradicciones y canon. Da hasta 10 observaciones con citas breves y "
                  "hasta 10 hechos nuevos explícitos. Deja las ambigüedades como consultas; omite correcciones de "
                  "gramática y estilo. Llama una vez a consultar_canon con project_id, una vez a buscar_menciones "
                  "con las entidades relevantes sin enviar párrafos y una vez a comparar_atributos con los valores "
                  "en disputa, o dos objetos vacíos si no hay atributos en disputa. "
                  "Si la verificación está habilitada usa Wikimedia para hechos públicos pertinentes. "
                  "Envía solo términos públicos breves, nunca citas del manuscrito ni datos personales. "
                  "Usa evidence_ids WIKI- seguido del identificador numérico de página de la referencia consultada."),
    "editorial": ("Llama a validar_estructura sin enviar el texto y a validar_metadatos. Revisa preparación "
                  "editorial y metadatos. Da hasta 8 observaciones breves y cita solo IDs de la evidencia RAG. "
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


def compile_graph(repository: Repository, provider: LLMProvider, rag: RagIndex, settings, checkpointer):
    def infer(state: State, role, phase, instructions, context, schema, tools=None):
        start = monotonic()
        logger.info("InkFlow %s · inicio · %s/%s · ciclo %s", state["analysis_id"][:8], role, phase, state["cycle"])
        entry: dict = {}
        try:
            result = provider.infer(role=role, instructions=instructions, context=context, schema=schema,
                                    project_id=state["source"]["project_id"], tools=tools or {})
            entry = {**result.trace, "status": "ok"}
            return result.data, result.references
        except ProviderError as exc:
            entry = {**exc.trace, "status": "error", "error_code": exc.code}
            raise
        finally:
            logger.info("InkFlow %s · fin · %s/%s · %.1f s · %s", state["analysis_id"][:8], role, phase, monotonic() - start,
                        entry.get("error_code", entry.get("status", "error")))
            repository.trace(state["analysis_id"], role, phase, state["cycle"],
                             {"status": "error", **entry, "latency_ms": (monotonic() - start) * 1000})

    def initialize(state: State):
        source = state["source"]
        if state.get("background_checks"):
            status = provider.status()
            if not status["ready"]:
                return state_error("codex_sesion", status.get("hint", "El proveedor no está disponible."))
        query = (f"Revisión editorial en español de {source['genre']}: gramática, estilo, canon, "
                 f"continuidad y preparación para publicación. Modalidad {state['request']['mode']}.")
        try:
            evidence = rag.search(query, state["analysis_id"])
        except (FileNotFoundError, OSError, ValueError) as exc:
            return state_error("rag_no_disponible", f"Inicializa o reconstruye el índice RAG ({type(exc).__name__}).")
        return {"rag": evidence, "statistics": calcular_estadisticas(text_of(source["paragraphs"]))}

    def scoped_rows(state: State) -> tuple[list[dict], list[dict], bool]:
        rows = state["source"]["paragraphs"]
        limit = state.get("creative_prefix")
        return split_at_words(rows, limit) if limit is not None else (rows, [], False)

    def review(state: State):
        results = dict(state.get("results", {}))
        references = dict((ref["id"], ref) for ref in state.get("references", []))
        previous = state.get("supervisor", {})
        repair = set(previous.get("roles_to_repair", []))
        roles = [role for role in ROLES if not state["cycle"] or not repair or role in repair or role not in results]
        source = state["source"]
        rows, _, _ = scoped_rows(state)
        paragraph_map = {p["id"]: p["text"] for p in rows}
        passages = [{"id": row["id"], "text": row["text"],
                     **({"heading": row["heading"]} if row["heading"] else {})} for row in rows]
        context = {"project_id": source["project_id"], "paragraphs": passages,
                   "metadata": {k: source[k] for k in ("title", "author", "genre", "language", "description")},
                   "options": state["request"], "evidence_rag": state["rag"]}
        def run_role(role, plan):
            role_context = context
            if role == "coordinador":
                outline = [{"id": row["id"], "text": row["text"][:120]} for row in rows if row.get("heading")][:20]
                opening = "\n".join(row["text"][:800] for row in rows[:2])[:1200]
                role_context = {key: val for key, val in context.items() if key != "paragraphs"}
                stats = {key: val for key, val in state.get("statistics", {}).items() if key != "longitudes_parrafos"}
                role_context.update(outline=outline, excerpt=opening, statistics=stats)
            tools = ROLE_TOOLS[role].copy()
            if role == "narrativo" and state["request"]["verify_real_world"]:
                tools["wikimedia"] = ("buscar_referencias", "consultar_referencia")
            instructions = ROLE_PROMPTS[role]
            if state["cycle"] and role in results:
                instructions += (" Corrige solo lo señalado para tu rol por el supervisor. Devuelve el informe "
                                 "actualizado y conserva las observaciones del informe previo que sigan siendo válidas.")
                role_context = {**role_context, "previous_result": results[role]}
            return infer(state, role, "review", instructions,
                         {**role_context, "plan": plan, "feedback": previous.get("feedback")},
                         Plan if role == "coordinador" else EditorialResult, tools)

        failures = {}
        reports = None
        active_role = "coordinador"
        try:
            if "coordinador" in roles:
                results["coordinador"], _ = run_role("coordinador", results.get("coordinador"))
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
            if failures:
                raise next((error for error in failures.values() if not error.repairable),
                           next(iter(failures.values())))
            reports = distinct_reports(results, paragraph_map, state["request"]["verify_real_world"])
            active_role = "supervisor"
            verdict, _ = infer(state, "supervisor", "review",
                               "Valida pertinencia, evidencia, cambios exactos y contradicciones. "
                               "Pide reparación solo para errores que impidan utilizar el informe. Identifica el "
                               "rol y el párrafo específico. Conserva como consultas las ambigüedades justificadas.",
                               {**context, "results": reports, "external_evidence": list(references.values())}, Verdict)
        except ProviderError as exc:
            if exc.repairable:
                verdict = {"approved": False, "feedback": str(exc), "roles_to_repair": list(failures) or [active_role]}
            else:
                return {**state_error(exc.code, str(exc)), "results": results, "references": list(references.values())}

        available_ids = {r["id"] for r in state["rag"]} | references.keys()
        observations, canon, seen = [], [], set()
        if reports is None:
            reports = distinct_reports(results, paragraph_map, state["request"]["verify_real_world"])
        for role in ROLES[1:]:
            for observation in reports.get(role, {}).get("observations", []):
                observation = {**observation, "agent": role, "id": f"COR-{len(observations) + 1:03}"}
                observation["evidence_ids"] = [v for v in observation["evidence_ids"] if v in available_ids]
                observation["applicable"] = bool(locate(observation, paragraph_map) is not None)
                observations.append(observation)
            if role == "narrativo":
                for fact in results.get(role, {}).get("canon", []):
                    key = stable_hash(fact)
                    if fact["paragraph_id"] in paragraph_map and key not in seen:
                        canon.append({"id": f"CAN-{len(canon) + 1:03}", "fact": fact})
                        seen.add(key)
        return {"results": results, "supervisor": verdict, "observations": observations,
                "canon_candidates": canon, "references": list(references.values())}

    def review_route(state: State) -> str:
        if state["status"] == "failed":
            return "stop"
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
                                       state["supervisor"], state.get("decisions")])

    def cancel(state: State, phase: str):
        repository.decision(state["analysis_id"], phase, state["approval_hash"], False)
        return {"status": "rejected", "phase": None, "approval_hash": None,
                "status_message": "Se canceló la aprobación."}

    def control_gate(state: State):
        decision = interrupt({"phase": "decisiones", "approval_hash": state["approval_hash"]})
        if not decision["approve"]:
            return cancel(state, "decisiones")
        candidate = prepare_patches(state["source"]["paragraphs"], state["observations"], decision["decisions"])
        repository.decision(state["analysis_id"], "decisiones", state["approval_hash"], True, decision["decisions"])
        return {"status": "running", "phase": None, "decisions": decision["decisions"], "candidate": candidate,
                "diff": differences(state["source"]["paragraphs"], candidate)}

    def creative_gate(state: State):
        decision = interrupt({"phase": "creativa", "approval_hash": state["approval_hash"]})
        if not decision["approve"]:
            return cancel(state, "creativa")
        repository.decision(state["analysis_id"], "creativa", state["approval_hash"], True)
        return {"status": "running", "phase": None}

    def creative(state: State):
        request = state["request"]
        rows, remainder, joins_paragraph = scoped_rows(state)
        context = {"text": text_of(rows, markdown=True), "scope": request,
                   "observations": state["observations"], "repair_feedback": state["supervisor"]["feedback"]}
        candidate, diff, report = [], [], {}
        draft = state.get("creative_draft") or {}
        stage = "rewrite"
        try:
            rewrite = draft.get("rewrite")
            if rewrite is None:
                rewrite, _ = infer(state, "editor", "rewrite",
                                   ("Reescribe únicamente el fragmento recibido. " if remainder else "Reescribe el manuscrito entero. ")
                                   + "Devuelve todo el texto reescrito en Markdown. "
                                   "Solo están permitidas las categorías enumeradas en allowed_changes. "
                                   "Respeta las restricciones del autor y los títulos cuando el alcance lo permita.",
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
                                  "Clasifica con precisión e indica el impacto narrativo de cada cambio.",
                                  {"diff": diff, "scope": request, "feedback": state["supervisor"]["feedback"]}, CreativeReport)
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
                               "Rechaza cambios sin permiso, informes falsos y cambios que violen las instrucciones.",
                               {"scope": request, "original": context["text"], "candidate": rewrite["text"],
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
        return {"status": "running", "phase": None,
                "selected_canon": [item["fact"] for item in state["canon_candidates"] if item["id"] in wanted]}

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
    nodes = {"initialize": initialize, "review": review, "repair_review": increment, "fail_review": fail_review,
             "control_pending": control_pending, "control_gate": control_gate, "creative_pending": creative_pending,
             "creative_gate": creative_gate, "creative": creative, "repair_creative": increment,
             "final_pending": final_pending, "final_gate": final_gate, "commit": commit}
    for name, node in nodes.items():
        graph.add_node(name, node)
    graph.add_edge(START, "initialize")
    graph.add_conditional_edges("initialize", lambda s: END if s["status"] == "failed" else "review", [END, "review"])
    graph.add_conditional_edges("review", review_route,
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
