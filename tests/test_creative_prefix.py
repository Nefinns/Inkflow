from dataclasses import replace

import pytest

from backend.exporters import export
from backend.schemas import AnalysisIn, ApprovalIn, RewriteIn
from backend.service import Service
from backend.tools import split_at_words
from conftest import TestIndex


def test_limit_on_paragraph_boundary_keeps_remainder():
    first = {"id": "P-0001", "text": "Árbol azul.", "heading": 0, "page": None}
    second = {**first, "id": "P-0002", "text": "Otra página."}
    assert split_at_words([first, second], 2) == ([first], [second], False)


def test_partial_creative_edit_preserves_remainder(settings, source, provider, monkeypatch):
    original_infer = provider.infer
    seen = []

    def capture(**kwargs):
        seen.append(kwargs["context"])
        return original_infer(**kwargs)

    monkeypatch.setattr(provider, "infer", capture)
    studio = Service(replace(settings, creative_words=7), provider=provider, rag=TestIndex())
    source = studio.load(source["project_id"], "Fragmento", "es", "fragmento.md",
                         ("# Capítulo 1\n\n" + source["paragraphs"][1]["text"].replace("muelle", "ZAFIRO_RESERVADO")).encode(), False)
    options = {"source_version_id": source["id"], "mode": "creativa", "allowed_changes": ["lenguaje"]}
    try:
        with pytest.raises(ValueError, match="primeras 7 palabras"):
            studio.start(AnalysisIn(**options))
        initial = studio.start(AnalysisIn(**options, allow_creative_prefix=True))
        token = initial["analysis_id"]
        result = studio.resume(token, RewriteIn(approve=True, approval_hash=initial["approval_hash"]))
        assert result["phase"] == "final", result
        assert all("ZAFIRO_RESERVADO" not in str(context) for context in seen)
        tail = source["paragraphs"][1]["text"].split("miró", 1)[1]
        assert result["candidate"][1]["text"].endswith(tail)
        assert "Había dos huellas" in result["candidate"][1]["text"]
        final = studio.resume(token, ApprovalIn(approve=True, phase="final", approval_hash=result["approval_hash"]))
        assert tail in export(final, "manuscrito", "txt", [])[0].decode("utf-8")
        assert studio.repo.version(source["id"])["paragraphs"] == source["paragraphs"]
    finally:
        studio.close()


def test_creative_retry_reuses_rewrite_when_justification_is_incomplete(service, source, provider, monkeypatch):
    infer = provider.infer
    calls = []

    def report_once_incomplete(**kwargs):
        result = infer(**kwargs)
        schema = kwargs["schema"].__name__
        calls.append(schema)
        if schema == "CreativeReport" and calls.count("CreativeReport") == 1:
            result.data["justifications"] = []
        return result

    monkeypatch.setattr(provider, "infer", report_once_incomplete)
    start = service.start(AnalysisIn(source_version_id=source["id"], mode="creativa", allowed_changes=["lenguaje"]))
    state = service.resume(start["analysis_id"], RewriteIn(approve=True, approval_hash=start["approval_hash"]))
    assert state["phase"] == "final"
    assert calls.count("CreativeText") == 1
    assert calls.count("CreativeReport") == 2
