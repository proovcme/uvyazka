"""Edit one archive entry and its review record in the same project transaction."""

import json

from .core import connection, encode, now
from .project_registers import LINK_SCHEMA, ProjectRegisters

DOCUMENTS = "documents"
OBJECTS = "objects"
EDITABLE = ("stage", "discipline", "document_kind", "object_ids")
REVIEW_FIELDS = {"file_id", "review", "basis", "stage", "object", "document_kind"}
HISTORY = """
create table if not exists file_classification_history (
    id integer primary key,
    document_id text not null,
    changed_at text not null,
    reason text not null,
    before_values text not null,
    after_values text not null
);
create index if not exists file_classification_history_document
    on file_classification_history(document_id,id desc);
"""


class ClassificationConflict(ValueError):
    pass


def _schema(db, register):
    card = db.execute("select fields,revision from project_registers where id=?", (register,)).fetchone()
    if not card:
        return {}, None
    return {field["id"]: i for i, field in enumerate(json.loads(card["fields"]))}, card["revision"]


def _review_schemas(db):
    result = {}
    for row in db.execute("select id,fields,revision from project_registers where id<>?", (DOCUMENTS,)):
        columns = {field["id"]: i for i, field in enumerate(json.loads(row["fields"]))}
        if REVIEW_FIELDS <= columns.keys():
            result[row["id"]] = columns, row["revision"]
    return result


def _cells(db, register, row_id):
    value = db.execute("select cells from project_register_rows where register_id=? and row_id=?",
                       (register, row_id)).fetchone()
    if not value:
        raise ValueError("Запись файла не найдена")
    return json.loads(value["cells"])


def _linked_objects(db, document_id):
    if not db.execute("select 1 from sqlite_master where name='project_register_links'").fetchone():
        return []
    return [r[0] for r in db.execute(
        "select right_row from project_register_links where left_register=? and left_row=? and right_register=? order by right_row",
        (DOCUMENTS, document_id, OBJECTS))]


def _entry(db, register, row_id):
    columns, revision = _schema(db, DOCUMENTS)
    if not {"file", "stage", "object", "object_id", "discipline", "document_kind"} <= columns.keys():
        raise ValueError("В проекте ещё нет полей для классификации файлов")
    review_schemas = _review_schemas(db)
    document_id = row_id
    if register != DOCUMENTS:
        if register not in review_schemas:
            raise ValueError("Классификация доступна в архиве документов и реестрах разбора")
        review_columns, _ = review_schemas[register]
        document_id = _cells(db, register, row_id)[review_columns["file_id"]]
    cells = _cells(db, DOCUMENTS, document_id)
    values = {key: cells[columns[key]] for key in ("file", "stage", "object", "discipline", "document_kind")}
    object_id = cells[columns["object_id"]]
    values["object_ids"] = _linked_objects(db, document_id) or ([object_id] if object_id else [])
    revisions = {DOCUMENTS: revision, **{key: info[1] for key, info in review_schemas.items()}}
    return document_id, columns, cells, review_schemas, revisions, values


def _objects(db):
    columns, _ = _schema(db, OBJECTS)
    if "object" not in columns:
        return {}
    result = {}
    for row_id, raw_cells in db.execute("select row_id,cells from project_register_rows where register_id=? order by position", (OBJECTS,)):
        cells = json.loads(raw_cells)
        name = cells[columns["object"]]
        if name:
            result[row_id] = {"id": row_id, "name": name, "stage": cells[columns["stage"]] if "stage" in columns else None}
    return result


