import os
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from backend.config import Settings
from backend.repository import Repository
from backend.schemas import CanonFact, Paragraph

server = FastMCP("inkflow_canon")
repo = Repository(Settings().database)


def _check_project(project_id: str) -> None:
    if not os.getenv("INKFLOW_PROJECT_SCOPE") or project_id != os.environ["INKFLOW_PROJECT_SCOPE"]:
        raise ValueError("El proyecto no corresponde a esta ejecución.")


@server.tool()
def consultar_canon(project_id: str, consulta: Annotated[str, Field(max_length=100)] = "",
                    limite: Annotated[int, Field(ge=1, le=150)] = 150) -> dict[str, Any]:
    """Lee hechos de canon previamente aprobados del proyecto de esta ejecución."""
    _check_project(project_id)
    result = repo.canon(project_id, consulta)
    return {key: rows[:limite] for key, rows in result.items()}


@server.tool()
def guardar_canon(project_id: str, cambios: Annotated[list[CanonFact], Field(max_length=100)], approval_id: str,
                  candidata: list[Paragraph] | None = None) -> dict[str, Any]:
    """Aplica exclusivamente los hechos ligados a una aprobación final real."""
    _check_project(project_id)
    rows = [row.model_dump() for row in candidata] if candidata else None
    return repo.save_canon(project_id, [x.model_dump() for x in cambios], approval_id, rows)


if __name__ == "__main__":
    server.run(transport="stdio")
