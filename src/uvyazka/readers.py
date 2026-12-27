"""Literal readers; layout/OCR and engineering interpretation are separate stages."""
from __future__ import annotations

import csv
import io
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile
from importlib.metadata import version, PackageNotFoundError

READER_REVISION = "literal-readers-v1"
SUPPORTED = {".txt", ".md", ".csv", ".tsv", ".pdf", ".docx", ".xlsx", ".xlsm", ".xls", ".vtt", ".srt"}
MAX_ROWS = 20000
MAX_CELLS = 300000
MAX_EXPANDED_BYTES = 64 * 1024 * 1024


def revision_for(suffix: str) -> str:
    if suffix in {".vtt", ".srt"}:
        return READER_REVISION + ";captions-v1;" + suffix[1:]
    package = {".pdf": "PyMuPDF", ".docx": "python-docx", ".xlsx": "openpyxl", ".xlsm": "openpyxl", ".xls":"xlrd"}.get(suffix)
    if not package:
        return READER_REVISION
    try:
        installed = version(package)
    except PackageNotFoundError:
        installed = "unavailable"
    # Excel row locators changed without invalidating unrelated PDF/Word evidence.
    adapter = ';row-locators-v5' if suffix in {'.xlsx','.xlsm'} else ';textboxes-v1' if suffix == '.docx' else ''
    return READER_REVISION + ";" + package + "=" + installed + adapter


def word_textboxes(document_xml):
    word = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    compatibility = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"

    def boxes(element):
        if element.tag == word + "txbxContent":
            paragraphs = ["".join(node.text or "" for node in p.iter(word + "t")).strip()
                          for p in element.iter(word + "p")]
            if text := "\n".join(line for line in paragraphs if line):
                yield text
            return
        if element.tag == compatibility + "AlternateContent":
            for branch in element:
                preferred = list(boxes(branch))
                if preferred:
                    yield from preferred
                    return
        else:
            for child in element:
                yield from boxes(child)

    yield from boxes(ET.fromstring(document_xml))


def read_blocks(path: Path) -> list[dict]:
    return list(iter_blocks(path, path.suffix.lower()))


