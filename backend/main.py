import json
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, File, Form, Request, Response, UploadFile
from fastapi.responses import JSONResponse

from .config import Settings
from .exporters import export
from .corrections import OverlapError
from .schemas import AnalysisIn, ApprovalIn, CanonApprovalIn, ManualProposalIn, ProjectIn, ProjectMetadataIn, RewriteIn
from .usage import usage_summary
from .service import Conflict, Service, Unavailable
from .tools import calcular_estadisticas
from .documents import text_of


def create_app(service: Service | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.inkflow = service or Service(Settings())
        try:
            yield
        finally:
            if service is None:
                app.state.inkflow.close()

    api = FastAPI(title="InkFlow Studio", version="0.1.0", lifespan=lifespan)

    def svc(request: Request) -> Service:
        return request.app.state.inkflow

    async def handle_error(_request, exc):
        codes = {KeyError: 404, Conflict: 409, Unavailable: 503, PermissionError: 409, ValueError: 422, OverlapError: 422}
        return JSONResponse(status_code=codes[type(exc)], content={"detail": str(exc).strip("'")})

    for error in (KeyError, Conflict, Unavailable, PermissionError, ValueError, OverlapError):
        api.add_exception_handler(error, handle_error)

    @api.get("/health")
    def health(request: Request, diagnose: bool = False):
        return svc(request).status(diagnose)

    @api.get("/codex/quota")
    def quota(request: Request):
        return svc(request).provider.quota()

    @api.get("/projects")
    def projects(request: Request):
        return svc(request).repo.projects()

    @api.post("/projects", status_code=201)
    def create_project(request: Request, project: ProjectIn):
        return svc(request).repo.create_project(project.model_dump())

    @api.patch("/projects/{project_id}/metadata")
    def project_metadata(request: Request, project_id: str, metadata: ProjectMetadataIn):
        return svc(request).repo.update_project_metadata(project_id, metadata.model_dump())

    @api.get("/projects/{project_id}/manuscripts")
    def manuscripts(request: Request, project_id: str):
        return svc(request).repo.manuscripts(project_id)

    @api.post("/manuscripts", status_code=201)
    def upload(request: Request, file: Annotated[UploadFile, File()],
               project_id: Annotated[str, Form()], title: Annotated[str, Form(min_length=1, max_length=200)],
               language: Annotated[str, Form(pattern=r"^[a-z]{2,3}(-[A-Za-z]{2,8})?$")] = "es",
               keep_original: Annotated[bool, Form()] = False):
        s = svc(request)
        try:
            data = file.file.read(s.settings.upload_bytes + 1)
            return s.load(project_id, title, language, file.filename or "", data, keep_original)
        finally:
            file.file.close()

    @api.get("/manuscripts/{manuscript_id}/versions")
    def versions(request: Request, manuscript_id: str):
        return svc(request).repo.versions(manuscript_id)

    @api.get("/versions/{version_id}")
    def version(request: Request, version_id: str):
        version = svc(request).repo.version(version_id)
        return {**version, "word_count": calcular_estadisticas(text_of(version["paragraphs"]))["palabras"]}

    @api.get("/versions/{version_id}/analyses")
    def analyses(request: Request, version_id: str):
        return svc(request).repo.analyses(version_id)

    @api.post("/analyses", status_code=201)
    def start(request: Request, response: Response, analysis: AnalysisIn, background: bool = False):
        if background:
            response.status_code = 202
        result = svc(request).start(analysis, background=background)
        if background:
            response.headers["Location"] = f"/analyses/{result['analysis_id']}"
        return result

    @api.get("/analyses/active")
    def active(request: Request):
        return svc(request).active()

    @api.get("/analyses/{analysis_id}")
    def state(request: Request, analysis_id: str):
        return svc(request).analysis(analysis_id)

    @api.post("/analyses/{analysis_id}/approval")
    def approve(request: Request, response: Response, analysis_id: str, decision: ApprovalIn, background: bool = False):
        if background:
            response.status_code = 202
        return svc(request).resume(analysis_id, decision, background=background)

    @api.post("/analyses/{analysis_id}/rewrite")
    def rewrite(request: Request, response: Response, analysis_id: str, decision: RewriteIn, background: bool = False):
        if background:
            response.status_code = 202
        return svc(request).resume(analysis_id, decision, background=background)

    @api.post("/analyses/{analysis_id}/validate-corrections")
    def validate_corrections(request: Request, analysis_id: str, selection: ApprovalIn, bulk: bool = False):
        return svc(request).validate_control(analysis_id, selection, bulk=bulk)

    @api.post("/analyses/{analysis_id}/manual-proposals")
    def manual_proposal(request: Request, analysis_id: str, proposal: ManualProposalIn):
        return svc(request).add_manual_proposal(analysis_id, proposal)

    @api.post("/analyses/{analysis_id}/manual")
    def open_manual(request: Request, analysis_id: str):
        return svc(request).open_manual_review(analysis_id)

    @api.post("/analyses/{analysis_id}/recover")
    def recover(request: Request, response: Response, analysis_id: str, background: bool = False):
        if background:
            response.status_code = 202
        return svc(request).recover(analysis_id, background=background)

    @api.get("/analyses/{analysis_id}/metrics")
    def metrics(request: Request, analysis_id: str, summary: bool = False):
        svc(request).analysis(analysis_id)
        runs = svc(request).repo.metrics(analysis_id)
        return {"usage": usage_summary(runs), "runs": runs} if summary else runs

    @api.get("/analyses/{analysis_id}/export")
    def download(request: Request, analysis_id: str, type: str, format: str):
        s = svc(request)
        state = s.analysis(analysis_id)
        runs = s.repo.metrics(analysis_id) if type == "evidencia" else []
        content, filename, mimetype = export(state, type, format, runs)
        return Response(content, media_type=mimetype, headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @api.post("/analyses/{analysis_id}/continue")
    def continue_review(request: Request, analysis_id: str):
        return svc(request).continue_review(analysis_id)

    @api.post("/analyses/{analysis_id}/canon")
    def approve_canon(request: Request, analysis_id: str, approval: CanonApprovalIn):
        return svc(request).approve_canon(analysis_id, approval)

    @api.post("/analyses/{analysis_id}/draft")
    def download_draft(request: Request, analysis_id: str, selection: ApprovalIn, format: str = "docx"):
        state = svc(request).draft_control(analysis_id, selection)
        content, filename, mimetype = export(state, "borrador-controlado", format, [])
        headers = {"Content-Disposition": f'attachment; filename="{filename}"',
                   "X-InkFlow-Skipped-Overlaps": json.dumps(state["skipped_overlaps"], ensure_ascii=True)}
        return Response(content, media_type=mimetype, headers=headers)

    @api.post("/analyses/{analysis_id}/creative-draft")
    def download_creative_draft(request: Request, analysis_id: str, selection: ApprovalIn):
        state = svc(request).draft_creative(analysis_id, selection)
        content, filename, mimetype = export(state, "borrador-creativo", "docx", [])
        return Response(content, media_type=mimetype, headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @api.get("/projects/{project_id}/canon")
    def canon(request: Request, project_id: str, search: str = "", kind: str | None = None):
        return svc(request).repo.canon(project_id, search=search, kind=kind)

    return api


app = create_app()
