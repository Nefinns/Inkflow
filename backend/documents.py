import re
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath

from docx import Document
from pypdf import PdfReader

from .schemas import Paragraph

TYPES = {".pdf", ".docx", ".md", ".txt"}
HEADING = re.compile(r"^(#{1,6})[ \t]+(.+)$")
CHAPTER = re.compile(r"^(cap[ií]tulo|pr[oó]logo|ep[ií]logo)\b", re.I)
SENTENCE_END = re.compile(r"[.!?…][»”\"')\]]*$")


def safe_name(filename: str) -> str:
    if not filename or "/" in filename or "\\" in filename or ":" in filename or any(ord(c) < 32 for c in filename):
        raise ValueError("El nombre del archivo contiene caracteres no permitidos.")
    if len(filename) > 200:
        raise ValueError("El nombre del archivo excede 200 caracteres.")
    return filename


def text_rows(text: str, *, markdown: bool = False) -> list[dict]:
    rows = []
    for block in re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        if not block.strip():
            continue
        first, sep, rest = block.partition("\n")
        match = HEADING.match(first) if markdown else None
        if match or CHAPTER.match(first):
            heading, title = (len(match[1]), match[2]) if match else (1, first)
            rows.append({"text": title, "heading": heading})
            if sep and rest.strip():
                rows.append({"text": rest})
        else:
            rows.append({"text": block})
    return rows


def number_rows(rows: list[dict]) -> list[dict]:
    return [Paragraph(id=f"P-{i:04d}", **row).model_dump() for i, row in enumerate(rows, 1)]


def reflow_pdf_rows(rows: list[dict]) -> list[dict]:
    """Agrupa secuencias que el extractor PDF separó palabra por palabra."""
    output, fragments = [], []

    def flush():
        if len(fragments) < 6:
            output.extend(fragments)
        else:
            words = []
            for row in fragments:
                words.append(row["text"].strip())
                if len(words) >= 55 or (len(words) >= 8 and SENTENCE_END.search(words[-1])):
                    output.append({"text": " ".join(words)})
                    words.clear()
            if words:
                output.append({"text": " ".join(words)})
        fragments.clear()

    for row in rows:
        if fragments and row.get("page") != fragments[-1].get("page"):
            flush()
        if not row.get("heading") and len(row["text"].split()) == 1:
            fragments.append(row)
        else:
            flush()
            output.append(row)
    flush()
    return output


def read_document(filename: str, data: bytes, limit: int) -> tuple[list[dict], list[str]]:
    suffix = PurePosixPath(safe_name(filename)).suffix.lower()
    if suffix not in TYPES:
        raise ValueError("Elige un archivo PDF, DOCX, TXT o MD.")
    if not data or len(data) > limit:
        raise ValueError("El archivo está vacío o excede el tamaño permitido.")
    warnings = []
    if suffix in {".txt", ".md"}:
        try:
            rows = text_rows(data.decode("utf-8-sig"), markdown=suffix == ".md")
        except UnicodeDecodeError:
            raise ValueError("Guarda el archivo de texto como UTF-8.") from None
    elif suffix == ".docx":
        try:
            document = Document(BytesIO(data))
            rows = []
            for paragraph in document.paragraphs:
                if not paragraph.text.strip():
                    continue
                style = paragraph.style.name if paragraph.style else ""
                match = re.fullmatch(r"Heading ([1-6])", style)
                rows.append({"text": paragraph.text, "heading": int(match[1]) if match else int(style == "Title")})
            if document.tables:
                warnings.append("La extracción DOCX omite tablas.")
        except Exception:
            raise ValueError("No se pudo leer el archivo DOCX.") from None
    else:
        warnings.append("El orden y los saltos de la extracción PDF pueden variar.")
        try:
            pdf = PdfReader(BytesIO(data))
            rows = []
            for page_number, page in enumerate(pdf.pages, 1):
                page_rows = reflow_pdf_rows(text_rows(page.extract_text() or ""))
                if not page_rows:
                    warnings.append(f"Página {page_number} sin texto extraíble.")
                rows.extend({**row, "page": page_number} for row in page_rows)
        except Exception:
            raise ValueError("No se pudo leer el PDF. Comprueba que no esté protegido o dañado.") from None
    if not rows:
        raise ValueError("El documento no contiene texto extraíble. Los PDF escaneados requieren OCR previo.")
    return number_rows(rows), warnings


def text_of(rows: list[dict], *, markdown: bool = False) -> str:
    return "\n\n".join(
        f"{'#' * row['heading']} {row['text']}" if markdown and row["heading"] else row["text"] for row in rows
    )


def digest_bytes(data: bytes) -> str:
    return sha256(data).hexdigest()
