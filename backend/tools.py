import re
from collections import Counter
from typing import Annotated, Any

from pydantic import Field

from .documents import CHAPTER

WORD = re.compile(r"[^\W\d_]+(?:[-’'][^\W\d_]+)*", re.UNICODE)
ToolText = Annotated[str, Field(max_length=70000)]

STOP = {"que","los","las","del","una","unos","unas","para","con","por","como","este","esta","sus","más","pero","sin","son"}


def split_at_words(rows: list[dict], limit: int) -> tuple[list[dict], list[dict], bool]:
    """Divide el manuscrito sin perder caracteres ni cambiar las referencias del prefijo."""
    for index, row in enumerate(rows):
        words = list(WORD.finditer(row["text"]))
        if len(words) <= limit:
            limit -= len(words)
            continue
        if limit == 0:
            return rows[:index], rows[index:], False
        # Incluye la puntuación de la última palabra y conserva el espacio de unión.
        boundary = words[limit].start()
        prefix = row["text"][:boundary].rstrip()
        return (rows[:index] + [{**row, "text": prefix}],
                [{**row, "text": row["text"][len(prefix):]}] + rows[index + 1:], True)
    return rows, [], False


def calcular_estadisticas(texto: ToolText) -> dict[str, Any]:
    paragraphs = [s for s in texto.split("\n\n") if s.strip()]
    return {"palabras": len(WORD.findall(texto)), "parrafos": len(paragraphs),
            "oraciones_estimadas": len([s for s in re.split(r"[.!?…]+", texto) if s.strip()]),
            "longitudes_parrafos": [len(WORD.findall(p)) for p in paragraphs]}


def detectar_repeticiones(texto: ToolText, minimo: int = 3) -> list[dict[str, Any]]:
    if not 2 <= minimo <= 15:
        raise ValueError("minimo debe estar entre 2 y 15")
    words = [(m.group().casefold(), m.start()) for m in WORD.finditer(texto)]
    counts = Counter(word for word, _ in words if len(word) >= 3 and word not in STOP)
    locations = {word: [] for word, n in counts.most_common(20) if n >= minimo}
    for word, position in words:
        if word in locations and len(locations[word]) < 20:
            locations[word].append(position)
    return [{"palabra": w, "frecuencia": counts[w], "posiciones": p} for w, p in locations.items()]


def buscar_menciones(parrafos: dict[str, str], entidades: list[str], *,
                     max_por_entidad: int = 100) -> list[dict[str, Any]]:
    if len(entidades) > 20 or any(not 1 <= len(entity) <= 100 for entity in entidades):
        raise ValueError("Usa hasta 20 entidades de 1 a 100 caracteres.")
    output = []
    for entity in entidades:
        pattern = re.compile(rf"(?<!\w){re.escape(entity)}(?!\w)", re.I)
        count = 0
        for paragraph_id, text in parrafos.items():
            for match in pattern.finditer(text):
                output.append({"entidad": entity, "parrafo": paragraph_id, "inicio": match.start(), "fin": match.end()})
                count += 1
                if len(output) == 100:
                    return output
                if count == max_por_entidad:
                    break
            if count == max_por_entidad:
                break
    return output


def comparar_atributos(primero: dict[str, str], segundo: dict[str, str]) -> dict[str, Any]:
    return {"diferencias": [{"atributo": key, "primero": primero.get(key), "segundo": segundo.get(key)}
                          for key in sorted(primero.keys() | segundo.keys()) if primero.get(key) != segundo.get(key)],
            "nota": "Una diferencia requiere comprobar cronología y contexto antes de llamarse contradicción."}


def validar_estructura(texto: ToolText) -> dict[str, Any]:
    headings = [line for line in texto.splitlines() if line.startswith("# ") or CHAPTER.match(line)]
    repeated = [heading for heading, count in Counter(headings).items() if count > 1]
    return {"capitulos_detectados": headings[:50], "titulos_repetidos": repeated[:20],
            "sin_encabezados": not headings, "parrafos": calcular_estadisticas(texto)["parrafos"]}


def validar_metadatos(titulo: str, autor: str, idioma: str, genero: str, descripcion: str) -> dict[str, Any]:
    fields = {"titulo": titulo, "autor": autor, "idioma": idioma, "genero": genero, "descripcion": descripcion}
    return {"faltantes": [key for key, value in fields.items() if not value.strip()],
            "idioma_valido": bool(re.fullmatch(r"[a-z]{2,3}(-[A-Za-z]{2,8})?", idioma)),
            "longitud_descripcion": len(descripcion)}
