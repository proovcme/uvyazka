"""Editable project registers with ordered, data-driven grouping and Excel export."""
from __future__ import annotations

from collections import Counter
from io import BytesIO
import json
import math
import re

from .lookup import Lookup
from .core import connection, encode, now

SCHEMA = """
create table if not exists project_registers (
 id text primary key, title text not null, fields text not null, grouping text not null,
 revision integer not null, updated_at text not null, row_count integer not null);
create table if not exists project_register_rows (
 register_id text not null references project_registers(id) on delete cascade,
 row_id text not null, position integer not null, cells text not null, source_path text, sources text not null,
 primary key (register_id, row_id));
create index if not exists project_register_rows_order on project_register_rows(register_id, position);
"""
LINK_SCHEMA = """
create table if not exists project_register_links (
 left_register text not null, left_row text not null, right_register text not null, right_row text not null,
 basis text not null, primary key(left_register,left_row,right_register,right_row));
create index if not exists project_register_links_reverse on project_register_links(right_register,right_row);
"""

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SOURCE_LABELS = {
    "path": "Путь в Увязке", "cloud_path": "Путь в Яндекс MCP", "local_path": "Локальный путь",
    "sha256": "SHA-256", "revision": "Ревизия", "modified": "Изменён", "size": "Размер, байт",
    "format": "Формат", "sheet": "Лист", "row": "Строка", "page": "Страница",
    "textbox": "Текстовое поле", "note": "Примечание",
    "sender": "Отправитель письма", "received_at": "Получено", "subject": "Тема письма",
    "message_id": "Internet Message-ID", "attachment": "Вложение",
    "outlook_reference": "Ссылка на письмо Outlook",
}


def _field_keys(fields):
    return [field["id"] for field in fields]


def _clean_group(group_by, fields):
    keys = _field_keys(fields)
    if not isinstance(group_by, list) or any(not isinstance(key, str) or key not in keys for key in group_by):
        raise ValueError("Выберите поля реестра для группировки")
    if len(set(group_by)) != len(group_by):
        raise ValueError("Поле может участвовать в группировке только один раз")
    return group_by


def _sort_key(value):
    if value is None or value == "":
        return (3, ())
    if type(value) is bool:
        return (1, int(value))
    if type(value) in {int, float}:
        return (0, value)
    text = value.casefold()
    return (2, tuple((0, int(part)) if part.isdecimal() else (1, part)
                    for part in re.split(r"(\d+)", text) if part), text)


def _group_key(value):
    if value is None or value == "":
        return ("blank", None)
    if isinstance(value, str):
        return ("text", value.casefold())
    if type(value) in {int, float}:
        return ("number", value)
    return (type(value).__name__, value)


def validate_register_row(row_id, cells, source_path, sources, field_count):
    if not isinstance(row_id, str) or not row_id.strip() or len(row_id) > 180:
        raise ValueError("У каждой строки должен быть уникальный идентификатор")
    if not isinstance(cells, list) or len(cells) != field_count:
        raise ValueError(f"Строка {row_id} не соответствует полям реестра")
    for value in cells:
        if (type(value) not in {str, int, float, bool, type(None)}
                or isinstance(value, str) and len(value) > 32767
                or type(value) is float and not math.isfinite(value)):
            raise ValueError(f"Некорректное значение в строке {row_id}")
    if source_path is not None and (not isinstance(source_path, str) or len(source_path) > 1800):
        raise ValueError("Некорректный путь к источнику строки")
    if not isinstance(sources, list) or len(sources) > 20 or any(
        not isinstance(item, dict) or set(item) - SOURCE_LABELS.keys() or any(
            type(value) not in {str, int, type(None)} or isinstance(value, str) and len(value) > 1800
            for value in item.values()) for item in sources
    ):
        raise ValueError(f"Некорректные метаданные источника в строке {row_id}")


