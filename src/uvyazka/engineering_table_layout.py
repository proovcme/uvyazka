"""Paginated engineering tables shared by the PDF builder and local CLI."""
import csv
import json
from pathlib import Path

MM = 72 / 25.4
MAX_ROWS = 2000
MAX_BYTES = 1_500_000
MAX_TABLES = 20
FORMATS = {"A4": (210, 297), "A3": (420, 297)}
SCHEMA = {
    "max_tables": MAX_TABLES,
    "max_rows_total": MAX_ROWS,
    "max_payload_bytes": MAX_BYTES,
    "table": {
        "title": "Таблица оборудования",
        "format": "A3",
        "font_size_pt": 9,
        "notes": ["Примечание перед таблицей"],
        "columns": [
            {"title": "Поз.", "width": 1, "align": "center"},
            {"title": "Наименование", "width": 5, "align": "left"},
        ],
        "rows": [
            {"section": "Система A"},
            {"cells": ["1", "Прибор"], "source": {"index": 1, "page_number": 2}},
        ],
    },
    "source": "Optional 1-based index into the request's sources. PDF pages are physical; the anchor's page is used if omitted.",
    "width": "Relative column weight. Empty strings and nulls print as blank cells.",
}


def _label(value, maximum, *, allow_empty=False):
    if not isinstance(value, str) or len(value) > maximum:
        raise ValueError("Expected bounded table text")
    if any(ord(c) < 32 and c not in "\r\n\t" for c in value):
        raise ValueError("Unsupported table control character")
    if not allow_empty and not value.strip():
        raise ValueError("Table label is empty")
    return value.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")


def _bounded_number(value, lo, hi, name):
    if type(value) not in (int, float) or not lo <= value <= hi:
        raise ValueError(f"Invalid {name}")
    return value


def normalize_tables(tables, sources, source_record):
    if not isinstance(tables, list) or len(tables) > MAX_TABLES:
        raise ValueError(f"Provide at most {MAX_TABLES} tables")
    result, row_count, records = [], 0, {}
    for table in tables:
        if (not isinstance(table, dict) or not {"title", "columns", "rows"} <= table.keys()
                or set(table) - {"title", "format", "font_size_pt", "notes", "columns", "rows"}):
            raise ValueError("Invalid document table definition")
        title = _label(table["title"], 150)
        fmt = table.get("format", "A3")
        if not isinstance(fmt, str) or fmt not in FORMATS:
            raise ValueError("Choose A4 or A3 for a table")
        size = _bounded_number(table.get("font_size_pt", 9), 7, 12, "table font size")
        notes = table.get("notes", [])
        if not isinstance(notes, list) or len(notes) > 12:
            raise ValueError("At most 12 notes per table")
        notes = [_label(note, 1000) for note in notes]
        columns = table["columns"]
        if not isinstance(columns, list) or not 1 <= len(columns) <= 15:
            raise ValueError("Choose 1–15 table columns")
        normalized_columns = []
        for column in columns:
            if (not isinstance(column, dict) or "title" not in column
                    or set(column) - {"title", "width", "align"}):
                raise ValueError("Invalid table column")
            align = column.get("align", "left")
            if align not in ("left", "center", "right"):
                raise ValueError("Choose left, center or right table alignment")
            width = _bounded_number(column.get("width", 1), .1, 1000, "column width weight")
            normalized_columns.append({"title": _label(column["title"], 120), "width": width, "align": align})
        total_width = sum(column["width"] for column in normalized_columns)
        if min(column["width"] * (FORMATS[fmt][0] - 35) / total_width
               for column in normalized_columns) < 9:
            raise ValueError("Table column is narrower than 9 mm; adjust weights or page format")
        data = table["rows"]
        if not isinstance(data, list) or not data or row_count + len(data) > MAX_ROWS:
            raise ValueError(f"Provide 1–{MAX_ROWS} table rows across the document")
        row_count += len(data)
        rows, pending_section = [], False
        for row in data:
            if isinstance(row, dict) and set(row) == {"section"}:
                if pending_section:
                    raise ValueError("A section must contain at least one data row")
                rows.append({"section": _label(row["section"], 150)})
                pending_section = True
                continue
            if (not isinstance(row, dict) or "cells" not in row or set(row) - {"cells", "source"}
                    or not isinstance(row["cells"], list) or len(row["cells"]) != len(columns)):
                raise ValueError("Each data row must provide one cell per column")
            cells = [_label("" if item is None else item, 1500, allow_empty=True) for item in row["cells"]]
            entry = {"cells": cells}
            if "source" in row:
                ref = row["source"]
                if (not isinstance(ref, dict) or set(ref) - {"index", "page_number"}
                        or type(ref.get("index")) is not int or not 1 <= ref["index"] <= len(sources)):
                    raise ValueError("Table row source must refer to a pinned request source")
                index = ref["index"]
                if index not in records:
                    anchor = sources[index - 1]
                    if not isinstance(anchor, dict) or not isinstance(anchor.get("doc_id"), str):
                        raise ValueError("Invalid request source anchor")
                    records[index] = source_record(anchor["doc_id"])
                anchor = sources[index - 1]
                entry["source"] = {"index": index}
                if "page_number" in ref or "page_number" in anchor:
                    page = ref.get("page_number", anchor.get("page_number"))
                    record = records[index]
                    if (type(page) is not int or page < 1 or record["extension"] != ".pdf"
                            or record["page_count"] is None or page > record["page_count"]):
                        raise ValueError("Table row source requires a known physical page within the pinned PDF")
                    entry["source"]["page_number"] = page
            rows.append(entry)
            pending_section = False
        if pending_section:
            raise ValueError("A section must contain at least one data row")
        result.append({"title": title, "format": fmt, "font_size_pt": size, "notes": notes,
                       "columns": normalized_columns, "rows": rows})
    return result, {index: record["relative_path"] for index, record in records.items()}