def iter_blocks(source: Path | io.BytesIO, suffix: str):
    """Yield the same literal evidence from a local path or seekable in-memory bytes."""
    if suffix not in SUPPORTED:
        raise ValueError("Format is registered but requires another reader: " + suffix)
    if isinstance(source, Path) and source.stat().st_size > MAX_EXPANDED_BYTES:
        raise ValueError("Source exceeds 64 MiB; use a bounded adapter")

    def block(text: str, locator: dict) -> dict:
        return {"text": text, "locator": locator}

    if suffix in {".srt", ".vtt"}:
        from .captions import captions
        yield from captions(source.read_bytes() if isinstance(source, Path) else source.getvalue(), suffix)
    elif suffix == ".pdf":
        try:
            import pymupdf
        except ImportError as exc:
            raise ValueError("Install uvyazka[readers] for PDF") from exc
        pdf = pymupdf.open(source) if isinstance(source, Path) else pymupdf.open(stream=source, filetype="pdf")
        with pdf as doc:
            if doc.needs_pass:
                raise ValueError("Encrypted PDF requires an approved readable copy")
            if len(doc) > 10000:
                raise ValueError("PDF exceeds 10000 pages; use a bounded adapter")
            for n, page in enumerate(doc, 1):
                yield block(page.get_text(), {"kind": "pdf_page", "pdf_page": n})
    elif suffix == ".docx":
        try:
            from docx import Document
        except ImportError as exc:
            raise ValueError("Install uvyazka[readers] for DOCX") from exc
        with zipfile.ZipFile(source) as archive:
            if sum(i.file_size for i in archive.infolist()) > MAX_EXPANDED_BYTES:
                raise ValueError("Expanded DOCX exceeds 64 MiB")
            document_xml = archive.read("word/document.xml")
        doc = Document(source)
        for n, paragraph in enumerate(doc.paragraphs, 1):
            if paragraph.text.strip():
                yield block(paragraph.text, {"kind": "docx_paragraph", "paragraph": n, "note": "Not a physical page"})
        for table_no, table in enumerate(doc.tables, 1):
            for row_no, row in enumerate(table.rows, 1):
                yield block(" | ".join(cell.text for cell in row.cells), {"kind": "docx_table_row", "table": table_no, "row": row_no})
        for n, value in enumerate(word_textboxes(document_xml), 1):
            yield block(value, {"kind": "docx_textbox", "textbox": n, "note": "Logical textbox, not a physical page"})
    elif suffix == '.xls':
        from .structured_readers import xls_units
        data = source.read_bytes() if isinstance(source, Path) else source.getvalue()
        _, sheets = xls_units(data, 0, 10000)
        count = returned = 0
        for sheet in sheets:
            if not sheet['tables']:raise ValueError('XLS sheet exceeds row/column/cell bounds')
            for row in sheet['tables'][0]['rows']:
                cells=[dict(cell=c['locator']['cell'],value=c['text'],type='xls_literal_or_cached',
                            formula_status='unknown') for c in row if c['text'] not in (None,'')]
                count+=len(cells)
                if count > MAX_CELLS or returned >= MAX_ROWS:
                    raise ValueError('XLS exceeds total row/cell bounds')
                if cells:
                    returned += 1
                    yield block('Лист: '+sheet['name']+'\n'+'\n'.join(c['cell']+': '+c['value'] for c in cells),
                                dict(kind='excel_row',sheet=sheet['name'],row=row[0]['row'],cells=cells,
                                     note='XLS formulas are not exposed; values may be saved calculation results'))
    elif suffix in {".xlsx", ".xlsm"}:
        try:
            from .xlsx_compat import load_workbook
        except ImportError as exc:
            raise ValueError("Install uvyazka[readers] for XLSX/XLSM") from exc
        with zipfile.ZipFile(source) as archive:
            if sum(i.file_size for i in archive.infolist()) > MAX_EXPANDED_BYTES:
                raise ValueError("Expanded workbook exceeds 64 MiB")
        book = load_workbook(source, read_only=True, data_only=False, keep_links=False)
        cached = None
        try:
            cached = load_workbook(source, read_only=True, data_only=True, keep_links=False)
            count = returned = 0
            for sheet in book:
                cached_sheet = cached[sheet.title]
                max_row, max_column = sheet.max_row or 0, sheet.max_column or 0
                # The sheet dimension includes formatting. Bound allocation here and
                # check the 512-column data limit on actual cells below.
                if max_row > MAX_ROWS or max_column > 16384 or max_row * max_column > MAX_CELLS:
                    raise ValueError("Workbook sheet exceeds row/column/cell bounds")
                for row_number, (row, values) in enumerate(zip(sheet.iter_rows(), cached_sheet.iter_rows(values_only=True)),1):
                    if row_number > MAX_ROWS:
                        raise ValueError("Workbook sheet exceeds row/column/cell bounds")
                    if len(row) > 512:
                        if any(cell.value is not None for cell in row[512:]) or any(value is not None for value in values[512:]):
                            raise ValueError("Workbook sheet contains values beyond column 512")
                        # Some workbooks serialize unused styles far beyond their cells with values.
                        row, values = row[:512], values[:512]
                    cells = []
                    for cell, value in zip(row, values):
                        if cell.value is None:
                            continue
                        item = {"cell": cell.coordinate, "value": str(cell.value), "type": cell.data_type}
                        if cell.data_type == "f":
                            item.update(formula=str(cell.value), cached_value=str(value) if value is not None else None, needs_recalculation=value is None)
                        cells.append(item)
                    count += len(cells)
                    if count > MAX_CELLS or returned >= MAX_ROWS:
                        raise ValueError("Workbook exceeds total row/cell bounds")
                    if cells:
                        text = "Лист: " + sheet.title + "\n" + "\n".join(c["cell"] + ": " + c["value"] + (" [cached: " + str(c["cached_value"]) + "]" if "formula" in c else "") for c in cells)
                        returned += 1
                        yield block(text, {"kind": "excel_row", "sheet": sheet.title, "row": row_number, "cells": cells, "note": "Formulas/macros are not executed"})
        finally:
            book.close()
            if cached:
                cached.close()
    elif suffix in {".csv", ".tsv"}:
        text = source.read_text(encoding="utf-8-sig") if isinstance(source, Path) else source.getvalue().decode("utf-8-sig")
        delimiter = "\t" if suffix == ".tsv" else None
        dialect = None
        if delimiter is None:
            try:
                dialect = csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
            except csv.Error:
                delimiter = ","
        rows = csv.reader(io.StringIO(text), dialect=dialect) if dialect else csv.reader(io.StringIO(text), delimiter=delimiter)
        count = 0
        for n, row in enumerate(rows, 1):
            count += len(row)
            if n > MAX_ROWS or len(row) > 512 or count > MAX_CELLS:
                raise ValueError("CSV exceeds row/column/cell bounds")
            if any(value != "" for value in row):
                yield block(" | ".join(f"C{i}: {value}" for i, value in enumerate(row, 1)), {"kind": "csv_row", "row": n, "cells": row})
    else:
        text = source.read_text(encoding="utf-8-sig") if isinstance(source, Path) else source.getvalue().decode("utf-8-sig")
        for n, line in enumerate(text.splitlines(), 1):
            if line.strip():
                yield block(line, {"kind": "text_line", "line": n})
