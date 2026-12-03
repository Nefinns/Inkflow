from threading import Event
from time import monotonic, sleep

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.schemas import AnalysisIn
from backend.service import Service
from conftest import TestIndex, TestProvider


def wait_until_idle(api, analysis_id):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        state = api.get(f"/analyses/{analysis_id}").json()
        if not state.get("background_active"):
            return state
        sleep(0.02)
    raise AssertionError("El análisis de prueba sigue ocupado.")


def test_review_runs_while_api_serves_other_views(service, source, provider, monkeypatch):
    started, release = Event(), Event()
    infer = provider.infer

    def paused_inference(**kwargs):
        if kwargs["role"] == "coordinador":
            started.set()
            assert release.wait(5)
        return infer(**kwargs)

    monkeypatch.setattr(provider, "infer", paused_inference)
    with TestClient(create_app(service)) as api:
        try:
            job = api.post("/analyses?background=true", json={
                "source_version_id": source["id"], "mode": "controlada",
            })
            assert job.status_code == 202
            analysis_id = job.json()["analysis_id"]
            assert job.headers["Location"] == f"/analyses/{analysis_id}"
            assert started.wait(5)
            second = api.post("/analyses?background=true", json={
                "source_version_id": source["id"], "mode": "analisis",
            })
            assert second.status_code == 202
            other_id = second.json()["analysis_id"]
            assert job.json()["status"] == "queued"
            assert api.get(f"/analyses/{analysis_id}").json()["status"] == "running"
            assert api.get(f"/analyses/{other_id}").json()["status"] == "queued"
            assert api.get("/projects").status_code == 200
            assert api.get(f"/projects/{source['project_id']}/canon").status_code == 200
            active = {entry["analysis_id"]: entry for entry in api.get("/analyses/active").json()}
            assert active[analysis_id]["agents"] == [
                {"role": "coordinador", "phase": "review", "cycle": 0, "status": "running", "latency_ms": None}
            ]
            assert not active[other_id]["agents"]
            assert not api.get(f"/analyses/{analysis_id}").json()["recoverable"]
        finally:
            release.set()

        finished = wait_until_idle(api, analysis_id)
        assert finished["phase"] == "decisiones"
        assert not finished["recoverable"]
        assert wait_until_idle(api, other_id)["phase"] == "final"
        assert api.post(f"/analyses/{analysis_id}/approval?background=true",
                        json={"phase": "decisiones", "approve": True, "decisions": [],
                              "approval_hash": finished["approval_hash"]}).status_code == 202
        assert wait_until_idle(api, analysis_id)["phase"] == "final"
        assert api.get("/analyses/active").json() == []


def test_initial_checkpoint_survives_restart(service, source, settings, monkeypatch):
    monkeypatch.setattr(service, "_submit", lambda state: {"analysis_id": state["analysis_id"]})
    job = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"), background=True)
    analysis_id = job["analysis_id"]
    restarted = Service(settings, provider=TestProvider(), rag=TestIndex())
    try:
        with TestClient(create_app(restarted)) as api:
            saved = api.get(f"/analyses/{analysis_id}").json()
            assert saved["status"] == "interrupted" and saved["recoverable"]
            assert api.post(f"/analyses/{analysis_id}/recover?background=true").status_code == 202
            assert wait_until_idle(api, analysis_id)["phase"] == "decisiones"
    finally:
        restarted.close()
