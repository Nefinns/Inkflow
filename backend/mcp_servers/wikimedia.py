from datetime import datetime, timezone
from typing import Annotated, Any, Literal

import httpx
from mcp.server.fastmcp import FastMCP
from pydantic import Field

from backend.config import Settings

server = FastMCP("inkflow_wikimedia")
Term = Annotated[str, Field(min_length=1, max_length=100)]
Language = Literal["es", "en"]


def _request(language: Language, params: dict) -> tuple[dict, str]:
    if language not in {"es", "en"}:
        raise ValueError("Usa el idioma es o en.")
    base = f"https://{language}.wikipedia.org"
    response = httpx.get(f"{base}/w/api.php", params={"action": "query", "format": "json", "formatversion": 2, **params},
                         headers={"User-Agent": Settings().wiki_agent}, timeout=12, follow_redirects=False)
    response.raise_for_status()
    body = response.json()
    if "error" in body:
        raise ValueError("Wikimedia devolvió un error de consulta.")
    return body["query"], base


@server.tool()
def buscar_referencias(consulta: Term, idioma: Language = "es", limite: Annotated[int, Field(ge=1, le=5)] = 3) -> dict[str, Any]:
    """Busca términos públicos breves en Wikipedia. Envía solo palabras clave del mundo real."""
    try:
        data, base = _request(idioma, {"list": "search", "srsearch": consulta, "srlimit": limite})
        return {"status": "ok", "results": [{"title": row["title"], "page_id": row["pageid"],
                 "url": f"{base}/?curid={row['pageid']}"} for row in data["search"]]}
    except (httpx.HTTPError, ValueError, KeyError):
        return {"status": "no_verificado", "results": [], "note": "Consulta Wikipedia no disponible."}


@server.tool()
def consultar_referencia(titulo: Term, idioma: Language = "es") -> dict[str, Any]:
    """Recupera el extracto y la revisión de un título encontrado en Wikipedia."""
    try:
        data, base = _request(idioma, {"titles": titulo, "redirects": 1, "prop": "extracts|revisions",
                                      "exintro": 1, "explaintext": 1, "exchars": 800, "rvprop": "ids"})
        page = data["pages"][0]
        if page.get("missing") or not page.get("extract"):
            return {"status": "no_verificado", "note": "Sin extracto disponible."}
        revision = (page.get("revisions") or [{}])[0].get("revid")
        return {"status": "ok", "title": page["title"], "page_id": page["pageid"], "revision": revision,
                "url": f"{base}/?oldid={revision}" if revision else f"{base}/?curid={page['pageid']}",
                "extract": page["extract"], "retrieved_at": datetime.now(timezone.utc).isoformat()}
    except (httpx.HTTPError, ValueError, KeyError, IndexError):
        return {"status": "no_verificado", "note": "No se pudo verificar la referencia."}


if __name__ == "__main__":
    server.run(transport="stdio")
