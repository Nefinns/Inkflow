import subprocess
import sys
from dataclasses import replace
from time import monotonic

import pytest

from backend.providers.base import ProviderError
from backend.providers.codex import CodexProvider


def test_process_deadline_recovers_last_stage(settings, monkeypatch):
    start_process = subprocess.Popen
    processes = []
    code = (
        "import json, pathlib, sys, time; "
        "p=json.load(sys.stdin); "
        "(pathlib.Path(p['workspace'])/'stage').write_text('inferencia', encoding='utf-8'); "
        "time.sleep(30)"
    )

    def fake_worker(args, **kwargs):
        process = start_process([sys.executable, "-c", code], **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", fake_worker)
    # Guardar el ejecutor real de taskkill cuando esta prueba se corre en Windows.
    if sys.platform == "win32":
        monkeypatch.setattr(subprocess, "Popen", lambda args, **kwargs:
                            start_process(args, **kwargs) if args[0] == "taskkill" else fake_worker(args, **kwargs))
    provider = CodexProvider(settings)
    start = monotonic()
    with pytest.raises(ProviderError, match="editor · inferencia") as error:
        provider._worker({"operation": "infer", "role": "editor"}, 1)
    assert error.value.code == "codex_timeout"
    assert not error.value.repairable
    assert monotonic() - start < 12
    assert processes[0].poll() is not None


def test_session_metadata_reused_across_roles(settings, monkeypatch):
    provider = CodexProvider(replace(settings, model=None))
    requests = []

    def worker(payload, timeout):
        requests.append(payload)
        if payload["operation"] == "status":
            return {"ready": True, "models": ["test"], "default_model": "test"}
        return {"data": {}, "trace": {}, "references": []}

    from backend.schemas import Plan

    monkeypatch.setattr(provider, "_worker", worker)
    assert provider.status()["ready"]
    for role in ("coordinador", "editor"):
        provider.infer(role=role, instructions="", context={}, schema=Plan, project_id="obra",
                       tools={"canon": ("consultar_canon",)})
    assert [item["operation"] for item in requests] == ["status", "infer", "infer"]
    assert requests[-1]["model"] == "test"
    assert str(settings.database) in requests[-1]["tool_env"]["canon"].values()
