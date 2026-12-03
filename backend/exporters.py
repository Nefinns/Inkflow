import json
from html import escape
from io import BytesIO
from pathlib import Path

from docx import Document
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from .usage import usage_summary
from .documents import reflow_pdf_rows, text_of

FORMATS = {"reporte": {"pdf", "md", "txt"}, "manuscrito": {"docx", "md", "txt"},
           "borrador-creativo": {"docx", "md", "txt"},
           "borrador-controlado": {"docx", "md", "txt"},
           "informe": {"pdf", "md", "txt"}, "evidencia": {"json", "md"}}
CONTENT_TYPES = {"pdf": "application/pdf", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                 "md": "text/markdown; charset=utf-8", "txt": "text/plain; charset=utf-8", "json": "application/json"}


def _record(name: str, value) -> str:
    return f"{name} — {value}"


def editorial(state: dict) -> str:
    source = state["source"]
    lines = ["# Reporte editorial", source["title"], _record("Autor", source["author"]),
             _record("Análisis", state["analysis_id"]), _record("Estado", state["status"])]
    if state.get("status_message"):
        lines.append(state["status_message"])
    if state.get("review_notice"):
        lines.extend(["", "## Aviso de supervisión", state["review_notice"]])
    lines.extend(["", "## Estadísticas"])
    lines.extend(_record(key.replace("_", " ").capitalize(), value)
                 for key, value in state.get("statistics", {}).items() if key != "longitudes_parrafos")
    lines.extend(["", "## Diagnóstico por agente"])
    for role, result in state.get("results", {}).items():
        lines.append(_record(role.capitalize(), result["summary"]))
    decisions = {d["proposal_id"]: d["action"] for d in state.get("decisions", [])}
    lines.extend(["", "## Hallazgos"])
    for row in state.get("observations", []):
        lines.extend([f"### {row['id']} · {row['category']} · {row['paragraph_id'] or 'general'}",
                      row["description"], _record("Severidad", row["severity"]), _record("Agente", row["agent"]),
                      _record("JUSTIFICACIÓN", row["explanation"])])
        if row["original"] is not None and row["replacement"] is not None:
            lines.extend([_record("ORIGINAL", row["original"] or "(inserción)"),
                          _record("PROPUESTA", row["replacement"] or "(eliminación)")])
        if row["evidence_ids"]:
            lines.append(_record("Fuentes", ", ".join(row["evidence_ids"])))
        if row["id"] in decisions:
            lines.append(_record("Decisión", decisions[row["id"]]))
        lines.append("")
    lines.extend(["## Canon propuesto"])
    for item in state.get("bible_candidates", state.get("canon_candidates", [])):
        fact = item["fact"]
        lines.append(f"{item['id']} · {fact['name']} · {fact['attribute']} = {fact['value']} ({fact['paragraph_id']})")
    lines.extend(["", "## Fuentes y evidencia"])
    lines.extend(f"{x['id']} · {x['document']} · {x['score']:.3f}\n{x['excerpt']}" for x in state.get("rag", []))
    lines.extend(f"{x['id']} · {x['title']} · {x['url']}\n{x.get('extract', '')}" for x in state.get("references", []))
    if state["request"]["verify_real_world"] and not state.get("references"):
        lines.append("No se recuperaron referencias externas verificables.")
    lines.extend(source.get("warnings", []))
    return "\n".join(lines)


def creative_report(state: dict) -> str:
    report = state["report"]
    justification = {x["diff_id"]: x for x in report["justifications"]}
    lines = ["# Informe de edición creativa", state["source"]["title"], report["summary"],
             _record("Intensidad", state["request"]["creative_level"]),
             _record("Categorías autorizadas", ", ".join(state["request"]["allowed_changes"])),
             _record("Instrucciones del autor", state["request"]["author_instructions"] or "Sin instrucciones adicionales."),
             "", "## Anexo de diferencias textuales"]
    if limit := state.get("creative_prefix"):
        lines.insert(3, _record("Alcance", f"Primeras {limit:,} palabras del original"))
    refs = {ref["id"]: ref for ref in state.get("references", [])}
    linked = state.get("creative_sources", {})
    for item in state["diff"]:
        answer = justification.get(item["id"])
        lines.extend([f"### {item['id']} · {item['type']}",
                      _record("Líneas en original", item["source_lines"]),
                      _record("Líneas en candidata", item["candidate_lines"]),
                      _record("ORIGINAL", item["original"] or "(inserción)"),
                      _record("PROPUESTA", item["replacement"] or "(eliminación)"),
                      _record("JUSTIFICACIÓN", answer["reason"] if answer else "Sin justificación"),
                      _record("Categoría", answer["category"] if answer else "N/D"),
                      _record("Impacto", answer["impact"] if answer else "N/D"), ""])
        for identifier in linked.get(item["id"], []):
            ref = refs[identifier]
            lines.append(f"{identifier} · {ref['title']} · {ref['url']}")
    if refs:
        lines.extend(["", "## Fuentes consultadas durante el análisis"])
        lines.extend(f"{ref['id']} · {ref['title']} · {ref['url']}" for ref in refs.values())
    return "\n".join(lines)