def _lines(value, width, measure):
    result = []
    for paragraph in value.split("\n"):
        current = ""
        for word in paragraph.split():
            candidate = f"{current} {word}" if current else word
            if measure(candidate) <= width:
                current = candidate
                continue
            if current:
                result.append(current)
            current = ""
            for char in word:
                if current and measure(current + char) > width:
                    result.append(current)
                    current = ""
                current += char
        result.append(current)
    return result


def draw_table(fitz, table, font, start_page, source_paths):
    """Draw one validated table and record input row ranges per sheet."""
    size = table["font_size_pt"]
    pitch = size * max(1.28, font.ascender - font.descender + .08)
    pad = 1.7 * MM
    left, right = 25 * MM, (FORMATS[table["format"]][0] - 10) * MM
    columns = table["columns"]
    weight = sum(col["width"] for col in columns)
    edges = [left]
    for col in columns:
        edges.append(edges[-1] + (right - left) * col["width"] / weight)
    alignments = [col["align"] for col in columns]
    measure = lambda value: font.text_length(value, fontsize=size)

    def prepare(cells, positions):
        lines = [_lines(value, b - a - 2 * pad, measure)
                 for value, a, b in zip(cells, positions, positions[1:])]
        height = pitch * max(map(len, lines)) + 2 * pad
        return lines, height

    def draw(lines, height, positions, aligns, fill=None, *, border=True):
        nonlocal y
        for values, a, b, align in zip(lines, positions, positions[1:], aligns):
            if border:
                page.draw_rect(fitz.Rect(a, y, b, y + height), width=.4, color=(.12, .12, .12), fill=fill)
            for index, value in enumerate(values):
                if not value:
                    continue
                width = measure(value)
                x = a + pad if align == "left" else ((a + b - width) / 2 if align == "center" else b - pad - width)
                page.insert_text((x, y + pad + font.ascender * size + index * pitch), value,
                                 fontname="aec", fontsize=size)
        y += height

    def begin(continuation=False):
        nonlocal page, item, y, bottom
        label = table["title"] + (" — продолжение" if continuation else "")
        page, item = start_page(table["format"], label)
        y = 23 * MM
        bottom = (item["title_region_mm"][1] - 3) * MM
        item["table"] = {"title": table["title"], "first_row": None, "last_row": None}
        sheets.append(item)
        if not continuation:
            for note in [*table["notes"], *references]:
                lines, height = prepare([note], [left, right])
                if y + height + header_height > bottom:
                    raise ValueError("Table notes leave no room for its header")
                draw(lines, height, [left, right], ["left"], border=False)
        if y + header_height > bottom:
            raise ValueError("Table header exceeds the sheet body")
        draw(header, header_height, edges, alignments, (.94, .94, .94))

    indices = sorted({row["source"]["index"] for row in table["rows"] if "source" in row})
    references = [f"[{index}] {source_paths[index]}" for index in indices]
    header, header_height = prepare([col["title"] for col in columns], edges)
    page, item, y, bottom = None, None, 0, 0
    sheets, section = [], None
    begin()
    for index, row in enumerate(table["rows"], 1):
        if "section" in row:
            band, band_height = prepare([row["section"]], [left, right])
            _, next_height = prepare(_print_cells(table["rows"][index]), edges)
            if y + band_height + next_height > bottom:
                if item["table"]["first_row"] is None and len(sheets) == 1:
                    raise ValueError("Table notes leave no room for the first section and data row")
                begin(True)
            if y + band_height + next_height > bottom:
                raise ValueError(f"Table section and row {index + 1} exceed the sheet body")
            section = row["section"]
            draw(band, band_height, [left, right], ["left"], (.97, .97, .97))
        else:
            lines, height = prepare(_print_cells(row), edges)
            if y + height > bottom:
                if item["table"]["first_row"] is None and len(sheets) == 1:
                    raise ValueError("Table notes leave no room for the first data row")
                begin(True)
                if section:
                    band, band_height = prepare([section + " — продолжение"], [left, right])
                    if y + band_height + height > bottom:
                        raise ValueError(f"Table row {index} exceeds the sheet body")
                    draw(band, band_height, [left, right], ["left"], (.97, .97, .97))
            if y + height > bottom:
                raise ValueError(f"Table row {index} exceeds the sheet body")
            draw(lines, height, edges, alignments)
        if item["table"]["first_row"] is None:
            item["table"]["first_row"] = index
        item["table"]["last_row"] = index


