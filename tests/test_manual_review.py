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
    initial = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    assert initial["phase"] == "decisiones" and initial["cycle"] == 0
    assert initial["review_notice"]
    service.graph.update_state(service.graph_config(initial["analysis_id"]), {
        "status": "failed", "phase": None, "approval_hash": None,
        "status_message": "supervision · Resultado guardado antes de la actualización.",
        "review_notice": "",
    }, as_node="fail_review")
    failed = service.analysis(initial["analysis_id"])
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
        assert state["canon_candidates"] == failed["canon_candidates"]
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


def test_timeout_exposes_controlled_results_without_an_extra_cycle(service, source, provider, monkeypatch):
    from backend.providers.base import ProviderError

    infer = provider.infer

    def timeout(**kwargs):
        if kwargs["role"] == "supervisor":
            raise ProviderError("codex_timeout", "supervisor · inferencia · Codex superó el límite de 30 s.")
        return infer(**kwargs)

    monkeypatch.setattr(provider, "infer", timeout)
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    assert state["phase"] == "decisiones"
    assert state["cycle"] == 0
    assert state["review_notice"]
    assert not state["supervisor"]["approved"]
    assert state["observations"][0]["applicable"]
    assert state["bible_candidates"]


def test_partial_docx_and_continuation_keep_pending_changes_and_canon(service, source, provider, monkeypatch):
    infer = provider.infer

    def two_corrections(**kwargs):
        result = infer(**kwargs)
        if kwargs["role"] == "editor":
            second = {**result.data["observations"][0], "original": "miró", "replacement": "observó", "start": None}
            result.data["observations"].append(second)
        return result

    monkeypatch.setattr(provider, "infer", two_corrections)
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    count = len(provider.calls)
    endpoint = "/analyses/" + state["analysis_id"]
    chosen = {"proposal_id": "COR-001", "action": "aprobar"}
    selection = {"phase": "decisiones", "approval_hash": state["approval_hash"], "approve": True,
                 "decisions": [chosen]}
    with TestClient(create_app(service)) as api:
        draft = api.post(endpoint + "/draft", json=selection)
        assert draft.status_code == 200, draft.text
        paragraph = Document(BytesIO(draft.content)).paragraphs[1].text
        assert "Había dos huellas" in paragraph and "Inés miró" in paragraph
        assert api.get(endpoint).json()["approval_hash"] == state["approval_hash"]
        assert len(service.repo.versions(source["manuscript_id"])) == 1
        final = api.post(endpoint + "/approval", json=selection).json()
        assert final["phase"] == "final"
        completed = api.post(endpoint + "/approval", json={
            "phase": "final", "approval_hash": final["approval_hash"], "approve": True,
        }).json()
        assert completed["status"] == "completed"
        assert completed["continue_available"]
        continuation = api.post(endpoint + "/continue")
        assert continuation.status_code == 200, continuation.text
        new_state = continuation.json()
        assert new_state["phase"] == "decisiones" and new_state["continued_from"] == state["analysis_id"]
        assert new_state["decisions"][0]["proposal_id"] == chosen["proposal_id"]
        assert new_state["source"]["id"] == source["id"]
        review = "/analyses/" + new_state["analysis_id"]
        final = api.post(review + "/approval", json={
            **selection, "approval_hash": new_state["approval_hash"], "decisions": [
                chosen, {"proposal_id": "COR-002", "action": "aprobar"},
            ],
        }).json()
        assert "Había dos huellas. Inés observó" in final["candidate"][1]["text"]
        assert api.get(endpoint + "/export", params={"type": "manuscrito", "format": "docx"}).status_code == 200

        canon = {"candidates_hash": completed["bible_hash"], "canon_ids": ["CAN-001"]}
        assert api.post(endpoint + "/canon", json={**canon, "candidates_hash": "0" * 64}).status_code == 409
        assert api.post(endpoint + "/canon", json=canon).json()["status"] == "aplicado"
        assert api.post(endpoint + "/canon", json=canon).json()["status"] == "ya_aplicado"
        assert service.repo.canon(source["project_id"])["facts"][0]["name"] == "Inés"
        assert len(service.repo.analyses(source["id"])) == 2
    assert len(provider.calls) == count


def test_restart_reuses_specialists_if_supervision_was_interrupted(service, source, provider, settings, monkeypatch):
    import pytest

    infer = provider.infer

    def interrupted(**kwargs):
        if kwargs["role"] == "supervisor":
            raise RuntimeError("interrupción simulada")
        return infer(**kwargs)

    monkeypatch.setattr(provider, "infer", interrupted)
    with pytest.raises(RuntimeError, match="interrupción simulada"):
        service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    identifier = service.repo.analyses(source["id"])[0]["id"]
    assert service.analysis(identifier)["recoverable"]
    first_calls = provider.calls.copy()
    monkeypatch.setattr(provider, "infer", infer)
    restarted = Service(settings, provider, TestIndex())
    try:
        assert restarted.recover(identifier)["phase"] == "decisiones"
        assert provider.calls == first_calls + [("supervisor", "Verdict")]
    finally:
        restarted.close()


def test_stopped_review_with_only_consultations_accepts_an_author_edit(service, source, provider):
    initial = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    token = initial["analysis_id"]
    consultation = {**initial["observations"][0], "category": "factual", "original": None,
                    "replacement": None, "applicable": False, "start": None}
    service.graph.update_state(service.graph_config(token), {
        "status": "failed", "phase": None, "approval_hash": None,
        "status_message": "supervision · Revisión detenida en el ciclo 0.",
        "observations": [consultation],
    }, as_node="fail_review")
    calls = provider.calls.copy()
    with TestClient(create_app(service)) as api:
        endpoint = f"/analyses/{token}"
        assert api.get(endpoint).json()["manual_available"]
        state = api.post(endpoint + "/manual").json()
        assert state["phase"] == "decisiones"
        draft = {"phase": "decisiones", "approval_hash": state["approval_hash"], "approve": True,
                 "decisions": [{"proposal_id": consultation["id"], "action": "aprobar"}]}
        assert api.post(endpoint + "/draft", json=draft).status_code == 422
        draft["decisions"][0].update(action="editar", anchor="Habían", replacement="Había")
        response = api.post(endpoint + "/draft", json=draft)
        assert response.status_code == 200
        assert "Había dos huellas." in Document(BytesIO(response.content)).paragraphs[1].text
        assert api.get(endpoint).json()["observations"][0]["evidence_ids"] == []
        assert service.repo.version(source["id"])["paragraphs"] == source["paragraphs"]
    assert provider.calls == calls