def evidence(state: dict, runs: list[dict]) -> dict:
    return {"analysis_id": state["analysis_id"], "mode": state["request"]["mode"], "status": state["status"],
            "cycles": state["cycle"], "role_runs": runs,
            "selected_model": state["request"].get("model"), "resolved_model": state.get("resolved_model"),
            "tokens": usage_summary(runs),
            "rag": [{k: v for k, v in item.items() if k != "excerpt"} for item in state.get("rag", [])],
            "wikimedia": [{k: v for k, v in item.items() if k != "extract"} for item in state.get("references", [])],
            "final_version_id": state.get("final_version_id"),
            "decisions": [{"proposal_id": d["proposal_id"], "action": d["action"]} for d in state.get("decisions", [])],
            "cost": None}


def pdf(markdown: str) -> bytes:
    output = BytesIO()
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle("Original", parent=styles["BodyText"], textColor=colors.HexColor("#7D1A36")))
    styles.add(ParagraphStyle("Propuesta", parent=styles["BodyText"], textColor=colors.HexColor("#215A38")))
    parts = []
    for line in markdown.splitlines():
        if not line.strip():
            parts.append(Spacer(1, 8))
            continue
        if line.startswith(("# ", "## ", "### ")):
            marker, _, line = line.partition(" ")
            style = styles[f"Heading{len(marker)}"]
        elif line.startswith("ORIGINAL"):
            style = styles["Original"]
        elif line.startswith("PROPUESTA"):
            style = styles["Propuesta"]
        else:
            style = styles["BodyText"]
        parts.append(Paragraph(escape(line), style))
    SimpleDocTemplate(output, title="InkFlow Studio", leftMargin=50, rightMargin=50,
                      topMargin=52, bottomMargin=52).build(parts)
    return output.getvalue()


def word(rows: list[dict]) -> bytes:
    document = Document()
    normalized = []
    for row in rows:
        lines = row["text"].splitlines()
        if not row["heading"] and len(lines) >= 6 and all(len(line.split()) == 1 for line in lines):
            row = {**row, "text": " ".join(line.strip() for line in lines)}
        normalized.append(row)
    for item in reflow_pdf_rows(normalized):
        if item.get("heading"):
            document.add_heading(item["text"], level=item["heading"])
        else:
            document.add_paragraph(item["text"])
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def export(state: dict, kind: str, fmt: str, runs: list[dict]) -> tuple[bytes, str, str]:
    if fmt not in FORMATS.get(kind, set()):
        raise ValueError("Ese formato no está disponible para este entregable.")
    if kind in {"manuscrito", "informe"} and (state["status"] != "completed" or not state.get("final_version_id")):
        raise PermissionError("Primero aprueba una versión que contenga cambios.")
    if kind == "informe" and state["request"]["mode"] != "creativa":
        raise ValueError("El informe creativo solo existe para una reescritura.")
    if kind == "borrador-creativo" and not (
        state["request"]["mode"] == "creativa" and state["status"] == "awaiting_final" and
        state.get("phase") == "final" and state.get("candidate") and state.get("supervisor", {}).get("approved")
    ):
        raise PermissionError("El borrador estará disponible cuando termine la supervisión creativa.")
    if kind == "borrador-controlado" and not (
        state["request"]["mode"] == "controlada" and state.get("candidate")
        and state.get("phase") in {"decisiones", "final"}
    ):
        raise PermissionError("Prepara una selección de correcciones para descargar el borrador.")
    if kind in {"manuscrito", "borrador-creativo", "borrador-controlado"}:
        content = word(state["candidate"]) if fmt == "docx" else text_of(state["candidate"], markdown=fmt == "md").encode()
    elif kind == "evidencia":
        technical = json.dumps(evidence(state, runs), ensure_ascii=False, indent=2)
        content = (technical if fmt == "json" else f"# Evidencia de ejecución\n\n```json\n{technical}\n```\n").encode()
    else:
        report = editorial(state) if kind == "reporte" else creative_report(state)
        if fmt == "pdf":
            content = pdf(report)
        else:
            if fmt == "txt":
                report = "\n".join(line.lstrip("#").lstrip() if line.startswith("#") else line for line in report.splitlines())
            content = report.encode()
    base = Path(state["source"]["filename"]).stem
    safe = "".join(char if char.isalnum() and char.isascii() else "-" for char in base).strip("-") or "inkflow"
    return content, f"{safe[:70]}-{kind}.{fmt}", CONTENT_TYPES[fmt]
