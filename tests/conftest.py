"""Dobles exclusivos de prueba. Producción siempre llama a Codex y a ONNX."""
from dataclasses import replace

import pytest

from backend.config import Settings
from backend.providers.base import Inference
from backend.service import Service


class TestIndex:
    __test__ = False

    def ready(self):
        return True

    def search(self, query, analysis_id=None):
        return []


class TestProvider:
    __test__ = False

    def __init__(self, reject=False, incomplete_report=False):
        self.calls = []
        self.reject = reject
        self.incomplete_report = incomplete_report

    def status(self):
        return {"ready": True}

    def infer(self, *, role, instructions, context, schema, project_id, tools, model=None):
        self.calls.append((role, schema.__name__))
        if schema.__name__ == "Plan":
            data = {"summary": "Plan de la prueba", "priorities": ["Concordancia"]}
        elif schema.__name__ == "EditorialResult":
            data = {"summary": "Resultado de prueba", "observations": [], "canon": []}
            if role == "editor":
                data["observations"] = [{
                    "category": "gramatica", "catalog_field": None, "paragraph_id": "P-0002", "description": "Concordancia impersonal",
                    "explanation": "El verbo haber impersonal va en singular.", "severity": "media",
                    "original": "Habían", "replacement": "Había", "start": 0, "evidence_ids": ["CITA_INEXISTENTE"],
                }]
            if role == "narrativo":
                data["canon"] = [{"name": "Inés", "kind": "personaje", "attribute": "ubicación",
                                  "value": "muelle", "paragraph_id": "P-0002"}]
        elif schema.__name__ == "Verdict":
            data = {"approved": not self.reject, "feedback": "Resultado del supervisor de prueba.",
                    "roles_to_repair": ["editor"]}
        elif schema.__name__ == "CreativeText":
            data = {"text": context["text"].replace("Habían", "Había").replace("miró el faro", "observó el faro")}
        else:
            data = {"summary": "Justificaciones de prueba", "justifications": [
                {"diff_id": item["id"], "category": "lenguaje", "reason": "Ajuste de lenguaje.", "impact": "Sin cambio de trama."}
                for item in context["diff"]
            ] if not self.incomplete_report else []}
        return Inference(schema.model_validate(data).model_dump(), {}, [])


@pytest.fixture
def settings(tmp_path):
    return replace(Settings(), model=None, database=tmp_path / "test.db", checkpoints=tmp_path / "checkpoints.db")


@pytest.fixture
def provider():
    return TestProvider()


@pytest.fixture
def service(settings, provider):
    instance = Service(settings, provider, TestIndex())
    yield instance
    instance.close()


@pytest.fixture
def source(service):
    project = service.repo.create_project({"title": "El eco", "author": "Ejemplo ficticio",
                                          "description": "Prueba.", "genre": "realista"})
    body = "# Capítulo 1\n\nHabían dos huellas. Inés miró el faro desde el muelle.".encode()
    return service.load(project["id"], "El eco", "es", "eco.md", body, True)
