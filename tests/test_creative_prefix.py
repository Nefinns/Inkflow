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


def test_creative_selection_export_and_attributed_sources(service, source, provider, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.main import create_app

    manuscript = service.load(source["project_id"], "Relato", "es", "relato.md",
                              b"Fue en 1890.\n\nOtro parrafo.\n\nHabian dos huellas.", False)
    infer = provider.infer
    ref = {"id": "WIKI-7", "title": "Acontecimiento", "url": "https://es.wikipedia.org/w/index.php?oldid=7",
           "revision": 7, "extract": "El acontecimiento tuvo lugar en 1891.", "page_id": 7}

    def reports(**kwargs):
        result = infer(**kwargs)
        if kwargs["role"] == "narrativo":
            result.references.append(ref)
            result.data["observations"].append({
                "category": "factual", "paragraph_id": "P-0001", "description": "Año",
                "explanation": "Fecha consultada.", "severity": "media", "original": "1890",
                "replacement": "1891", "start": 7, "evidence_ids": ["WIKI-7"],
            })
        if kwargs["schema"].__name__ == "CreativeText":
            result.data["text"] = kwargs["context"]["text"].replace("1890", "1891").replace("Habian", "Había")
        return result

    monkeypatch.setattr(provider, "infer", reports)
    state = service.start(AnalysisIn(source_version_id=manuscript["id"], mode="creativa",
                                    verify_real_world=True, allowed_changes=["lenguaje"]))
    endpoint = "/analyses/" + state["analysis_id"]
    with TestClient(create_app(service)) as api:
        ready = api.post(endpoint + "/rewrite", json={"approve": True, "approval_hash": state["approval_hash"]}).json()
        assert ready["phase"] == "final"
        assert ready["creative_sources"] == {"D-001": ["WIKI-7"]}
        approval = {"phase": "final", "approve": True, "approval_hash": ready["approval_hash"],
                    "creative_diff_ids": ["D-001"]}
        draft = api.post(endpoint + "/creative-draft", json=approval)
        assert draft.status_code == 200
        assert api.post(endpoint + "/approval", json={**approval, "creative_diff_ids": ["D-999"]}).status_code == 422
        final = api.post(endpoint + "/approval", json=approval).json()
        assert final["status"] == "completed"
        assert [row["text"] for row in final["candidate"]] == ["Fue en 1891.", "Otro parrafo.", "Habian dos huellas."]
        report = api.get(endpoint + "/export", params={"type": "informe", "format": "md"})
        assert "WIKI-7 · Acontecimiento · https://es.wikipedia.org/" in report.text
        assert "D-002" not in report.text
