"""Índice SQLite y embeddings E5 ONNX en CPU."""
import re
from threading import Lock

import numpy as np

from .config import Settings
from .documents import digest_bytes
from .repository import HERE, Repository

FILES = ("ortografia.md", "estilo.md", "continuidad.md", "publicacion.md", "metadatos.md")


def chunks() -> list[tuple[str, str, str, int, str]]:
    result = []
    for filename in FILES:
        contents = (HERE / "knowledge" / filename).read_text(encoding="utf-8")
        checksum = digest_bytes(contents.encode("utf-8"))
        sections = re.split(r"(?m)^## ", contents.strip())
        position = 0
        for section in sections[1:]:
            words = ("## " + section).split()
            for offset in range(0, len(words), 150):
                position += 1
                excerpt = " ".join(words[max(0, offset - 20):offset + 150])
                chunk_id = f"{filename.removesuffix('.md')}-{checksum[:10]}-{position}"
                result.append((chunk_id, filename, checksum, position, excerpt))
    return result


class RagIndex:
    def __init__(self, settings: Settings, repository: Repository):
        self.settings = settings
        self.repository = repository
        self.model_id = f"{settings.rag_model}@{settings.rag_revision}"
        self.tokenizer = None
        self.session = None
        self.lock = Lock()

    def download(self) -> None:
        from huggingface_hub import hf_hub_download

        for filename in ("tokenizer.json", "onnx/model.onnx"):
            hf_hub_download(self.settings.rag_model, filename, revision=self.settings.rag_revision,
                            local_dir=self.settings.model_path)

    def embed(self, texts: list[str], prefix: str) -> np.ndarray:
        from onnxruntime import InferenceSession, SessionOptions
        from tokenizers import Tokenizer

        with self.lock:
            if self.session is None:
                folder = self.settings.model_path
                if not (folder / "onnx/model.onnx").is_file():
                    raise FileNotFoundError("Inicializa el modelo con python -m scripts.build_rag.")
                tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
                tokenizer.enable_truncation(max_length=512)
                tokenizer.enable_padding()
                options = SessionOptions()
                options.intra_op_num_threads = 2
                options.inter_op_num_threads = 1
                self.session = InferenceSession(str(folder / "onnx/model.onnx"), options, providers=["CPUExecutionProvider"])
                self.tokenizer = tokenizer
            batch = self.tokenizer.encode_batch([f"{prefix}: {text}" for text in texts])
            mask = np.array([x.attention_mask for x in batch], dtype=np.int64)
            candidates = {"input_ids": np.array([x.ids for x in batch], dtype=np.int64), "attention_mask": mask,
                          "token_type_ids": np.array([x.type_ids for x in batch], dtype=np.int64)}
            inputs = {entry.name: candidates[entry.name] for entry in self.session.get_inputs()}
            vector = self.session.run(["last_hidden_state"], inputs)[0]
            pooled = (vector * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
            return np.ascontiguousarray(pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12), dtype="<f4")

    def build(self) -> int:
        records = chunks()
        vectors = self.embed([r[-1] for r in records], "passage")
        with self.repository.connect(write=True) as db:
            for (chunk_id, filename, checksum, position, content), vector in zip(records, vectors, strict=True):
                # Historial de evidencia preservado. La posición pertenece a cada revisión de documento.
                revision = f"{filename}@{checksum[:10]}"
                db.execute("INSERT OR IGNORE INTO rag_document VALUES (?,?)", (revision, checksum))
                db.execute("INSERT OR IGNORE INTO rag_chunk VALUES (?,?,?,?)", (chunk_id, revision, position, content))
                db.execute("INSERT OR IGNORE INTO rag_embedding VALUES (?,?,?,?)",
                           (chunk_id, self.model_id, len(vector), vector.tobytes()))
        return len(records)

    def ready(self) -> bool:
        with self.repository.connect() as db:
            ready_ids = {row[0] for row in db.execute("SELECT chunk_id FROM rag_embedding WHERE model=?", (self.model_id,))}
        return (self.settings.model_path / "onnx/model.onnx").is_file() and all(r[0] in ready_ids for r in chunks())

    def search(self, query: str, analysis_id: str | None = None) -> list[dict]:
        current = {r[0]: r[1] for r in chunks()}
        with self.repository.connect() as db:
            rows = [r for r in db.execute(
                """SELECT c.id,c.content,e.vector FROM rag_chunk c JOIN rag_embedding e ON e.chunk_id=c.id
                   WHERE e.model=?""", (self.model_id,)
            ) if r["id"] in current]
        if len(rows) != len(current):
            raise FileNotFoundError("El índice editorial no está actualizado. Ejecuta python -m scripts.build_rag.")
        query_vector = self.embed([query], "query")[0]
        ranked = sorted(((float(np.frombuffer(r["vector"], dtype="<f4") @ query_vector), r) for r in rows),
                        key=lambda value: (-value[0], value[1]["id"]))[:self.settings.top_k]
        results = [{"id": r["id"], "document": current[r["id"]], "excerpt": r["content"],
                    "score": score, "model": self.model_id} for score, r in ranked]
        if analysis_id:
            with self.repository.connect(write=True) as db:
                db.executemany("INSERT OR REPLACE INTO rag_evidence VALUES (?,?,?,?)",
                               [(analysis_id, r["id"], r["model"], r["score"]) for r in results])
        return results
