import json
import re
from unicodedata import normalize
from difflib import SequenceMatcher

from .documents import digest_bytes


def stable_hash(data) -> str:
    return digest_bytes(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


TYPOGRAPHIC_QUOTES = str.maketrans({"«": '"', "»": '"', "“": '"', "”": '"', "‘": "'", "’": "'"})


def matching_ranges(text: str, original: str) -> list[tuple[int, int]]:
    if not original or not original.strip():
        return []
    exact = [(match.start(), match.start() + len(original))
             for match in re.finditer(r"(?=" + re.escape(original) + ")", text)]
    if exact:
        return exact

    def units(value):
        for match in re.finditer(r"\s+|\S[\u0300-\u036f]*", value):
            token = match.group()
            yield (" " if token.isspace() else normalize("NFC", token).translate(TYPOGRAPHIC_QUOTES)), match.span()

    pieces, locations = [], []
    for token, location in units(text):
        pieces.append(token)
        locations.extend([location] * len(token))
    query = "".join(token for token, _ in units(original))
    return [(locations[match.start()][0], locations[match.start() + len(query) - 1][1])
            for match in re.finditer(r"(?=" + re.escape(query) + ")", "".join(pieces))]


def locate(proposal: dict, paragraphs: dict[str, str], *, position: int | None = None) -> tuple[int, int] | None:
    text = paragraphs.get(proposal["paragraph_id"])
    original, replacement = proposal["original"], proposal["replacement"]
    if text is None or original is None or replacement is None or original == replacement:
        return None
    start = proposal["start"] if position is None else position
    if start is not None and 0 <= start <= len(text) and text[start:start + len(original)] == original:
        return start, start + len(original)
    matches = matching_ranges(text, original)
    if start is not None:
        match = next((span for span in matches if span[0] == start), None)
        if match or position is not None:
            return match
    return matches[0] if len(matches) == 1 else None


def catalog_target(proposal: dict, source_title: str | None) -> str | None:
    title = proposal.get("replacement")
    if (source_title and proposal.get("category") == "publicacion" and proposal.get("original") == source_title
            and isinstance(title, str) and title.strip() and len(title) <= 200 and title != source_title):
        return title
    return None


def prepare_patches(rows: list[dict], proposals: list[dict], decisions: list[dict],
                    source_title: str | None = None) -> list[dict]:
    by_id = {proposal["id"]: proposal for proposal in proposals}
    paragraphs = {row["id"]: row["text"] for row in rows}
    selected: dict[str, list[tuple[int, int, str]]] = {}
    used = set()
    chosen_title = None
    for decision in decisions:
        proposal_id = decision["proposal_id"]
        if proposal_id not in by_id or proposal_id in used:
            raise ValueError("La selección contiene una propuesta desconocida o duplicada.")
        used.add(proposal_id)
        proposal = by_id[proposal_id]
        if decision["action"] == "catalogo":
            target = catalog_target(proposal, source_title)
            if not target or decision.get("anchor") != source_title or decision.get("replacement") != target:
                raise ValueError("La propuesta no corresponde al título de catálogo de este manuscrito.")
            if chosen_title is not None and chosen_title != target:
                raise ValueError("Elige un solo título para el catálogo.")
            chosen_title = target
            continue
        if decision["action"] in {"rechazar", "revisada"}:
            continue
        replacement = proposal["replacement"]
        if decision["action"] == "editar":
            replacement = decision["replacement"]
            if replacement is None:
                raise ValueError("Escribe el reemplazo manual.")
        patch = {**proposal, "replacement": replacement}
        position = decision.get("position")
        if (anchor := decision.get("anchor")) is not None:
            if decision["action"] != "editar":
                raise ValueError("La ubicación manual requiere editar una propuesta de texto.")
            text = paragraphs.get(proposal["paragraph_id"])
            matches = [span for span in matching_ranges(text or "", anchor)
                       if text[span[0]:span[1]] == anchor and (position is None or span[0] == position)]
            if anchor == replacement:
                raise ValueError("El fragmento ya contiene el reemplazo. Puedes marcar la observación como revisada.")
            location = matches[0] if len(matches) == 1 else None
        else:
            location = locate(patch, paragraphs, position=position)
        if location is None:
            raise ValueError(f"No hay una ubicación inequívoca para la propuesta {proposal_id}.")
        start, end = location
        selected.setdefault(proposal["paragraph_id"], []).append((start, end, replacement))
    result = []
    for row in rows:
        text = row["text"]
        edits = sorted(selected.get(row["id"], []))
        for (start, end, _), (next_start, _, _) in zip(edits, edits[1:]):
            if next_start < end or next_start == start:
                raise ValueError("Hay correcciones solapadas. Elige una de ellas antes de continuar.")
        for start, end, replacement in reversed(edits):
            text = text[:start] + replacement + text[end:]
        result.append({**row, "text": text})
    return result


def differences(before: list[dict], after: list[dict]) -> list[dict]:
    # Las líneas vacías son parte de la representación canónica del manuscrito.
    from .documents import text_of

    left = text_of(before, markdown=True).splitlines(keepends=True)
    right = text_of(after, markdown=True).splitlines(keepends=True)
    changes = []
    for kind, a, b, c, d in SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if kind != "equal":
            changes.append({"id": f"D-{len(changes) + 1:03d}", "type": kind,
                            "source_lines": [a + 1, b], "candidate_lines": [c + 1, d],
                            "original": "".join(left[a:b]), "replacement": "".join(right[c:d])})
    return changes


def creative_selection(state: dict, chosen: list[str] | None) -> tuple[list[dict], list[dict]]:
    from .documents import number_rows, text_of, text_rows
    from .tools import split_at_words

    changes = state["diff"]
    known = {item["id"] for item in changes}
    ids = known if chosen is None else set(chosen)
    if not ids <= known:
        raise ValueError("La selección incluye un grupo creativo desconocido.")
    if ids == known:
        return state["candidate"], changes
    original = state["source"]["paragraphs"]
    if not ids:
        return original, []
    prefix, remainder, joins = (split_at_words(original, state["creative_prefix"])
                                if state.get("creative_prefix") else (original, [], False))
    lines = text_of(prefix, markdown=True).splitlines(keepends=True)
    selected = [item for item in changes if item["id"] in ids]
    for item in reversed(selected):
        start, end = item["source_lines"]
        if "".join(lines[start - 1:end]) != item["original"]:
            raise ValueError("El fragmento original ya no coincide con el grupo creativo.")
        lines[start - 1:end] = item["replacement"].splitlines(keepends=True)
    candidate = text_rows("".join(lines), markdown=True)
    if joins:
        if not candidate:
            raise ValueError("Conserva texto antes del límite creativo para mantener unido el párrafo.")
        candidate[-1]["text"] += remainder[0]["text"]
        remainder = remainder[1:]
    if not candidate and not remainder:
        raise ValueError("La selección dejaría vacío el manuscrito.")
    return number_rows([{k: v for k, v in row.items() if k != "id"} for row in candidate + remainder]), selected


def creative_source_links(state: dict) -> dict[str, list[str]]:
    """Relaciona fuentes con cambios solo si coinciden los pasajes y el texto citado."""
    from .documents import text_of

    refs = {ref["id"] for ref in state.get("references", [])}
    by_paragraph = {}
    for item in state.get("observations", []):
        available = refs.intersection(item["evidence_ids"])
        if item["category"] == "factual" and available and item["original"] and item["replacement"]:
            by_paragraph.setdefault(item["paragraph_id"], []).append((item, available))
    if not by_paragraph:
        return {}
    ranges = []
    line = 1
    for row in state["source"]["paragraphs"]:
        text = text_of([row], markdown=True)
        count = len(text.splitlines()) or 1
        for item, available in by_paragraph.get(row["id"], []):
            ranges.append((line, line + count - 1, item, available))
        line += text.count("\n") + 2
    output = {}
    for change in state.get("diff", []):
        first, last = change["source_lines"]
        ids = {id_ for start, end, item, available in ranges
               if start <= last and end >= first and item["original"] in change["original"]
               and item["replacement"] in change["replacement"] for id_ in available}
        if ids:
            output[change["id"]] = sorted(ids)
    return output