def upsert_register_row(db, register_id, row_id, cells, source_path, sources, *, reason=None):
    previous = db.execute("select position,cells,source_path,sources from project_register_rows where register_id=? and row_id=?",
                          (register_id, row_id)).fetchone()
    if register_id != "meeting-actions":
        from .im_journal import row_values, row_change
        meta = db.execute("select title,fields,revision from project_registers where id=?", (register_id,)).fetchone()
        fields = json.loads(meta["fields"])
        before = row_values(fields,json.loads(previous[1]),previous[2],json.loads(previous[3])) if previous else None
        row_change(db,register_id,row_id,meta["title"],meta["revision"]+1,before,
                   row_values(fields,cells,source_path,sources),reason)
    position = previous[0] if previous else db.execute(
        "select coalesce(max(position)+1,0) from project_register_rows where register_id=?", (register_id,)
    ).fetchone()[0]
    db.execute("""insert into project_register_rows values(?,?,?,?,?,?)
                  on conflict(register_id,row_id) do update set
                  cells=excluded.cells,source_path=excluded.source_path,sources=excluded.sources""",
               (register_id, row_id, position, encode(cells), source_path, encode(sources)))
    db.execute("update project_registers set updated_at=?,revision=revision+1,row_count=row_count+? where id=?",
               (now(), int(previous is None), register_id))


