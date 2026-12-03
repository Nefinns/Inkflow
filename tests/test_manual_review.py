import json
from io import BytesIO

from docx import Document
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.mcp_servers import editorial
from backend.schemas import AnalysisIn
from backend.service import Service
from conftest import TestIndex


def test_manual_review_recovers_saved_proposals_without_codex(service, source, provider, settings):
    provider.reject = True
    failed = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    assert failed["status"] == "failed"
    assert failed["canon_candidates"]
    endpoint = "/analyses/" + failed["analysis_id"]
    calls = provider.calls.copy()

    with TestClient(create_app(service)) as api:
        recovered = api.post(endpoint + "/manual")
        assert recovered.status_code == 200, recovered.text
        state = recovered.json()
        assert state["manual_origin"] == failed["status_message"]
        assert state["phase"] == "decisiones"
        assert state["observations"] == failed["observations"]
        assert not state["canon_candidates"]
        assert api.post(endpoint + "/manual").json()["approval_hash"] == state["approval_hash"]

    restarted = Service(settings, provider, TestIndex())
    try:
        with TestClient(create_app(restarted)) as api:
            ready = api.post(endpoint + "/approval", json={
                "phase": "decisiones", "approval_hash": state["approval_hash"], "approve": True,
                "decisions": [{"proposal_id": "COR-001", "action": "aprobar"}],
            })
            assert ready.status_code == 200, ready.text
            preview = ready.json()
            assert preview["phase"] == "final"
            assert "Había dos huellas." in preview["candidate"][1]["text"]
            assert len(restarted.repo.versions(source["manuscript_id"])) == 1
            completed = api.post(endpoint + "/approval", json={
                "phase": "final", "approval_hash": preview["approval_hash"], "approve": True,
            })
            assert completed.status_code == 200, completed.text
            exported = api.get(endpoint + "/export", params={"type": "manuscrito", "format": "txt"})
            assert "Había dos huellas." in exported.text
            assert "Habían dos huellas." in restarted.repo.version(source["id"])["paragraphs"][1]["text"]
            assert not restarted.repo.canon(source["project_id"])["facts"]
    finally:
        restarted.close()
    assert provider.calls == calls


def test_download_creative_draft_before_final_approval(service, source):
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="creativa", allowed_changes=["lenguaje"]))
    endpoint = "/analyses/" + state["analysis_id"]
    draft = {"type": "borrador-creativo", "format": "docx"}
    with TestClient(create_app(service)) as api:
        assert api.post(endpoint + "/manual").status_code == 409
        assert api.get(endpoint + "/export", params=draft).status_code == 409
        ready = api.post(endpoint + "/rewrite", json={"approve": True, "approval_hash": state["approval_hash"]})
        assert ready.status_code == 200, ready.text
        assert ready.json()["phase"] == "final"
        exported = api.get(endpoint + "/export", params=draft)
        assert exported.status_code == 200
        paragraphs = Document(BytesIO(exported.content)).paragraphs
        assert "Había dos huellas. Inés observó el faro" in paragraphs[1].text
        assert len(service.repo.versions(source["manuscript_id"])) == 1
        assert not service.repo.canon(source["project_id"])["facts"]
        assert api.get(endpoint + "/export", params={"type": "manuscrito", "format": "docx"}).status_code == 409


def test_editorial_tools_use_analysis_text_without_model_resending_it(tmp_path, monkeypatch):
    path = tmp_path / "source.json"
    rows = [{"id": "p1", "heading": 1, "text": "Inés"},
            {"id": "p2", "text": "Inés llegó. " * 10 + "Vio la luz luz luz."}]
    path.write_text(json.dumps(rows), encoding="utf-8")
    monkeypatch.setenv("INKFLOW_EDITORIAL_SOURCE", str(path))

    assert editorial.calcular_estadisticas() == {
        "palabras": 26, "parrafos": 2, "oraciones_estimadas": 11,
    }
    assert {"palabra": "luz", "frecuencia": 3} in editorial.detectar_repeticiones()
    mentions = editorial.buscar_menciones(["Inés", "luz"])
    assert mentions[0] == {"entidad": "Inés", "parrafo": "p1", "inicio": 0, "fin": 4}
    assert len([mention for mention in mentions if mention["entidad"] == "Inés"]) == 5
    assert editorial.validar_estructura()["capitulos_detectados"] == ["# Inés"]
