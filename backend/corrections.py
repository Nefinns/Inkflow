import json
from difflib import SequenceMatcher

from .documents import digest_bytes


def stable_hash(data) -> str:
    return digest_bytes(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def locate(proposal: dict, paragraphs: dict[str, str]) -> tuple[int, int] | None:
    text = paragraphs.get(proposal["paragraph_id"])
    original, start = proposal["original"], proposal["start"]
    replacement = proposal["replacement"]
    if text is None or original is None or replacement is None or original == replacement:
        return None
    if start is not None and 0 <= start <= len(text) and text[start:start + len(original)] == original:
        return start, start + len(original)
    if not original:
        return None
    first = text.find(original)
    if first < 0 or text.find(original, first + 1) >= 0:
        return None
    return first, first + len(original)


def prepare_patches(rows: list[dict], proposals: list[dict], decisions: list[dict]) -> list[dict]:
    by_id = {proposal["id"]: proposal for proposal in proposals}
    paragraphs = {row["id"]: row["text"] for row in rows}
    selected: dict[str, list[tuple[int, int, str]]] = {}
    used = set()
    for decision in decisions:
        proposal_id = decision["proposal_id"]
        if proposal_id not in by_id or proposal_id in used:
            raise ValueError("La selección contiene una propuesta desconocida o duplicada.")
        used.add(proposal_id)
        proposal = by_id[proposal_id]
        if decision["action"] == "rechazar":
            continue
        replacement = proposal["replacement"]
        if decision["action"] == "editar":
            replacement = decision["replacement"]
            if replacement is None:
                raise ValueError("Escribe el reemplazo manual.")
        patch = {**proposal, "replacement": replacement}
        position = decision.get("position")
        if position is None:
            location = locate(patch, paragraphs)
        else:
            original = patch["original"]
            text = paragraphs.get(patch["paragraph_id"])
            end = position + len(original or "")
            location = ((position, end) if text is not None and original is not None and
                        0 <= position <= len(text) and text[position:end] == original else None)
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
