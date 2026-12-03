import os

import pytest

from backend.config import Settings
from backend.mcp_servers import wikimedia
from backend.mcp_servers.client import call_server
from backend.providers.codex import CodexProvider
from backend.rag import RagIndex
from backend.repository import Repository
from backend.schemas import AnalysisIn
from backend.service import Service


def test_mcp_editorial_subprocess(settings):
    info = call_server("editorial", "calcular_estadisticas", {"texto": "Inés regresó."}, settings, "test")
    assert info["palabras"] == 2


def test_wikimedia_http_contract(monkeypatch):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"query": {"pages": [{"title": "Guadalajara", "pageid": 3413,
                    "extract": "Guadalajara es una ciudad de México.", "revisions": [{"revid": 127}]}]}}

    def get(url, **kwargs):
        assert url == "https://es.wikipedia.org/w/api.php"
        assert kwargs["params"]["titles"] == "Guadalajara"
        assert kwargs["follow_redirects"] is False
        return Response()

    monkeypatch.setattr(wikimedia.httpx, "get", get)
    assert wikimedia.consultar_referencia("Guadalajara")["url"].endswith("oldid=127")
    assert wikimedia.consultar_referencia("Guadalajara", "xx")["status"] == "no_verificado"


@pytest.mark.integration
def test_rag_real(settings):
    if not (settings.model_path / "onnx/model.onnx").exists():
        pytest.skip("Ejecuta primero python -m scripts.build_rag.")
    repository = Repository(settings.database)
    repository.initialize()
    rag = RagIndex(settings, repository)
    assert rag.build() >= 5
    evidence = rag.search("Metadatos, título, autor e idioma para preparar el catálogo editorial")
    assert len(evidence) == settings.top_k
    assert evidence[0]["document"] == "metadatos.md"
    assert all(-1 <= item["score"] <= 1 for item in evidence)


@pytest.mark.integration
def test_wikimedia_real(settings):
    if os.getenv("INKFLOW_TEST_WIKIMEDIA") != "1":
        pytest.skip("Activa INKFLOW_TEST_WIKIMEDIA=1 para usar Wikimedia.")
    data = call_server("wikimedia", "consultar_referencia", {"titulo": "Guadalajara"}, settings, "test")
    assert data["status"] == "ok" and data["url"].startswith("https://es.wikipedia.org/")


@pytest.mark.integration
def test_codex_five_roles_real(settings):
    if os.getenv("INKFLOW_TEST_CODEX") != "1":
        pytest.skip("Activa INKFLOW_TEST_CODEX=1 para consumir cuota real de la cuenta.")
    settings = Settings()
    provider = CodexProvider(settings)
    if not provider.status()["ready"]:
        pytest.fail("La sesión real de Codex no está disponible.")
    service = Service(settings, provider)
    try:
        project = service.repo.create_project({"title": "La señal", "author": "Ficticio",
                                               "genre": "realista", "description": "Ejemplo académico."})
        document = service.load(project["id"], "La señal", "es", "senal.md",
                                "# Capítulo 1\n\nHabían dos lámparas. Inés llegó al muelle.".encode(), False)
        state = service.start(AnalysisIn(source_version_id=document["id"]))
        assert state["phase"] == "final", state.get("status_message")
        runs = service.repo.metrics(state["analysis_id"])
        roles = {r["role"] for r in runs if r["status"] == "ok"}
        assert roles == {"coordinador", "editor", "narrativo", "editorial", "supervisor"}
        observed = {t["tool"] for r in runs for t in r["tools"] if t["status"] == "completed"}
        assert {"calcular_estadisticas", "detectar_repeticiones", "buscar_menciones",
                "comparar_atributos", "validar_estructura", "validar_metadatos", "consultar_canon"} <= observed
    finally:
        service.close()
