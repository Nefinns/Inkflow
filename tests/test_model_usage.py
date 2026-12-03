from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openai_codex.generated.v2_all import GetAccountRateLimitsResponse, ThreadTokenUsage
from streamlit.testing.v1 import AppTest

from backend.main import create_app
from backend.providers.codex import CodexProvider, token_metrics
from backend.providers import codex_worker
from backend.providers.base import ProviderError
from backend.schemas import AnalysisIn, RewriteIn
from backend.service import Service
from backend.usage import usage_summary
from conftest import TestIndex


def test_sdk_totals_and_partial_runs():
    last = dict(inputTokens=7, cachedInputTokens=4, outputTokens=2, reasoningOutputTokens=1, totalTokens=9)
    aggregate = dict(inputTokens=70, cachedInputTokens=40, outputTokens=20, reasoningOutputTokens=10, totalTokens=90)
    usage = ThreadTokenUsage.model_validate({"total": aggregate, "last": last})
    run = {"role": "editor", "model": "sol", **token_metrics(usage)}
    result = usage_summary([run, {**run, "total_tokens": None}, {"role": "servicio"}])
    assert result == {"calls": 2, "measured": 1, "models": ["sol"], "total_tokens": 90, "input_tokens": 70,
                      "cached_tokens": 40, "output_tokens": 20, "reasoning_tokens": 10}
    assert usage_summary([{"role": "editor", **token_metrics(None)}])["total_tokens"] is None
    assert usage_summary([{**run, "total_tokens": 0}])["total_tokens"] == 0


def test_quota_worker_reads_account_without_starting_a_turn(tmp_path, monkeypatch):
    window = {"usedPercent": 0, "windowDurationMins": 300, "resetsAt": 1800000000}
    bucket = {"limitId": "codex", "primary": window, "secondary": None}

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def initialize(self):
            pass

        def request(self, method, params, *, response_model):
            assert method == "account/rateLimits/read" and params is None
            assert response_model is GetAccountRateLimitsResponse
            return response_model.model_validate({"rateLimits": bucket, "rateLimitsByLimitId": {
                "codex": bucket, "other": {"secondary": {**window, "windowDurationMins": 10080, "usedPercent": 37}}}})

    monkeypatch.setattr(codex_worker, "CodexClient", Client)
    monkeypatch.setenv("INKFLOW_STAGE_FILE", "")
    result = codex_worker.run({"operation": "quota", "workspace": str(tmp_path)})
    assert [(r["group"], r["minutes"], r["used_percent"]) for r in result["windows"]] == [
        ("codex", 300, 0), ("other", 10080, 37)]


def test_choice_survives_restart_and_is_scoped_to_analysis(settings, source, provider, monkeypatch):
    infer = provider.infer
    calls = []

    def record(**kwargs):
        calls.append(kwargs["model"])
        result = infer(**kwargs)
        result.trace.update(model=kwargs["model"], total_tokens=9, input_tokens=7, output_tokens=2)
        return result

    monkeypatch.setattr(provider, "infer", record)
    monkeypatch.setattr(provider, "status", lambda: {"ready": True, "models": ["a", "b"], "default_model": "a"})
    first = Service(replace(settings, model="a"), provider, TestIndex())
    try:
        state = first.start(AnalysisIn(source_version_id=source["id"], mode="creativa",
                                       allowed_changes=["lenguaje"], model="b"))
        assert state["resolved_model"] == "b" and calls == ["b"] * 5
        with pytest.raises(ValueError, match="no está disponible"):
            first.start(AnalysisIn(source_version_id=source["id"], model="desconocido"))
    finally:
        first.close()

    resumed = Service(replace(settings, model="a"), provider, TestIndex())
    try:
        identifier = state["analysis_id"]
        resumed.resume(identifier, RewriteIn(approve=True, approval_hash=state["approval_hash"]))
        assert calls == ["b"] * 8
        state = resumed.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
        assert calls[8:] == ["a"] * 5 and state["resolved_model"] == "a"
        with TestClient(create_app(resumed)) as api:
            endpoint = f"/analyses/{identifier}/metrics"
            assert isinstance(api.get(endpoint).json(), list)
            assert api.get(endpoint, params={"summary": True}).json()["usage"]["total_tokens"] == 72
    finally:
        resumed.close()


