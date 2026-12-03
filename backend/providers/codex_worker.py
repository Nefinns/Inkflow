"""Proceso aislado para interrumpir inferencias bloqueadas junto con su runtime."""
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from openai_codex import Codex

from backend import schemas
from backend.config import Settings

from .base import ProviderError
from .codex import CodexProvider, metadata, report_stage, runtime_hint


def run(payload: dict) -> dict:
    os.environ["INKFLOW_STAGE_FILE"] = str(Path(payload["workspace"]) / "stage")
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
