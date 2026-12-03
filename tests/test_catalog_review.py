from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.main import create_app
from backend.schemas import AnalysisIn, ApprovalIn
from backend.service import Conflict
from backend.workflow import decision_checkpoint

OLD = "El Relojero de la Plaza Mayor"
NEW = "El relojero de la Plaza Mayor"


@pytest.fixture
def review(service, source):
    doc = service.load(source["project_id"], OLD, "es", "reloj.md",
                       f"# {NEW}\n\nHabían dos huellas.".encode(), False)
    state = service.start(AnalysisIn(source_version_id=doc["id"], mode="controlada"))
    token = state["analysis_id"]
    note = {**state["observations"][0], "paragraph_id": None, "category": "publicacion",
            "original": OLD, "replacement": NEW, "start": None, "applicable": False}
    items = [{**note, "id": f"COR-{i:03}"} for i in range(1, 12)]
    changes = {"observations": items, "manual_origin": "Revisión detenida"}
    config = service.graph_config(token)
    service.graph.update_state(config, {**changes, **decision_checkpoint({**state, **changes})}, as_node="control_pending")
    service.graph.invoke(None, config)
    return service.analysis(token)


def preview(service, review, action="catalogo", **changes):
    decision = {"proposal_id": "COR-008", "action": action}
    if action == "catalogo":
        decision.update(anchor=OLD, replacement=NEW)
    decision.update(changes)
    return service.resume(review["analysis_id"], ApprovalIn(phase="decisiones", approval_hash=review["approval_hash"],
                                                            approve=True, decisions=[decision]))


@pytest.mark.parametrize("action,approve,canon", [
    ("catalogo", True, False), ("catalogo", True, True), ("catalogo", False, False), ("revisada", True, False)])
def test_catalog_or_acknowledgement_never_patches_heading(service, review, action, approve, canon):
    source = review["source"]
    token = review["analysis_id"]
    assert "COR-008" in review["catalog_proposals"]
    assert "COR-008" not in review["correction_locations"]
    state = preview(service, review, action)
    assert state["candidate"] == source["paragraphs"] and not state["diff"]
    assert service.repo.version(source["id"])["title"] == OLD
    state = service.resume(token, ApprovalIn(phase="final", approval_hash=state["approval_hash"], approve=approve,
                                             canon_ids=["CAN-001"] if canon else []))
    assert state["status"] == ("completed" if approve else "rejected")
    saved = service.repo.version(source["id"])
    assert saved["title"] == (NEW if approve and action == "catalogo" else OLD)
    assert saved["paragraphs"] == source["paragraphs"]
    assert len(service.repo.versions(source["manuscript_id"])) == 1


def test_reject_stale_catalog_or_arbitrary_new_title(service, review):
    with pytest.raises(ValueError, match="catálogo"):
        preview(service, review, replacement="Título de otra obra")
    state = preview(service, review)
    with service.repo.connect(write=True) as db:
        db.execute("UPDATE manuscript SET title=? WHERE id=?", ("Otra edición", review["source"]["manuscript_id"]))
    with pytest.raises(Conflict):
        service.resume(review["analysis_id"], ApprovalIn(phase="final", approve=True, approval_hash=state["approval_hash"]))
    assert service.analysis(review["analysis_id"])["phase"] == "final"


def test_screen_eight_of_eleven_and_manual_case_difference(service, review, monkeypatch):
    token = review["analysis_id"]
    frontend = Path(__file__).resolve().parents[1] / "frontend"
    monkeypatch.syspath_prepend(str(frontend))
    import api_client

    with TestClient(create_app(service)) as api:
        def request(method, url, *, raw=False, **kwargs):
            response = api.request(method, url, **kwargs)
            response.raise_for_status()
            return response if raw else response.json()

        monkeypatch.setattr(api_client, "request", request)
        app = AppTest.from_file(str(frontend / "app.py")).run()
        app.radio(key="studio_nav").set_value("Revisión editorial").run()
        target = review["source"]["manuscript_id"]
        selector = app.selectbox(key=f"work-{review['source']['project_id']}")
        selector.select(target).run()
        app.session_state[f"studio-selected-{token}"] = "COR-008"
        app.run()
        assert any("Corrección 8 de 11" in s.value for s in app.subheader)
        next(b for b in app.button if b.label == "Aceptar título de catálogo").click().run()
        assert app.session_state[f"decisions-{token}"]["COR-008"]["action"] == "catalogo"
        app.text_area(key=f"manual-anchor-{token}-P-0001").set_value(OLD).run()
        next(b for b in app.button if b.label == "Usar el fragmento del manuscrito").click().run()
        assert app.text_area(key=f"manual-anchor-{token}-P-0001").value == NEW
        next(a for a in app.text_area if a.label.startswith("Reemplazo (")).set_value(NEW)
        next(b for b in app.button if b.label == "Agregar a las propuestas").click().run()
        assert any("ya contiene" in i.value for i in app.info)
        assert not app.exception