class ProjectRegisters:
    def __init__(self, workspace, project_id):
        self.workspace = workspace
        self.project_id = project_id
        self.db_path = workspace.db_path(project_id)

    def list(self):
        with connection(self.db_path, readonly=True) as db:
            if not db.execute("select 1 from sqlite_master where name='project_registers'").fetchone():
                return {"registers": []}
            entries = db.execute("select id,title,revision,updated_at,row_count from project_registers order by rowid")
            return {"registers": [dict(row) for row in entries]}

    def save(self, register_id, title, fields, rows, group_by=(), expected_revision=0, reason=None):
        if reason is not None and (not isinstance(reason,str) or not reason.strip() or len(reason)>2000):
            raise ValueError("Уточните причину изменения реестра")
        self.workspace.valid_id(register_id)
        if not isinstance(title, str) or not title.strip() or len(title) > 160:
            raise ValueError("Укажите название реестра до 160 символов")
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError("Укажите ожидаемую версию реестра")
        if not isinstance(fields, list) or not 1 <= len(fields) <= 64:
            raise ValueError("В реестре поддерживается от 1 до 64 полей")
        for field in fields:
            if (not isinstance(field, dict) or set(field) != {"id", "label"}
                    or not isinstance(field["id"], str) or not isinstance(field["label"], str)
                    or not field["label"].strip() or len(field["label"]) > 120):
                raise ValueError("Укажите идентификатор и название каждого поля")
            self.workspace.valid_id(field["id"])
        if len(set(_field_keys(fields))) != len(fields):
            raise ValueError("Идентификаторы полей должны быть уникальны")
        group_by = _clean_group(list(group_by) if isinstance(group_by, tuple) else group_by, fields)
        if not isinstance(rows, list) or len(rows) > 100000:
            raise ValueError("В одном реестре поддерживается до 100 000 строк")
        prepared, seen = [], set()
        for position, row in enumerate(rows):
            if not isinstance(row, dict):
                raise ValueError("Строки реестра должны быть объектами")
            row_id, cells, source, sources = row.get("id"), row.get("cells"), row.get("source_path"), row.get("sources", [])
            validate_register_row(row_id, cells, source, sources, len(fields))
            if row_id in seen:
                raise ValueError("У каждой строки должен быть уникальный идентификатор")
            seen.add(row_id)
            prepared.append((register_id, row_id, position, encode(cells), source, encode(sources)))
        with connection(self.db_path) as db:
            db.executescript(SCHEMA)
            db.execute("begin immediate")
            current = db.execute("select revision from project_registers where id=?", (register_id,)).fetchone()
            if expected_revision != (current[0] if current else 0):
                raise ValueError("Реестр изменился. Обновите представление перед сохранением")
            revision = expected_revision + 1
            from .im_journal import register_changes
            register_changes(db,register_id,title.strip(),fields,prepared,revision,reason)
            db.execute("""insert into project_registers values (?,?,?,?,?,?,?)
                       on conflict(id) do update set title=excluded.title, fields=excluded.fields,
                       grouping=excluded.grouping, revision=excluded.revision, updated_at=excluded.updated_at,
                       row_count=excluded.row_count""",
                       (register_id, title.strip(), encode(fields), encode(group_by), revision, now(), len(prepared)))
            db.execute("delete from project_register_rows where register_id=?", (register_id,))
            db.executemany("insert into project_register_rows values (?,?,?,?,?,?)", prepared)
        return {"id": register_id, "revision": revision, "row_count": len(prepared)}

    def search(self, query, offset=0):
        if not 1 <= len(query.strip()) <= 500 or offset < 0:
            raise ValueError("Проверьте запрос и номер страницы")
        lookup = Lookup(query)
        hits = []
        with connection(self.db_path, readonly=True) as db:
            if not db.execute("select 1 from sqlite_master where name='project_registers'").fetchone():
                return dict(items=[], total=0, next_offset=None)
            for reg, title, key, cells in db.execute("""
                    select r.register_id,g.title,r.row_id,r.cells from project_register_rows r
                    join project_registers g on g.id=r.register_id order by r.register_id,r.position"""):
                values = [str(x) for x in json.loads(cells) if x is not None and x != ""]
                line = " · ".join(values)
                score = lookup.rank(line)
                if score is None:
                    continue
                relevant = [x for x in values if lookup.rank(x) is not None]
                focus = min(relevant, key=len, default=line)
                priority = (score, lookup.proximity(focus), not relevant, len(focus), len(line))
                if not relevant:
                    relevant = [x for x in values if any(word in x.casefold() for word, _, _ in lookup.terms)]
                preview = " · ".join(dict.fromkeys(relevant + values))[:360]
                hits.append((priority, dict(register_id=reg, title=title, row_id=key, preview=preview, rank=score)))
        hits.sort(key=lambda hit: hit[0])
        end = offset + 25
        return dict(items=[hit[1] for hit in hits[offset:end]], total=len(hits),
                    next_offset=end if end < len(hits) else None)

    def _selection(self, register_id, group_by, query, filters, row_id=None, *, sort_by=None, descending=False):
        self.workspace.valid_id(register_id)
        if not isinstance(query, str) or len(query) > 250:
            raise ValueError("Поисковый запрос слишком длинный")
        with connection(self.db_path, readonly=True) as db:
            db.execute("begin")
            if not db.execute("select 1 from sqlite_master where name='project_registers'").fetchone():
                raise ValueError("Реестры по этому проекту ещё не созданы")
            register = db.execute("select * from project_registers where id=?", (register_id,)).fetchone()
            if register is None:
                raise ValueError("Реестр не найден")
            card = dict(register)
            fields = json.loads(card["fields"])
            default_grouping = json.loads(card.pop("grouping"))
            card.update(fields=fields, default_grouping=default_grouping)
            grouping = default_grouping if group_by is None else _clean_group(group_by, fields)
            columns = {field["id"]: index for index, field in enumerate(fields)}
            if sort_by is not None and (not isinstance(sort_by, str) or sort_by not in columns):
                raise ValueError("Выберите поле сортировки из реестра")
            if not isinstance(filters, dict) or any(
                key not in columns or not isinstance(value, str) or len(value) > 250 for key, value in filters.items()
            ):
                raise ValueError("Выберите корректные поля для отбора")
            chosen = [(columns[key], value.strip().casefold()) for key, value in filters.items() if value.strip()]
            group_columns = [columns[key] for key in grouping]
            terms = Lookup(query) if query.strip() else None
            selected = []
            def search_text(value):
                return str(value if value is not None else "").casefold()
            query_rows = """select r.row_id,r.cells,r.source_path,r.sources,d.doc_id,d.sha256,d.extension
                    from project_register_rows r left join documents d on d.relative_path=r.source_path
                    where r.register_id=?"""
            args = [register_id]
            if row_id is not None:
                query_rows += " and r.row_id=?"
                args.append(row_id)
            for record in db.execute(query_rows + " order by r.position", args):
                cells = json.loads(record["cells"])
                if any(value not in search_text(cells[index]) for index, value in chosen):
                    continue
                if terms:
                    text = " ".join(search_text(value) for value in cells)
                    if terms.rank(text) is None:
                        continue
                sources = json.loads(record["sources"])
                pinned = next((entry.get("sha256") for entry in sources
                               if entry.get("path") == record["source_path"] and entry.get("sha256")), None)
                current = not pinned or pinned == record["sha256"]
                selected.append({"id": record["row_id"], "cells": cells, "source_path": record["source_path"],
                                 "doc_id": record["doc_id"] if current else None, "sha256": record["sha256"],
                                 "extension": record["extension"], "sources": sources,
                                 "source_changed": bool(record["doc_id"] and not current)})
        order = list(grouping)
        if sort_by is not None and sort_by not in order:
            order.append(sort_by)
        for key in reversed(order):
            index = columns[key]
            known = [row for row in selected if row['cells'][index] not in (None, '')]
            unknown = [row for row in selected if row['cells'][index] in (None, '')]
            selected = sorted(known, key=lambda row: _sort_key(row['cells'][index]),
                              reverse=key==sort_by and descending) + unknown
        return card, grouping, group_columns, selected

    def view(self, register_id, group_by=None, query="", filters=None, offset=0, limit=40, *, sort_by=None, descending=False):
        if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
            raise ValueError("Некорректные границы страницы реестра")
        card, grouping, columns, selected = self._selection(register_id, group_by, query, filters or {},
                                                            sort_by=sort_by, descending=descending)
        counts = Counter()
        for row in selected:
            key = tuple(_group_key(row["cells"][i]) for i in columns)
            for length in range(1, len(key) + 1):
                counts[key[:length]] += 1
        page = selected[offset:offset + limit]
        for row in page:
            key = tuple(_group_key(row["cells"][i]) for i in columns)
            row["group_counts"] = [counts[key[:length]] for length in range(1, len(key) + 1)]
        return dict(register=card, group_by=grouping, rows=page, total=len(selected), offset=offset,
                    next_offset=offset + limit if offset + limit < len(selected) else None)

    def replace_links(self, left, right, links):
        self.workspace.valid_id(left)
        self.workspace.valid_id(right)
        if left == right or not isinstance(links, list) or len(links) > 20000:
            raise ValueError("Укажите два разных реестра и набор связей")
        # A pair has one direction in storage, but both directions in the UI.
        reverse = left > right
        if reverse:
            left, right = right, left
        prepared = {}
        for item in links:
            if not isinstance(item, dict):
                raise ValueError("Связи должны быть объектами")
            lhs, rhs, basis = item.get("left_row"), item.get("right_row"), item.get("basis")
            if not all(isinstance(value, str) and value.strip() for value in (lhs, rhs, basis)) or len(basis) > 500:
                raise ValueError("У каждой связи нужны две записи и основание")
            prepared[(rhs, lhs) if reverse else (lhs, rhs)] = basis
        with connection(self.db_path) as db:
            db.executescript(LINK_SCHEMA)
            db.execute("begin immediate")
            row_ids = [{r[0] for r in db.execute("select row_id from project_register_rows where register_id=?", (name,))}
                       for name in (left, right)]
            if any(not ids for ids in row_ids):
                raise ValueError("Оба реестра должны содержать записи")
            if any(lhs not in row_ids[0] or rhs not in row_ids[1] for lhs, rhs in prepared):
                raise ValueError("Одна из связанных записей изменилась или отсутствует")
            db.execute("delete from project_register_links where left_register=? and right_register=?", (left, right))
            db.executemany("insert into project_register_links values (?,?,?,?,?)",
                           [(left, lhs, right, rhs, basis) for (lhs,rhs),basis in prepared.items()])
        return {"linked": len(prepared)}

    def record(self, register_id, row_id):
        card, _, _, rows = self._selection(register_id, [], "", {}, row_id)
        if not rows:
            raise ValueError("Запись не найдена")
        links = []
        plan = None
        with connection(self.db_path, readonly=True) as db:
            tables = {row[0] for row in db.execute("select name from sqlite_master where type='table'")}
            plan_ids = {row[0] for row in db.execute('select register_id from microsoft_project_sources')} \
                if 'microsoft_project_sources' in tables else set()
            if register_id in plan_ids:
                plan = db.execute("""select count(*) from project_register_rows where register_id=? and position <
                    (select position from project_register_rows where register_id=? and row_id=?)""",
                                  (register_id, register_id, row_id)).fetchone()[0]
            if 'project_register_links' in tables:
                linked = db.execute("""
                    select v.id,v.title,v.fields,r.row_id,r.cells,e.basis
                    from (
                      select right_register as target,right_row as target_id,basis from project_register_links
                        where left_register=? and left_row=?
                      union all
                      select left_register,left_row,basis from project_register_links where right_register=? and right_row=?
                    ) e join project_registers v on v.id=e.target
                        join project_register_rows r on r.register_id=v.id and r.row_id=e.target_id
                    order by v.title,r.position
                    """, (register_id,row_id,register_id,row_id))
                for item in linked:
                    values = dict(zip(_field_keys(json.loads(item["fields"])), json.loads(item["cells"])))
                    name = next((values.get(key) for key in ("file","name","object","subject","package","zone") if values.get(key)), item["row_id"])
                    link = {"register_id":item["id"], "register_title":item["title"],
                            "row_id":item["row_id"], "name":name, "basis":item["basis"]}
                    if item['id'] in plan_ids:
                        link['schedule'] = {key:values.get(key) for key in
                                            ('wbs','start','finish','kind','stage','design_stage','work_stage','coordination_status')}
                    links.append(link)
            object_ids = {link["row_id"] for link in links if link["register_id"]=="objects"}
            if register_id == "objects":
                object_ids.add(row_id)
            if register_id in {"documents", "design", "bim-models", "site-plan"}:
                values = dict(zip(_field_keys(card["fields"]), rows[0]["cells"]))
                if isinstance(values.get("object_id"), str):
                    object_ids.add(values["object_id"])
                if rows[0]["doc_id"] and "review_tasks" in tables:
                    object_ids.update(r[0] for r in db.execute("""
                        select distinct json_extract(t.payload,'$.object_id') from review_tasks t
                        join json_each(t.payload,'$.units') u join json_each(u.value,'$.sources') s
                        where json_extract(s.value,'$.doc_id')=? and json_extract(s.value,'$.sha256')=?
                        and t.revision=(select max(h.revision) from review_tasks h where h.task_id=t.task_id)
                        """, (rows[0]["doc_id"],rows[0]["sha256"])))
            plan_objects = []
            if object_ids:
                for obj in db.execute("""select r.row_id,r.cells,v.fields from project_register_rows r
                        join project_registers v on r.register_id=v.id where r.register_id='objects' order by r.position"""):
                    if obj[0] in object_ids:
                        values = dict(zip(_field_keys(json.loads(obj[2])), json.loads(obj[1])))
                        plan_objects.append(dict(id=obj[0], name=values.get("object") or obj[0]))
        return {"register":card, "row":rows[0], "related":links, "plan_task_position":plan,
                "plan_objects":plan_objects}

    def evidence(self, register_id, row_id, source_index):
        record = self.record(register_id, row_id)
        sources = record["row"]["sources"]
        if type(source_index) is not int or not 0 <= source_index < len(sources):
            raise ValueError("Источник записи не найден")
        source = sources[source_index]
        with connection(self.db_path, readonly=True) as db:
            doc = db.execute("select doc_id,sha256,parser_revision,index_status from documents where relative_path=?",
                             (source.get("path"),)).fetchone()
            if not doc or doc["index_status"] != "text_indexed":
                raise ValueError("Для этого источника ещё нет извлечённого текста")
            pinned = source.get("sha256")
            if pinned and pinned != doc["sha256"]:
                raise ValueError("Версия источника изменилась. Сначала сверьте запись реестра")
            tests, values = [], [doc["doc_id"], doc["sha256"], doc["parser_revision"]]
            for key, locator_key in (("sheet","sheet"),("row","row"),("page","pdf_page"),("textbox","textbox")):
                if key in source:
                    tests.append(f"json_extract(locator,'$.{locator_key}')=?")
                    values.append(source[key])
            where = " and ".join(["doc_id=?", "sha256=?", "parser_revision=?", *tests])
            block = db.execute("select page_number from pages where "+where+" order by page_number limit 1", values).fetchone()
        if not block:
            raise ValueError("Указанный лист, строка или страница не найдены в извлечённом тексте")
        return self.workspace.read_evidence(self.project_id,doc["doc_id"],block[0],sha256=doc["sha256"],
                                            parser_revision=doc["parser_revision"])

    def xlsx(self, register_id, group_by=None, query="", filters=None, visible=None, include_sources=True, *, sort_by=None, descending=False):
        from openpyxl import Workbook
        from openpyxl.cell import WriteOnlyCell
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        card, grouping, columns, rows = self._selection(register_id, group_by, query, filters or {},
                                                        sort_by=sort_by, descending=descending)
        fields = card["fields"]
        if visible is not None:
            _clean_group(visible, fields)
            if not visible:
                raise ValueError("Выберите хотя бы одну колонку для выгрузки")
            indexes = {field["id"]: i for i, field in enumerate(fields)}
            order = [indexes[key] for key in visible]
        else:
            order = columns + [i for i in range(len(fields)) if i not in columns]
        has_sources = include_sources and any(row["sources"] for row in rows)
        book = Workbook(write_only=True)
        sheet = book.create_sheet("Реестр")
        sheet.freeze_panes = "A2"
        sheet.sheet_view.showGridLines = False

        def append(target, values, header=False):
            cells = []
            for value in values:
                if isinstance(value, str) or header:
                    cell = WriteOnlyCell(target, value=value)
                    cell.data_type = "s"
                    if header:
                        cell.font = Font(bold=True, color="FFFFFF")
                        cell.fill = PatternFill(fill_type="solid", fgColor="204252")
                        cell.alignment = Alignment(vertical="center", wrap_text=True)
                    cells.append(cell)
                else:
                    cells.append(value)
            target.append(cells)

        for position, index in enumerate(order, 1):
            sheet.column_dimensions[get_column_letter(position)].width = min(58, max(17, len(fields[index]["label"]) + 4))
        sheet.row_dimensions[1].height = 30
        if has_sources:
            sheet.column_dimensions[get_column_letter(len(order) + 1)].width = 28
        append(sheet, [fields[i]["label"] for i in order] + (["Код строки"] if has_sources else []), True)
        for row in rows:
            append(sheet, [row["cells"][i] for i in order] + ([row["id"]] if has_sources else []))
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(order) + int(has_sources))}{len(rows) + 1}"
        details = book.create_sheet("Отбор")
        details.column_dimensions["A"].width = 28
        details.column_dimensions["B"].width = 90
        labels = {field["id"]: field["label"] for field in fields}
        append(details, ["Параметр", "Значение"], True)
        for pair in (
            ("Реестр", card["title"]), ("Версия", card["revision"]), ("Строк", len(rows)),
            ("Группировка по порядку", " → ".join(labels[key] for key in grouping)),
            ("Поиск", query),
        ):
            append(details, pair)
        for key, value in (filters or {}).items():
            append(details, (labels[key], value))
        if has_sources:
            sources = book.create_sheet("Источники")
            sources.freeze_panes = "B2"
            for column in range(1, len(SOURCE_LABELS) + 2):
                sources.column_dimensions[get_column_letter(column)].width = 28
            append(sources, ["Код строки", *SOURCE_LABELS.values()], True)
            for row in rows:
                for source in row["sources"]:
                    append(sources, [row["id"], *(source.get(key) for key in SOURCE_LABELS)])
        result = BytesIO()
        book.save(result)
        return card["title"], result.getvalue()