def _print_cells(row):
    cells = row["cells"].copy()
    if "source" in row:
        ref = row["source"]
        label = f"[{ref['index']}" + (f", с. {ref['page_number']}" if "page_number" in ref else "") + "]"
        cells[-1] = f"{cells[-1]}\n{label}" if cells[-1] else label
    return cells


def load_recipe(path):
    """Read local JSON and optional CSV tables. MCP never resolves recipe paths."""
    path = Path(path)
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("Document recipe is too large")
    recipe = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(recipe, dict):
        raise ValueError("Document recipe must be an object")
    tables = recipe.get("tables", [])
    if not isinstance(tables, list) or len(tables) > MAX_TABLES:
        raise ValueError(f"Provide at most {MAX_TABLES} tables")
    remaining = MAX_ROWS
    for table in tables:
        if not isinstance(table, dict) or "csv" not in table:
            if isinstance(table, dict) and isinstance(table.get("rows"), list):
                remaining -= len(table["rows"])
            continue
        if "rows" in table:
            raise ValueError("Use either csv or rows in a table recipe")
        file = table.pop("csv")
        delimiter = table.pop("delimiter", ",")
        if not isinstance(file, str) or not file or delimiter not in (",", ";", "\t"):
            raise ValueError("Provide a CSV path and delimiter comma, semicolon or tab")
        source = path.parent / file
        if source.stat().st_size > MAX_BYTES:
            raise ValueError("CSV table is too large")
        with source.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, delimiter=delimiter, strict=True)
            try:
                header = next(reader, [])
                if not header:
                    raise ValueError("CSV requires a header")
                table.setdefault("columns", [{"title": title} for title in header])
                table["rows"] = []
                for row in reader:
                    remaining -= 1
                    if remaining < 0:
                        raise ValueError(f"Document exceeds {MAX_ROWS} table rows")
                    if len(row) != len(header):
                        raise ValueError(f"CSV row {reader.line_num} has the wrong number of columns")
                    table["rows"].append({"cells": row})
            except csv.Error as error:
                raise ValueError(f"Invalid CSV table at line {reader.line_num}: {error}") from error
    return recipe
