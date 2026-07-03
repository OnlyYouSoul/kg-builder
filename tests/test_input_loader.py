from __future__ import annotations

from yuxi_kg.input_loader import extract_text, load_input_chunks, split_text_to_chunks


def test_load_markdown_chunks(tmp_path):
    path = tmp_path / "note.md"
    path.write_text("标题\n\n第一段。\n\n第二段。", encoding="utf-8")

    chunks = load_input_chunks(path, max_chars=8)

    assert len(chunks) == 2
    assert chunks[0].file_id == "note"
    assert "标题" in chunks[0].content


def test_extract_html_removes_script(tmp_path):
    path = tmp_path / "page.html"
    path.write_text("<html><script>bad()</script><body><h1>标题</h1><p>正文</p></body></html>", encoding="utf-8")

    text = extract_text(path)

    assert "标题" in text
    assert "正文" in text
    assert "bad()" not in text


def test_extract_csv_rows(tmp_path):
    path = tmp_path / "table.csv"
    path.write_text("name,role\nAlice,CEO\n", encoding="utf-8")

    assert extract_text(path) == "name | role\nAlice | CEO"


def test_extract_docx_paragraphs(tmp_path):
    from docx import Document

    path = tmp_path / "word.docx"
    document = Document()
    document.add_paragraph("Word 正文")
    document.save(path)

    assert "Word 正文" in extract_text(path)


def test_extract_xlsx_cells(tmp_path):
    from openpyxl import Workbook

    path = tmp_path / "sheet.xlsx"
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "People"
    worksheet.append(["name", "role"])
    worksheet.append(["Alice", "CEO"])
    workbook.save(path)

    text = extract_text(path)

    assert "# Sheet: People" in text
    assert "Alice | CEO" in text


def test_extract_blank_pdf(tmp_path):
    from pypdf import PdfWriter

    path = tmp_path / "blank.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=72, height=72)
    with path.open("wb") as file:
        writer.write(file)

    assert extract_text(path) == ""


def test_split_text_to_chunks_handles_single_long_paragraph(tmp_path):
    path = tmp_path / "plain.txt"
    chunks = split_text_to_chunks(path, "alpha\nbeta", max_chars=100)

    assert len(chunks) == 1
    assert chunks[0].content == "alpha\nbeta"
