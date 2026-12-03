import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.providers.base import ProviderError
from backend.schemas import AnalysisIn
from backend.service import Service
from conftest import TestIndex


@pytest.mark.parametrize("mode", ["controlada", "creativa", "analisis"])
def test_manual_from_zero_reports_through_download(service, settings, provider, source, monkeypatch, mode):
    attempts = []

    def offline(**kwargs):
        attempts.append(kwargs["role"])
        raise ProviderError("codex_cuota", "Se agotó la cuota.")

    monkeypatch.setattr(provider, "infer", offline)
    state = service.start(AnalysisIn(source_version_id=source["id"], mode=mode, allowed_changes=["lenguaje"]))
    assert state["status"] == "failed" and state["manual_available"]
    origin = "/analyses/" + state["analysis_id"]
    restarted = Service(settings, provider, TestIndex())
    try:
        with TestClient(create_app(restarted)) as api:
            manual = api.post(origin + "/manual").json()
            assert manual["phase"] == "decisiones" and manual["observations"] == []
            endpoint = "/analyses/" + manual["analysis_id"]
            assert api.post(origin + "/manual").json()["analysis_id"] == manual["analysis_id"]
            if mode != "controlada":
                assert endpoint != origin and api.get(origin).json()["status"] == "failed"
            edit = {"approval_hash": manual["approval_hash"], "paragraph_id": "P-0002",
                    "original": "Habían", "replacement": "Había"}
            assert api.post(endpoint + "/manual-proposals", json={**edit, "position": 2}).status_code == 422
            assert api.post(endpoint + "/manual-proposals", json={**edit, "original": "a"}).status_code == 422
            response = api.post(endpoint + "/manual-proposals", json=edit)
            assert response.status_code == 200, response.text
            revised = response.json()
            assert revised["approval_hash"] != edit["approval_hash"]
            assert api.post(endpoint + "/manual-proposals", json=edit).status_code == 409
            decision = {"approve": True, "phase": "decisiones", "approval_hash": revised["approval_hash"],
                        "decisions": [{"proposal_id": revised["observations"][0]["id"], "action": "aprobar"}]}
            assert api.post(endpoint + "/draft", json=decision).status_code == 200
            preview = api.post(endpoint + "/approval", json=decision)
            assert preview.status_code == 200, preview.text
            assert preview.json()["phase"] == "final"
            assert len(restarted.repo.versions(source["manuscript_id"])) == 1
            final = api.post(endpoint + "/approval", json={"approve": True, "phase": "final",
                                                           "approval_hash": preview.json()["approval_hash"]}).json()
            assert final["status"] == "completed" and final["final_version_id"]
            exported = api.get(endpoint + "/export", params={"type": "manuscrito", "format": "txt"})
            assert "Había dos huellas." in exported.text
            assert restarted.repo.version(source["id"])["paragraphs"] == source["paragraphs"]
    finally:
        restarted.close()
    assert attempts == ["coordinador"]


@pytest.mark.parametrize("manual", [False, True])
def test_partial_specialists_survive_mid_node_restart(service, source, settings, provider, monkeypatch, manual):
    attempts = []
    infer = provider.infer

    def interrupted(**kwargs):
        attempts.append(kwargs["role"])
        if kwargs["role"] == "narrativo":
            raise RuntimeError("interrupción de prueba")
        return infer(**kwargs)

    monkeypatch.setattr(provider, "infer", interrupted)
    with pytest.raises(RuntimeError, match="interrupción de prueba"):
        service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    token = service.repo.analyses(source["id"])[0]["id"]
    restarted = Service(settings, provider, TestIndex())
    try:
        state = restarted.analysis(token)
        assert state["manual_available"] and state["recoverable"] and state["status"] == "interrupted"
        assert set(state["results"]) == {"coordinador", "editor", "editorial"}
        assert state["observations"][0]["original"] == "Habían"
        before = list(provider.calls)
        monkeypatch.setattr(provider, "infer", infer)
        if manual:
            state = restarted.open_manual_review(token)
            assert provider.calls == before
        else:
            state = restarted.recover(token)
            assert provider.calls[len(before):] == [("narrativo", "EditorialResult"), ("supervisor", "Verdict")]
        assert state["phase"] == "decisiones" and state["observations"][0]["applicable"]
    finally:
        restarted.close()


def test_interrupted_before_initialize_can_open_manual(service, source, provider, monkeypatch):
    monkeypatch.setattr(service, "_submit", lambda state: state)
    queued = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"), background=True)
    manual = service.open_manual_review(queued["analysis_id"])
    assert manual["manual_origin"] and manual["phase"] == "decisiones" and provider.calls == []


def test_streamlit_opens_manual_adds_and_accepts_first_change(service, source, provider, monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest

    from backend.providers.base import ProviderError

    def offline(**kwargs):
        raise ProviderError("codex_cuota", "Cuota agotada.")
    monkeypatch.setattr(provider, "infer", offline)
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    token = state["analysis_id"]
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
        next(b for b in app.button if b.label == "Abrir revisión manual").click().run()
        app.selectbox(key=f"manual-paragraph-{token}").select("P-0002").run()
        app.text_area(key=f"manual-anchor-{token}-P-0002").set_value("Habían").run()
        next(a for a in app.text_area if a.label.startswith("Reemplazo (")).set_value("Había")
        next(b for b in app.button if b.label == "Agregar a las propuestas").click().run()
        assert not app.exception
        next(b for b in app.button if b.label == "Aceptar").click().run()
        assert not app.exception
        decisions = app.session_state[f"decisions-{token}"]
        assert len(decisions) == 1 and next(iter(decisions.values()))["action"] == "aprobar"


def test_manual_does_not_wait_for_another_analysis(service, source, provider, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from langgraph.graph import START

    pending = service._initial_state(AnalysisIn(source_version_id=source["id"], mode="controlada"), background=True)
    service.graph.update_state(service.graph_config(pending["analysis_id"]), pending, as_node=START)
    started, release = Event(), Event()
    infer = provider.infer

    def slow(**kwargs):
        if kwargs["role"] == "coordinador":
            started.set()
            assert release.wait(5)
        return infer(**kwargs)

    monkeypatch.setattr(provider, "infer", slow)
    with ThreadPoolExecutor(max_workers=1) as pool:
        service.start(AnalysisIn(source_version_id=source["id"]), background=True)
        assert started.wait(5)
        try:
            manual = pool.submit(service.open_manual_review, pending["analysis_id"]).result(timeout=2)
            assert manual["phase"] == "decisiones"
        finally:
            release.set()


def test_restart_between_manual_checkpoint_and_button_activation(service, source, provider):
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    token = state["analysis_id"]
    calls = provider.calls.copy()
    service.graph.update_state(service.graph_config(token), {"manual_origin": "Recuperación"},
                               as_node="control_pending")
    saved = service.analysis(token)
    assert saved["manual_available"] and saved["recoverable"]
    reopened = service.open_manual_review(token)
    assert reopened["phase"] == "decisiones" and not reopened["recoverable"]
    assert reopened["approval_hash"] == state["approval_hash"]
    assert provider.calls == calls


def test_veto_without_repair_targets_does_not_repeat_identical_supervision(service, source, provider, monkeypatch):
    infer = provider.infer

    def veto(**kwargs):
        result = infer(**kwargs)
        if kwargs["role"] == "supervisor":
            result.data.update(approved=False, roles_to_repair=[])
        return result

    monkeypatch.setattr(provider, "infer", veto)
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="analisis"))
    assert state["status"] == "failed" and state["manual_available"] and state["cycle"] == 0
    assert provider.calls.count(("supervisor", "Verdict")) == 1