def test_selection_used_in_worker_and_optional_quota_failure(settings, monkeypatch):
    from backend.schemas import Plan
    worker = CodexProvider(replace(settings, model="a"))
    sent = []

    def fake(payload, timeout):
        if payload["operation"] == "quota":
            raise ProviderError("codex_timeout", "Sin respuesta")
        if payload["operation"] == "status":
            return {"ready": True, "models": ["a", "b"], "default_model": "a"}
        sent.append(payload["model"])
        return {"data": {}, "trace": {}, "references": []}
    monkeypatch.setattr(worker, "_worker", fake)
    assert worker.quota()["windows"] == []
    worker.infer(role="editor", model="b", context={}, instructions="", tools={}, project_id="obra", schema=Plan)
    assert sent == ["b"] and worker.settings.model == "a"


def test_ui_chooses_model_and_shows_account_quota(service, source, provider, monkeypatch):
    monkeypatch.setattr(provider, "status", lambda: {"ready": True, "models": ["a", "b"], "default_model": "a"})
    state = service.start(AnalysisIn(source_version_id=source["id"], model="b"))
    frontend = Path(__file__).resolve().parents[1] / "frontend"
    monkeypatch.syspath_prepend(str(frontend))
    import api_client
    sent = []
    with TestClient(create_app(service)) as api:
        def request(method, endpoint, *, raw=False, **kwargs):
            if endpoint == "/codex/quota":
                return {"windows": [{"window": "primary", "group": "codex", "label": "Codex", "minutes": 300,
                                     "used_percent": 18, "resets_at": None}], "read_at": "2026-12-03T10:12:14+00:00"}
            if method == "POST" and endpoint == "/analyses":
                sent.append(kwargs["json"])
                return {"analysis_id": state["analysis_id"]}
            resp = api.request(method, endpoint, **kwargs)
            resp.raise_for_status()
            return resp if raw else resp.json()
        monkeypatch.setattr(api_client, "request", request)
        app = AppTest.from_file(str(frontend / "app.py")).run()
        app.radio(key="studio_nav").set_value("Revisión editorial").run()
        next(b for b in app.button if b.label == "Cargar modelos de mi cuenta").click().run()
        app.selectbox(key=f"model-{source['id']}").select("b")
        next(c for c in app.checkbox if "Autorizo" in c.label).check()
        next(b for b in app.button if b.label == "Analizar manuscrito").click().run()
        assert sent[0]["model"] == "b" and not app.exception
        app.radio(key="studio_nav").set_value("Observabilidad").run()
        next(b for b in app.button if b.label == "Consultar cuota de Codex").click().run()
        assert any(m.label == "Codex · 5 h" and m.value == "18 %" for m in app.metric)
        assert any(m.label == "Tokens registrados" and m.value == "N/D" for m in app.metric)
        assert not app.exception


def test_migration_preserves_historical_last_sample_and_restart(settings, service, source):
    from backend.repository import Repository
    state = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    identifier = state["analysis_id"]
    with service.repo.connect(write=True) as db:
        db.execute("ALTER TABLE agent_run DROP COLUMN total_tokens")
        db.execute("UPDATE agent_run SET input_tokens=41, output_tokens=9 WHERE analysis_id=?", (identifier,))
    repository = Repository(settings.database)
    repository.initialize()
    repository.initialize()
    records = repository.metrics(identifier)
    assert len(records) == 5 and records[0]["input_tokens"] == 41
    assert usage_summary(records)["total_tokens"] is None


def test_background_invalid_model_stops_before_inference(service, source, provider, monkeypatch):
    from test_background_review import wait_until_idle
    monkeypatch.setattr(provider, "status", lambda: {"ready": True, "models": ["a"], "default_model": "a"})
    with TestClient(create_app(service)) as api:
        job = api.post("/analyses?background=true", json={"source_version_id": source["id"], "model": "b"}).json()
        failed = wait_until_idle(api, job["analysis_id"])
        assert failed["status"] == "failed" and "codex_modelo" in failed["status_message"]
        assert not provider.calls
