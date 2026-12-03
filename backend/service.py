import sqlite3
from threading import Lock

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from .config import Settings
from .corrections import prepare_patches
from .documents import read_document, text_of
from .providers.base import LLMProvider
from .providers.codex import CodexProvider
from .rag import RagIndex
from .repository import Repository, new_id
from .schemas import AnalysisIn, ApprovalIn, RewriteIn
from .tools import calcular_estadisticas
from .workflow import compile_graph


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
        settings.checkpoints.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(settings.checkpoints, check_same_thread=False, timeout=10)
        self.checkpointer = SqliteSaver(self.connection)
        self.graph = compile_graph(self.repo, self.provider, self.rag, settings, self.checkpointer)

    def close(self):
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

    def start(self, request: AnalysisIn) -> dict:
        with self.lock:
            source = self.repo.version(request.source_version_id)
            if request.mode == "creativa":
                if calcular_estadisticas(text_of(source["paragraphs"]))["palabras"] > self.settings.creative_words:
                    raise ValueError(f"La edición creativa admite hasta {self.settings.creative_words} palabras.")
                if not request.allowed_changes:
                    raise ValueError("Selecciona al menos una categoría de cambio creativo.")
            if not self.rag.ready():
                raise Unavailable("Inicializa RAG con python -m scripts.build_rag.")
            status = self.provider.status()
            if not status["ready"]:
                raise Unavailable(status.get("hint", "El proveedor no está disponible."))
            analysis_id = new_id()
            self.repo.create_analysis(analysis_id, source["id"], request.mode, request.allowed_changes)
            self.graph.invoke({"analysis_id": analysis_id, "source": source, "request": request.model_dump(),
                               "status": "running", "cycle": 0}, self.graph_config(analysis_id))
            return self.analysis(analysis_id)

    def analysis(self, analysis_id: str) -> dict:
        snapshot = self.graph.get_state(self.graph_config(analysis_id))
        if not snapshot.values:
            raise KeyError("Análisis desconocido o sin checkpoint.")
        return {**snapshot.values, "recoverable": bool(snapshot.next and not snapshot.interrupts)}

    def resume(self, analysis_id: str, decision: ApprovalIn | RewriteIn) -> dict:
        with self.lock:
            state = self.analysis(analysis_id)
            phase = decision.phase if isinstance(decision, ApprovalIn) else "creativa"
            if phase != state.get("phase") or decision.approval_hash != state.get("approval_hash"):
                raise Conflict("La fase o la versión cambió. Recarga la revisión y vuelve a confirmar.")
            payload = decision.model_dump()
            if decision.approve and phase == "decisiones":
                prepare_patches(state["source"]["paragraphs"], state["observations"], payload["decisions"])
            if decision.approve and phase == "final":
                valid_ids = {item["id"] for item in state["canon_candidates"]}
                if not set(payload["canon_ids"]) <= valid_ids:
                    raise ValueError("Seleccionaste una entrada de canon desconocida.")
            try:
                self.graph.invoke(Command(resume=payload), self.graph_config(analysis_id))
            except Exception as exc:
                if self.analysis(analysis_id)["recoverable"]:
                    raise Unavailable("La ejecución quedó interrumpida. Puedes reanudarla desde la revisión.") from exc
                raise
            return self.analysis(analysis_id)

    def recover(self, analysis_id: str) -> dict:
        with self.lock:
            if not self.analysis(analysis_id)["recoverable"]:
                raise Conflict("Esta ejecución no tiene una operación de recuperación pendiente.")
            try:
                self.graph.invoke(None, self.graph_config(analysis_id))
            except Exception as exc:
                raise Unavailable("La ejecución sigue interrumpida. Revisa la dependencia local y vuelve a intentar.") from exc
            return self.analysis(analysis_id)