class FileClassification:
    def __init__(self, workspace, project_id):
        self.db_path = ProjectRegisters(workspace, project_id).db_path

    def read(self, register, row_id):
        with connection(self.db_path, readonly=True) as db:
            db.execute("begin")
            document_id, columns, _, _, revisions, values = _entry(db, register, row_id)
            options = {}
            for key in ("stage", "discipline", "document_kind"):
                path = f"$[{columns[key]}]"
                options[key] = sorted({row[0].strip() for row in db.execute(
                    "select distinct json_extract(cells,?) from project_register_rows where register_id=?",
                    (path, DOCUMENTS)) if isinstance(row[0], str) and row[0].strip()}, key=str.casefold)
            if db.execute("select 1 from sqlite_master where name='file_classification_history'").fetchone():
                history = [{"changed_at": row[0], "reason": row[1], "before": json.loads(row[2]), "after": json.loads(row[3])}
                           for row in db.execute("select changed_at,reason,before_values,after_values from file_classification_history "
                                                 "where document_id=? order by id desc limit 10", (document_id,))]
            else:
                history = []
            return {"file": values, "revision": revisions, "options": options, "objects": list(_objects(db).values()), "history": history}

    def update(self, register, row_id, revision, changes, reason):
        if not isinstance(changes, dict) or not changes or changes.keys() - set(EDITABLE):
            raise ValueError("Выберите поля классификации для изменения")
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500:
            raise ValueError("Укажите основание правки длиной до 500 символов")
        reason = reason.strip()
        checked = {}
        for key in ("stage", "discipline", "document_kind"):
            if key not in changes:
                continue
            value = changes[key]
            if value is not None and (not isinstance(value, str) or len(value) > 160):
                raise ValueError("Значение поля должно быть строкой до 160 символов")
            checked[key] = (value or "").strip() or None
        if "object_ids" in changes:
            ids = changes["object_ids"]
            if (not isinstance(ids, list) or len(ids) > 500
                    or not all(isinstance(item, str) and item for item in ids) or len(set(ids)) != len(ids)):
                raise ValueError("Выберите объекты из реестра без повторов")
            checked["object_ids"] = sorted(ids)

        with connection(self.db_path) as db:
            db.executescript(LINK_SCHEMA + HISTORY)
            db.execute("begin immediate")
            document_id, columns, cells, review_schemas, revisions, old = _entry(db, register, row_id)
            if revision != revisions:
                raise ClassificationConflict("Реестр изменился. Откройте карточку заново и проверьте значения")
            values = {key: value for key, value in checked.items() if old[key] != value}
            object_ids = values.pop("object_ids", None)
            if checked.get("object_ids") == [] and old["object"] and not old["object_ids"]:
                object_ids = []
            if object_ids is not None:
                catalog = _objects(db)
                if set(object_ids) - catalog.keys():
                    raise ValueError("Один из объектов отсутствует в реестре")
                values["object"] = " / ".join(catalog[key]["name"] for key in object_ids) or None
                values["object_id"] = object_ids[0] if len(object_ids) == 1 else None
            if not values:
                return {"changed": False, "row_id": document_id}

            timestamp = now()
            old["scope_basis"] = cells[columns["scope_basis"]] if "scope_basis" in columns else None
            scope_changed = bool(values.keys() & {"stage", "discipline", "object"})
            archive_values = {**values, "scope_basis": reason} if scope_changed else values
            self._write(db, DOCUMENTS, document_id, cells, columns, archive_values)
            self._bump(db, DOCUMENTS, timestamp)
            for review, (review_columns, _) in review_schemas.items():
                path = f"$[{review_columns['file_id']}]"
                rows = db.execute("select row_id,cells from project_register_rows where register_id=? and json_extract(cells,?)=?",
                                  (review, path, document_id)).fetchall()
                review_values = {**values, "review": "Уточнено вручную", "basis": reason} if scope_changed else values
                for review_id, raw_cells in rows:
                    self._write(db, review, review_id, json.loads(raw_cells), review_columns, review_values)
                if rows:
                    self._bump(db, review, timestamp)
            if object_ids is not None:
                db.execute("delete from project_register_links where left_register=? and left_row=? and right_register=?",
                           (DOCUMENTS, document_id, OBJECTS))
                db.executemany("insert into project_register_links values (?,?,?,?,?)",
                               [(DOCUMENTS, document_id, OBJECTS, key, reason) for key in object_ids])
            updated = {**old, **{key: value for key, value in archive_values.items() if key != "object_id"}}
            if object_ids is not None:
                updated["object_ids"] = object_ids
            db.execute("insert into file_classification_history(document_id,changed_at,reason,before_values,after_values) values (?,?,?,?,?)",
                       (document_id, timestamp, reason, encode(old), encode(updated)))
            return {"changed": True, "row_id": document_id}

    @staticmethod
    def _write(db, register, row_id, cells, columns, values):
        for key, value in values.items():
            if key in columns:
                cells[columns[key]] = value
        db.execute("update project_register_rows set cells=? where register_id=? and row_id=?", (encode(cells), register, row_id))

    @staticmethod
    def _bump(db, register, timestamp):
        db.execute("update project_registers set revision=revision+1,updated_at=? where id=?", (timestamp, register))
