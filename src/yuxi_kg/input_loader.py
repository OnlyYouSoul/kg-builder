from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterable

from .models import Chunk
from .utils import hashstr

TEXT_SUFFIXES = {".txt", ".md", ".markdown"}
HTML_SUFFIXES = {".html", ".htm"}
WORD_SUFFIXES = {".docx"}
EXCEL_SUFFIXES = {".xlsx", ".xlsm", ".xls"}
CSV_SUFFIXES = {".csv", ".tsv"}
PDF_SUFFIXES = {".pdf"}
SUPPORTED_SUFFIXES = TEXT_SUFFIXES | HTML_SUFFIXES | WORD_SUFFIXES | EXCEL_SUFFIXES | CSV_SUFFIXES | PDF_SUFFIXES


def load_input_chunks(path: str | Path, *, max_chars: int = 1600) -> list[Chunk]:
    input_path = Path(path)
    files = list(_iter_input_files(input_path))
    chunks: list[Chunk] = []
    for file_path in files:
        text = extract_text(file_path)
        chunks.extend(split_text_to_chunks(file_path, text, start_index=len(chunks), max_chars=max_chars))
    return chunks


def extract_text(path: str | Path) -> str:
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    if suffix in TEXT_SUFFIXES:
        return file_path.read_text(encoding="utf-8")
    if suffix in HTML_SUFFIXES:
        return _extract_html(file_path)
    if suffix in WORD_SUFFIXES:
        return _extract_docx(file_path)
    if suffix in EXCEL_SUFFIXES:
        return _extract_excel(file_path)
    if suffix in CSV_SUFFIXES:
        return _extract_csv(file_path)
    if suffix in PDF_SUFFIXES:
        return _extract_pdf(file_path)
    raise ValueError(f"Unsupported input file type: {file_path.suffix}")


def split_text_to_chunks(file_path: Path, text: str, *, start_index: int = 0, max_chars: int = 1600) -> list[Chunk]:
    normalized_text = text.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = [part.strip() for part in normalized_text.split("\n\n") if part.strip()]
    if not paragraphs and normalized_text.strip():
        paragraphs = [normalized_text.strip()]

    chunks: list[Chunk] = []
    current = ""
    start_pos = 0
    cursor = 0
    for paragraph in paragraphs:
        paragraph_start = normalized_text.find(paragraph, cursor)
        if paragraph_start < 0:
            paragraph_start = cursor
        cursor = paragraph_start + len(paragraph)
        if current and len(current) + len(paragraph) + 2 > max_chars:
            chunks.append(_chunk_from_text(file_path, start_index + len(chunks), current, start_pos))
            current = paragraph
            start_pos = paragraph_start
        else:
            if not current:
                start_pos = paragraph_start
                current = paragraph
            else:
                current = f"{current}\n\n{paragraph}"
    if current:
        chunks.append(_chunk_from_text(file_path, start_index + len(chunks), current, start_pos))
    return chunks


def _iter_input_files(path: Path) -> Iterable[Path]:
    if path.is_file():
        if path.suffix.lower() not in SUPPORTED_SUFFIXES:
            raise ValueError(f"Unsupported input file type: {path.suffix}")
        yield path
        return
    if not path.is_dir():
        raise FileNotFoundError(path)
    for file_path in sorted(path.rglob("*")):
        if file_path.is_file() and file_path.suffix.lower() in SUPPORTED_SUFFIXES:
            yield file_path


def _extract_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF input requires pypdf. Install project dependencies first.") from exc

    reader = PdfReader(str(path))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n\n".join(page.strip() for page in pages if page.strip())


def _extract_docx(path: Path) -> str:
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError("Word input requires python-docx. Install project dependencies first.") from exc

    document = Document(str(path))
    parts: list[str] = []
    parts.extend(paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip())
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n\n".join(parts)


def _extract_excel(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise RuntimeError("Excel input requires openpyxl. Install project dependencies first.") from exc
        workbook = load_workbook(path, read_only=True, data_only=True)
        parts: list[str] = []
        for sheet in workbook.worksheets:
            parts.append(f"# Sheet: {sheet.title}")
            for row in sheet.iter_rows(values_only=True):
                values = [_cell_to_text(value) for value in row]
                line = " | ".join(value for value in values if value)
                if line:
                    parts.append(line)
        workbook.close()
        return "\n".join(parts)

    try:
        import xlrd
    except ImportError as exc:
        raise RuntimeError("Legacy .xls input requires xlrd. Install project dependencies first.") from exc
    workbook = xlrd.open_workbook(str(path))
    parts = []
    for sheet in workbook.sheets():
        parts.append(f"# Sheet: {sheet.name}")
        for row_index in range(sheet.nrows):
            values = [_cell_to_text(sheet.cell_value(row_index, col_index)) for col_index in range(sheet.ncols)]
            line = " | ".join(value for value in values if value)
            if line:
                parts.append(line)
    return "\n".join(parts)


def _extract_csv(path: Path) -> str:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file, delimiter=delimiter)
        return "\n".join(" | ".join(cell.strip() for cell in row if cell.strip()) for row in reader)


def _extract_html(path: Path) -> str:
    html = path.read_text(encoding="utf-8")
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        return _HTMLTextExtractor.extract(html)
    soup = BeautifulSoup(html, "html.parser")
    for item in soup(["script", "style", "noscript"]):
        item.decompose()
    return soup.get_text("\n", strip=True)


def _cell_to_text(value) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _chunk_from_text(file_path: Path, index: int, content: str, start_pos: int) -> Chunk:
    chunk_id = hashstr(f"{file_path.name}:{index}:{content}")
    return Chunk(
        chunk_id=chunk_id,
        file_id=file_path.stem,
        content=content,
        chunk_index=index,
        start_char_pos=start_pos,
        end_char_pos=start_pos + len(content),
    )


class _HTMLTextExtractor:
    @staticmethod
    def extract(html: str) -> str:
        from html.parser import HTMLParser

        class Parser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.parts: list[str] = []
                self._ignored_depth = 0

            def handle_starttag(self, tag: str, attrs) -> None:
                if tag.lower() in {"script", "style", "noscript"}:
                    self._ignored_depth += 1

            def handle_endtag(self, tag: str) -> None:
                if tag.lower() in {"script", "style", "noscript"} and self._ignored_depth:
                    self._ignored_depth -= 1

            def handle_data(self, data: str) -> None:
                if self._ignored_depth:
                    return
                text = data.strip()
                if text:
                    self.parts.append(text)

        parser = Parser()
        parser.feed(html)
        return "\n".join(parser.parts)
