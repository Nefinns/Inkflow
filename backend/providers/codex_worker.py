"""Proceso aislado para interrumpir inferencias bloqueadas junto con su runtime."""
import json
import os
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from openai_codex import Codex
from openai_codex.client import CodexClient
from openai_codex.generated.v2_all import GetAccountRateLimitsResponse, RateLimitSnapshot

from backend import schemas
from backend.config import Settings
from backend.corrections import stable_hash

from .base import ProviderError
from .codex import CodexProvider, metadata, report_stage, runtime_hint


def quota_windows(response: GetAccountRateLimitsResponse) -> list[dict]:
    main = response.rate_limits
    groups = dict(response.rate_limits_by_limit_id or {})
    groups.setdefault(main.limit_id or "codex", main)
    windows = []
    for group, value in groups.items():
        try:
            bucket = RateLimitSnapshot.model_validate(value)
        except ValueError:
            continue
        for slot in ("primary", "secondary"):
            window = getattr(bucket, slot)
            if window is not None:
                windows.append({"group": group, "window": slot, "label": bucket.limit_name or group,
                                "minutes": window.window_duration_mins, "used_percent": window.used_percent,
                                "resets_at": window.resets_at})
    return windows


def run(payload: dict) -> dict:
    os.environ["INKFLOW_STAGE_FILE"] = str(Path(payload["workspace"]) / "stage")
    if payload["operation"] == "quota":
        try:
            with CodexClient() as client:
                client.initialize()
                result = client.request("account/rateLimits/read", None, response_model=GetAccountRateLimitsResponse)
                return {"windows": quota_windows(result), "read_at": datetime.now(timezone.utc).isoformat(),
                        "account_key": stable_hash(result.account_id) if result.account_id else None}
        except Exception as exc:
            raise ProviderError("codex_cuota", "No se pudo consultar la cuota de esta cuenta.") from exc
    if payload["operation"] == "status":
        stage = "arranque"
        try:
            report_stage(stage)
            with Codex() as codex:
                stage = "sesión"
                report_stage(stage)
                return metadata(codex)
        except Exception as error:
            detail = f"\n{type(error).__name__}: {error}" if payload.get("diagnostic_detail") else ""
            raise ProviderError("codex_runtime", f"{stage} · {runtime_hint(error)}{detail}") from error
    schema = getattr(schemas, payload["schema"])
    return asdict(CodexProvider(Settings())._infer_local(
        instructions=payload["instructions"], context=payload["context"], schema=schema,
        tool_env=payload["tool_env"], tools=payload["tools"], effort=payload["effort"], selected_model=payload["model"],
        workspace=payload["workspace"],
    ))


if __name__ == "__main__":
    try:
        response = run(json.loads(sys.stdin.buffer.read()))
    except ProviderError as error:
        response = {"error": {"code": error.code, "message": str(error),
                              "trace": error.trace, "repairable": error.repairable}}
    sys.stdout.write(json.dumps(response, ensure_ascii=True))
