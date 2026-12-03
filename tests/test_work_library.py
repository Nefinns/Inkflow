from backend.schemas import AnalysisIn
from backend.service import Service
from conftest import TestIndex


def test_projects_keep_their_manuscripts_and_review_history_after_restart(service, settings, source, provider):
    second = service.repo.create_project({"title": "El eco", "author": "Otro autor",
                                          "description": "", "genre": "realista"})
    other = service.load(second["id"], "Otra versión", "es", "otro.txt", b"Otra obra.", False)
    run = service.start(AnalysisIn(source_version_id=source["id"], mode="controlada"))
    reopened = Service(settings, provider, TestIndex())
    try:
        assert {project["id"] for project in reopened.repo.projects()} == {source["project_id"], second["id"]}
        assert [item["id"] for item in reopened.repo.manuscripts(second["id"])] == [other["manuscript_id"]]
        assert [item["id"] for item in reopened.repo.manuscripts(source["project_id"])] == [source["manuscript_id"]]
        assert reopened.repo.analyses(other["id"]) == []
        assert reopened.analysis(run["analysis_id"])["source"]["id"] == source["id"]
    finally:
        reopened.close()


def test_library_switches_and_can_restore_selected_project(service, source, monkeypatch):
    import sys
    from pathlib import Path
    from types import SimpleNamespace

    from fastapi.testclient import TestClient
    from streamlit.testing.v1 import AppTest

    from backend.main import create_app

    second = service.repo.create_project({"title": "Segunda obra", "author": "Otro autor",
                                          "description": "", "genre": "realista"})
    with TestClient(create_app(service)) as api:
        def request(method, path, **kwargs):
            response = api.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()

        monkeypatch.setitem(sys.modules, "api_client", SimpleNamespace(request=request, APIError=RuntimeError))
        path = Path(__file__).resolve().parents[1] / "frontend/app.py"
        app = AppTest.from_file(str(path))
        app.query_params["obra"] = source["project_id"]
        app.run()
        assert not app.exception
        assert app.selectbox(key="project").value == source["project_id"]
        app.button(key=f"open-project-{second['id']}").click().run()
        assert not app.exception
        assert app.selectbox(key="project").value == second["id"]
        assert app.query_params["obra"] == second["id"]
