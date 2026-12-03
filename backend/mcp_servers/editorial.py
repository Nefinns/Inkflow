import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from backend import tools


@lru_cache(maxsize=1)
def source_paragraphs(path: str) -> list[dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def source_text(texto: str | None, *, markdown: bool = False) -> tuple[str, bool]:
    if path := os.environ.get("INKFLOW_EDITORIAL_SOURCE"):
        return "\n\n".join(f"# {row['text']}" if markdown and row.get("heading") else row["text"]
                           for row in source_paragraphs(path)), True
    if texto is None:
        raise ValueError("Indica el texto que quieres revisar.")
    return texto, False


def calcular_estadisticas(texto: tools.ToolText | None = None) -> dict[str, Any]:
    """Calcula las estadísticas del manuscrito asociado al análisis."""
    text, scoped = source_text(texto)
    stats = tools.calcular_estadisticas(text)
    if scoped:
        del stats["longitudes_parrafos"]
    return stats


def detectar_repeticiones(texto: tools.ToolText | None = None, minimo: int = 3) -> list[dict[str, Any]]:
    """Detecta palabras repetidas en el manuscrito asociado al análisis."""
    text, scoped = source_text(texto)
    repetitions = tools.detectar_repeticiones(text, minimo)
    if scoped:
        return [{"palabra": row["palabra"], "frecuencia": row["frecuencia"]} for row in repetitions[:10]]
    return repetitions


def buscar_menciones(entidades: list[str], parrafos: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Busca entidades en los párrafos del manuscrito asociado al análisis."""
    if path := os.environ.get("INKFLOW_EDITORIAL_SOURCE"):
        rows = {row["id"]: row["text"] for row in source_paragraphs(path)}
        return tools.buscar_menciones(rows, entidades, max_por_entidad=5)
    if parrafos is None:
        raise ValueError("Indica los párrafos donde quieres buscar.")
    return tools.buscar_menciones(parrafos, entidades)


def validar_estructura(texto: tools.ToolText | None = None) -> dict[str, Any]:
    """Revisa la estructura del manuscrito asociado al análisis."""
    text, _ = source_text(texto, markdown=True)
    return tools.validar_estructura(text)


server = FastMCP("inkflow_editorial")
for tool in (calcular_estadisticas, detectar_repeticiones, buscar_menciones,
             tools.comparar_atributos, validar_estructura, tools.validar_metadatos):
    server.add_tool(tool)

if __name__ == "__main__":
    server.run(transport="stdio")
