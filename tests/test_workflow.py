import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.exporters import export
from backend.main import create_app
from backend.schemas import AnalysisIn, ApprovalIn, RewriteIn
from backend.service import Conflict, Service
from conftest import TestIndex


def approval(state, approve=True, **options):
    return ApprovalIn(phase=state["phase"], approval_hash=state["approval_hash"], approve=approve, **options)


def test_restart_patch_final_and_real_canon_mcp(service, source, provider, settings):
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    assert state["phase"] == "decisiones"
    assert state["observations"][0]["evidence_ids"] == []
    assert len(provider.calls) == 5
    token = state["analysis_id"]
    restarted = Service(settings, provider, TestIndex())
    try:
        assert restarted.analysis(token)["approval_hash"] == state["approval_hash"]
        next_state = restarted.resume(token, approval(state, decisions=[
            {"proposal_id": "COR-001", "action": "aprobar"},
        ]))
        assert next_state["phase"] == "final"
        assert len(service.repo.versions(source["manuscript_id"])) == 1
        with pytest.raises(Conflict):
            restarted.resume(token, approval(state))
        completed = restarted.resume(token, approval(next_state, canon_ids=["CAN-001"]))
        assert completed["status"] == "completed"
        assert "Había dos huellas." in service.repo.version(completed["final_version_id"])["paragraphs"][1]["text"]
        assert "Habían dos huellas." in service.repo.version(source["id"])["paragraphs"][1]["text"]
        assert service.repo.canon(source["project_id"])["facts"][0]["name"] == "Inés"
        assert service.repo.metrics(token)[-1]["tools"][0]["tool"] == "guardar_canon"
        with pytest.raises(Conflict):
            restarted.resume(token, approval(next_state))
        content, _, _ = export(completed, "evidencia", "json", service.repo.metrics(token))
        assert len(json.loads(content)["role_runs"]) == 6
    finally:
        restarted.close()


def test_reject_all_keeps_original(service, source):
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    ready = service.resume(state["analysis_id"], approval(state))
    completed = service.resume(state["analysis_id"], approval(ready))
    assert not completed["final_version_id"]
    assert len(service.repo.versions(source["manuscript_id"])) == 1
    with pytest.raises(PermissionError):
        export(completed, "manuscrito", "docx", [])


def test_reject_final_no_write(service, source):
    state = service.start(AnalysisIn(source_version_id=source["id"]))
    rejected = service.resume(state["analysis_id"], approval(state, False))
    assert rejected["status"] == "rejected"
    assert not service.repo.canon(source["project_id"])["facts"]
    assert export(rejected, "reporte", "md", [])[0].startswith(b"# Reporte")


@pytest.mark.parametrize("incomplete", [False, True])
def test_creative_requires_two_approvals_and_every_diff(service, provider, source, incomplete):
    provider.incomplete_report = incomplete
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="creativa", allowed_changes=["lenguaje"]))
    assert state["phase"] == "creativa"
    assert not any(stage == "CreativeText" for _, stage in provider.calls)
    token = state["analysis_id"]
    ready = service.resume(token, RewriteIn(approve=True, approval_hash=state["approval_hash"]))
    assert len(service.repo.versions(source["manuscript_id"])) == 1
    if incomplete:
        assert ready["status"] == "failed"
        assert ready["cycle"] == 3
        with pytest.raises(PermissionError):
            export(ready, "informe", "md", [])
    else:
        assert ready["phase"] == "final"
        completed = service.resume(token, approval(ready))
        assert completed["status"] == "completed"
        assert completed["final_version_id"]
        content, _, _ = export(completed, "informe", "pdf", [])
        assert content.startswith(b"%PDF")


def test_supervisor_retry_ceiling(service, source, provider):
    provider.reject = True
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    assert state["status"] == "failed"
    assert state["cycle"] == 3
    assert provider.calls.count(("editor", "EditorialResult")) == 4
    assert provider.calls.count(("coordinador", "Plan")) == 1


def test_unknown_approval_and_cross_project(service, source):
    with pytest.raises(ValueError, match="autorización"):
        service.repo.save_canon(source["project_id"], [], "fake")
    with service.repo.connect() as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO analysis(id,source_version_id,mode) VALUES ('x','missing','analisis')")


def test_api_happy_path_conflicts_and_missing(service, source):
    with TestClient(create_app(service)) as api:
        assert api.get("/health").status_code == 200
        assert api.get("/versions/unknown").status_code == 404
        bad = api.post("/manuscripts", data={"project_id": source["project_id"], "title": "Bad"},
                       files={"file": ("image.gif", b"a")})
        assert bad.status_code == 422
        response = api.post("/analyses", json={"source_version_id": source["id"], "mode": "controlada"})
        assert response.status_code == 201, response.text
        state = response.json()
        endpoint = "/analyses/" + state["analysis_id"]
        assert api.get(endpoint + "/export", params={"type": "manuscrito", "format": "docx"}).status_code == 409
        assert api.post(endpoint + "/approval", json={"phase": "final", "approve": True,
                                                     "approval_hash": "a" * 64}).status_code == 409
        assert api.get(endpoint + "/export", params={"type": "reporte", "format": "pdf"}).content.startswith(b"%PDF")


def test_commit_recovery_preserves_version_and_canon_atomicity(service, source, monkeypatch):
    from backend import workflow
    from backend.service import Unavailable

    state = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    token = state["analysis_id"]
    ready = service.resume(token, approval(state, decisions=[{"proposal_id": "COR-001", "action": "aprobar"}]))
    call = workflow.call_server

    def interrupted(*args, **kwargs):
        raise TimeoutError("MCP detenido antes de confirmar")

    monkeypatch.setattr(workflow, "call_server", interrupted)
    with pytest.raises(Unavailable):
        service.resume(token, approval(ready, canon_ids=["CAN-001"]))
    assert service.analysis(token)["recoverable"]
    assert len(service.repo.versions(source["manuscript_id"])) == 1
    assert not service.repo.canon(source["project_id"])["facts"]
    monkeypatch.setattr(workflow, "call_server", call)
    recovered = service.recover(token)
    assert recovered["status"] == "completed"
    assert len(service.repo.versions(source["manuscript_id"])) == 2
    assert len(service.repo.canon(source["project_id"])["facts"]) == 1
