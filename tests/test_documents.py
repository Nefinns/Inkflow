from io import BytesIO

import pytest
from docx import Document
from pypdf import PdfReader, PdfWriter

from backend.corrections import differences, locate, prepare_patches
from backend.documents import read_document
from backend.exporters import pdf, word
from backend.tools import (buscar_menciones, calcular_estadisticas, comparar_atributos,
                           detectar_repeticiones, validar_estructura, validar_metadatos)


def test_markdown_nfc_preserves_text_and_heading():
    body = "\ufeff# Un capítulo\r\n\r\nInés escuchó.\r\nSu lámpara cayó.\r\n".encode()
    rows, warnings = read_document("obra.md", body, 1000)
    assert rows[0] == {"id": "P-0001", "text": "Un capítulo", "heading": 1, "page": None}
    assert rows[1]["text"].startswith("Inés escuchó.\nSu lámpara")
    assert not warnings


@pytest.mark.parametrize("filename,data,limit", [
    ("../archivo.md", b"a", 100), ("C:/archivo.md", b"a", 100), ("archivo.exe", b"a", 100),
    ("archivo.txt", b"", 100), ("archivo.txt", b"abc", 2), ("archivo.txt", b"\xff", 20),
])
def test_invalid_import(filename, data, limit):
    with pytest.raises(ValueError):
        read_document(filename, data, limit)


def test_pdf_import_and_generation():
    content = pdf("# Informe\n\nORIGINAL — Inés\nPROPUESTA — Lucía")
    assert "Lucía" in PdfReader(BytesIO(content)).pages[0].extract_text()
    rows, warnings = read_document("obra.pdf", content, 100000)
    assert rows[0]["page"] == 1 and warnings


def test_pdf_import_reflows_word_fragments_within_a_page(monkeypatch):
    from types import SimpleNamespace
    from backend import documents

    fragments = "Vio un faro al otro lado del muelle.".split()
    pages = [SimpleNamespace(extract_text=lambda: "Capítulo uno\n\n" + "\n\n".join(fragments)),
             SimpleNamespace(extract_text=lambda: "Inés llegó con una linterna.")]
    monkeypatch.setattr(documents, "PdfReader", lambda _: SimpleNamespace(pages=pages))
    rows, _ = read_document("obra.pdf", b"PDF", 100000)
    assert [(row["heading"], row["page"], row["text"]) for row in rows] == [
        (1, 1, "Capítulo uno"),
        (0, 1, " ".join(fragments)),
        (0, 2, "Inés llegó con una linterna."),
    ]


def test_blank_pdf_requires_ocr():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    output = BytesIO()
    writer.write(output)
    with pytest.raises(ValueError, match="OCR"):
        read_document("scan.pdf", output.getvalue(), 10000)


def test_docx_roundtrip():
    rows = [{"id": "P-0001", "heading": 1, "text": "Señal", "page": None},
            {"id": "P-0002", "heading": 0, "text": "Inés miró la lámpara.", "page": None}]
    body = word(rows)
    assert Document(BytesIO(body)).paragraphs[0].style.name == "Heading 1"
    loaded, _ = read_document("obra.docx", body, 100000)
    assert loaded == rows


def proposal(identifier, original, replacement, start=None):
    return {"id": identifier, "paragraph_id": "p", "original": original, "replacement": replacement, "start": start}


def test_patches_only_apply_approved_unicode_edits():
    rows = [{"id": "p", "text": "Inés miro y sonrio.", "heading": 0, "page": None}]
    proposals = [proposal("a", "miro", "miró"), proposal("b", "sonrio", "sonrió")]
    result = prepare_patches(rows, proposals, [
        {"proposal_id": "a", "action": "aprobar", "replacement": None},
        {"proposal_id": "b", "action": "rechazar", "replacement": None},
    ])
    assert result[0]["text"] == "Inés miró y sonrio."
    assert rows[0]["text"] == "Inés miro y sonrio."
    assert differences(rows, result)[0]["id"] == "D-001"


