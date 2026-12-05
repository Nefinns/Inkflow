from io import BytesIO

from docx import Document
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.schemas import AnalysisIn, ApprovalIn
from backend.workflow import decision_checkpoint


def with_observations(service, state, items):
    config = service.graph_config(state["analysis_id"])
    service.graph.update_state(config, {"observations": items, **decision_checkpoint({**state, "observations": items})},
                               as_node="control_pending")
    service.graph.invoke(None, config)
    return service.analysis(state["analysis_id"])


def test_overlap_blocks_approval_but_old_selection_can_download_docx(service, source):
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    first = state["observations"][0]
    overlapping = {**first, "id": "COR-002", "original": "Habían dos", "replacement": "Hubo dos"}
    independent = {**first, "id": "COR-003", "original": "miró", "replacement": "observó", "start": None}
    state = with_observations(service, state, [first, overlapping, independent])
    endpoint = f"/analyses/{state['analysis_id']}"
    body = {"phase": "decisiones", "approve": True, "approval_hash": state["approval_hash"]}
    decisions = [{"proposal_id": item["id"], "action": "aprobar"} for item in [first, overlapping, independent]]
    with TestClient(create_app(service)) as api:
        check = api.post(endpoint + "/validate-corrections", json={**body, "decisions": decisions})
        assert check.status_code == 422 and "COR-001 y COR-002" in check.text
        assert api.post(endpoint + "/approval", json={**body, "decisions": decisions}).status_code == 422
        bulk = api.post(endpoint + "/validate-corrections?bulk=true", json=body).json()
        assert [item["proposal_id"] for item in bulk["added"]] == ["COR-001", "COR-003"]
        assert "COR-002" in bulk["skipped"][0]
        draft = api.post(endpoint + "/draft", json={**body, "decisions": decisions})
        assert draft.status_code == 200 and draft.headers["X-InkFlow-Skipped-Overlaps"] == '["COR-002"]'
        assert Document(BytesIO(draft.content)).paragraphs[1].text == "Había dos huellas. Inés observó el faro desde el muelle."
        final = api.post(endpoint + "/approval", json={**body, "decisions": bulk["added"]}).json()
        assert final["phase"] == "final" and final["candidate"][1]["text"].startswith("Había dos huellas.")


def test_auto_rewrite_waits_at_final_and_whole_candidate_can_be_saved(service, source, provider):
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="creativa",
                                     auto_rewrite=True, allowed_changes=["lenguaje"]))
    assert state["phase"] == "final"
    assert provider.calls.count(("editor", "CreativeText")) == 1
    assert len(service.repo.versions(source["manuscript_id"])) == 1
    with service.repo.connect() as db:
        audit = db.execute("SELECT phase,approved FROM approval WHERE analysis_id=?",
                           (state["analysis_id"],)).fetchall()
    assert [tuple(row) for row in audit] == [("creativa", 1)]
    final = service.resume(state["analysis_id"], ApprovalIn(phase="final", approve=True,
                                                             approval_hash=state["approval_hash"]))
    assert final["status"] == "completed"
    assert service.repo.version(final["final_version_id"])["paragraphs"] == state["candidate"]


def test_project_synopsis_author_suggestions_and_manual_update(service, source):
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    first = state["observations"][0]
    values = {"author": "Inés Prado", "description": "Dos huellas al borde del muelle."}
    items = [{**first, "id": f"CAT-{field}", "original": source[field], "replacement": value,
              "catalog_field": field, "category": "publicacion", "paragraph_id": None}
             for field, value in values.items()]
    state = with_observations(service, state, items)
    assert state["catalog_fields"] == {item["id"]: item["catalog_field"] for item in items}
    decisions = [{"proposal_id": item["id"], "action": "catalogo", "catalog_field": item["catalog_field"],
                  "anchor": item["original"], "replacement": item["replacement"]} for item in items]
    preview = service.resume(state["analysis_id"], ApprovalIn(phase="decisiones", approve=True,
                             approval_hash=state["approval_hash"], decisions=decisions))
    assert service.repo.version(source["id"])["author"] == source["author"]
    done = service.resume(state["analysis_id"], ApprovalIn(phase="final", approve=True,
                          approval_hash=preview["approval_hash"], canon_ids=["CAN-001"]))
    assert done["status"] == "completed"
    metadata = service.repo.version(source["id"])
    assert all(metadata[field] == value for field, value in values.items())
    assert metadata["paragraphs"] == source["paragraphs"]
    with TestClient(create_app(service)) as api:
        endpoint = f"/projects/{source['project_id']}/metadata"
        body = {"author": "Inés Prado", "description": "", "expected_author": values["author"],
                "expected_description": values["description"]}
        assert api.patch(endpoint, json=body).json()["description"] == ""
        assert api.patch(endpoint, json=body).status_code == 409


def test_creative_buttons_submit_expected_scopes(service, source, monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    frontend = Path(__file__).resolve().parents[1] / "frontend"
    monkeypatch.syspath_prepend(str(frontend))
    import api_client

    state = service.start(AnalysisIn(source_version_id=source["id"], mode="creativa",
                                     auto_rewrite=True, allowed_changes=["lenguaje"]))
    token = state["analysis_id"]
    posted = []
    with TestClient(create_app(service)) as api:
        def request(method, endpoint, *, raw=False, **kwargs):
            if method == "POST" and endpoint in ("/analyses", f"/analyses/{token}/approval"):
                posted.append(kwargs["json"])
                return {"analysis_id": token}
            response = api.request(method, endpoint, **kwargs)
            response.raise_for_status()
            return response if raw else response.json()

        monkeypatch.setattr(api_client, "request", request)
        app = AppTest.from_file(str(frontend / "app.py")).run()
        app.radio(key="studio_nav").set_value("Revisión editorial").run()
        next(c for c in app.checkbox if "Autorizo" in c.label).check()
        next(b for b in app.button if b.label == "Generar corrección automática").click().run()
        assert posted[0]["auto_rewrite"] is True and not app.exception
        next(b for b in app.button if b.label == "Limpiar selección").click().run()
        assert app.multiselect(key=f"creative-selection-{token}").value == []
        next(b for b in app.button if b.label == "Aprobar todo y guardar").click().run()
        assert posted[-1]["approve"] and posted[-1]["creative_diff_ids"] is None and not app.exception
