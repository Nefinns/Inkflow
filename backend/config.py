"""Configuración común, con rutas relativas a la raíz del repositorio."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=False)
os.environ.setdefault("LANGGRAPH_STRICT_MSGPACK", "true")
os.environ["LANGSMITH_TRACING"] = "false"


def local_path(value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else ROOT / path


@dataclass(frozen=True)
class Settings:
    database: Path = local_path(os.getenv("SQLITE_PATH", "data/inkflow.db"))
    checkpoints: Path = local_path(os.getenv("CHECKPOINT_PATH", "data/checkpoints.db"))
    model_path: Path = local_path(os.getenv("RAG_PATH", "data/e5"))
    rag_model: str = os.getenv("RAG_MODEL", "intfloat/multilingual-e5-small")
    rag_revision: str = os.getenv("RAG_REVISION", "614241f622f53c4eeff9890bdc4f31cfecc418b3")
    provider: str = os.getenv("LLM_PROVIDER", "codex")
    model: str | None = os.getenv("CODEX_MODEL") or None
    auth_mode: str = os.getenv("CODEX_AUTH_MODE", "chatgpt")
    effort: str = os.getenv("REASONING_EFFORT", "low")
    upload_bytes: int = int(os.getenv("MAX_UPLOAD_MB", "10")) * 1024 * 1024
    words: int = int(os.getenv("MAX_MANUSCRIPT_WORDS", "5000"))
    creative_words: int = int(os.getenv("MAX_CREATIVE_WORDS", "2000"))
    wiki_agent: str = os.getenv("WIKIMEDIA_USER_AGENT", "InkFlowStudio/0.1")
    max_repairs: int = min(3, max(0, int(os.getenv("MAX_RETRIES", "3"))))
    codex_timeout: float = max(1, float(os.getenv("INKFLOW_CODEX_TIMEOUT", "240")))
    codex_status_timeout: float = max(1, float(os.getenv("INKFLOW_CODEX_STATUS_TIMEOUT", "30")))
    review_workers: int = min(3, max(1, int(os.getenv("INKFLOW_REVIEW_WORKERS", "3"))))
    top_k: int = min(5, max(1, int(os.getenv("RAG_TOP_K", "3"))))