def test_ambiguous_and_overlap_are_rejected():
    rows = [{"id": "p", "text": "luz luz", "heading": 0, "page": None}]
    assert locate(proposal("a", "luz", "sol"), {"p": "luz luz"}) is None
    assert locate(proposal("a", "luz", "sol", 4), {"p": "luz luz"}) == (4, 7)
    with pytest.raises(ValueError, match="solapadas"):
        prepare_patches(rows, [proposal("a", "luz", "sol", 0), proposal("b", "uz", "", 1)],
                        [{"proposal_id": x, "action": "aprobar", "replacement": None} for x in ("a", "b")])


def test_insert_delete_and_custom_replacement():
    rows = [{"id": "p", "text": "La luz roja", "heading": 0, "page": None}]
    result = prepare_patches(rows, [proposal("a", "", "mala ", 3), proposal("b", " roja", "", 6)],
                             [{"proposal_id": "a", "action": "editar", "replacement": "tenue "},
                              {"proposal_id": "b", "action": "aprobar", "replacement": None}])
    assert result[0]["text"] == "La tenue luz"


def test_six_editorial_tools():
    assert calcular_estadisticas("El ángel llegó.")["palabras"] == 3
    assert detectar_repeticiones("Luz luz luz")[0]["posiciones"] == [0, 4, 8]
    assert buscar_menciones({"p": "Inés e Inés II"}, ["Inés"])[-1]["inicio"] == 7
    assert comparar_atributos({"color": "azul"}, {"color": "rojo"})["diferencias"][0]["segundo"] == "rojo"
    assert validar_estructura("# Capítulo\n\nAlgo")["capitulos_detectados"]
    assert validar_metadatos("Luz", "Alba", "es-MX", "Narrativa", "")["faltantes"] == ["descripcion"]


def test_author_selects_occurrence_when_model_offset_is_missing():
    rows = [{"id": "p", "text": "luz luz", "heading": 0, "page": None}]
    proposals = [proposal("a", "luz", "llama")]
    edited = prepare_patches(rows, proposals, [
        {"proposal_id": "a", "action": "aprobar", "replacement": None, "position": 4}
    ])
    assert edited[0]["text"] == "luz llama"


def test_controlled_anchor_handles_typographic_and_manual_matches():
    rows = [{"id": "p", "text": "Dijo «hola» y   adiós. Dijo «hola».", "heading": 0, "page": None}]
    first = {"id": "a", "paragraph_id": "p", "original": '"hola" y adiós',
             "replacement": "buenas tardes", "start": None}
    second = {"id": "b", "paragraph_id": "p", "original": "expresión citada incorrectamente",
              "replacement": "saludó.", "start": None}
    assert locate(first, {"p": rows[0]["text"]}) == (5, 21)
    chosen = [
        {"proposal_id": "a", "action": "aprobar", "position": 5},
        {"proposal_id": "b", "action": "editar", "anchor": 'Dijo «hola».', "replacement": "Saludó."},
    ]
    result = prepare_patches(rows, [first, second], chosen)
    assert result[0]["text"] == "Dijo buenas tardes. Saludó."
    assert rows[0]["text"] == "Dijo «hola» y   adiós. Dijo «hola»."


def test_docx_reflows_vertical_fragments_and_preserves_heading():
    from backend.documents import number_rows

    words = "Vio un faro al otro lado del muelle."
    rows = number_rows([{"text": "Título", "heading": 1},
                        {"text": "\n".join(words.split())},
                        *[{"text": token} for token in "Otra noche el faro ya no encendió.".split()]])
    exported = Document(BytesIO(word(rows)))
    assert [paragraph.text for paragraph in exported.paragraphs] == [
        "Título", words, "Otra noche el faro ya no encendió.",
    ]
    assert exported.paragraphs[0].style.name == "Heading 1"
    assert "\n" in rows[1]["text"]
