"""Preview and atomically apply partial changes to shared project records."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import re

from .core import connection, encode, now
from .meeting_work import TASKS, TASK_FIELDS, WORK_SCHEMA, _task, _task_values, save_confirmed_task
from .project_registers import LINK_SCHEMA, SCHEMA, upsert_register_row, validate_register_row


class BatchConflict(ValueError):
    pass


def _digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def _delta(before, after):
    return {key: {"before": before.get(key), "after": value} for key, value in after.items()
            if encode(before.get(key)) != encode(value)}


def _action(exists, changed):
    if not exists:
        return "create"
    return "update" if changed else "unchanged"


def _check_keys(item, required, optional=()):
    if not isinstance(item, dict) or not set(required) <= item.keys() <= set(required) | set(optional):
        raise ValueError("Некорректные поля пакетной записи.")


def _record_name(values, row_id):
    return next((values[k] for k in ("name", "subject", "package", "object", "file", "title")
                 if isinstance(values.get(k), str) and values[k].strip()), row_id)


class ProjectBatch:
    def __init__(self, workspace, project_id):
        self.workspace = workspace
        self.project_id = project_id
        self.db_path = workspace.db_path(project_id)

    def _plan(self, db, changes):
        _check_keys(changes, ("reason",), ("rows", "tasks", "links"))
        reason = changes["reason"]
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
            raise ValueError("Укажите основание пакета длиной до 2 000 символов.")
        kinds = ("rows", "tasks", "links")
        items = [changes.get(kind, []) for kind in kinds]
        if (any(not isinstance(group, list) for group in items)
                or not 1 <= sum(map(len, items)) <= 200 or len(encode(changes)) > 250000):
            raise ValueError("Пакет должен содержать от 1 до 200 записей и связей, до 250 000 символов.")

        tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
        fields, originals, old_links = {}, {}, {}
        staged = {}
        preview = {kind: [] for kind in kinds}
        writes = {kind: [] for kind in kinds}

        def register_fields(register_id):
            if register_id not in fields:
                row = db.execute("select fields from project_registers where id=?", (register_id,)).fetchone() \
                    if "project_registers" in tables else None
                fields[register_id] = json.loads(row[0]) if row else None
            schema = fields[register_id]
            if schema is None and register_id != TASKS:
                raise ValueError(f"Реестр {register_id} не найден.")
            return {field["id"]: field["label"] for field in schema} if schema is not None else TASK_FIELDS

        def row_key(register_id, row_id):
            if not isinstance(register_id, str):
                raise ValueError("Укажите идентификатор реестра.")
            self.workspace.valid_id(register_id)
            if not isinstance(row_id, str) or not row_id.strip() or len(row_id) > 180:
                raise ValueError("Укажите устойчивый идентификатор строки.")
            return register_id, row_id

        def current(key):
            register_fields(key[0])
            if key not in originals:
                row = db.execute("select row_id,cells,source_path,sources from project_register_rows "
                                 "where register_id=? and row_id=?", key).fetchone() \
                    if "project_register_rows" in tables else None
                originals[key] = dict(row) if row else None
            return originals[key]

        def stage(key):
            if key in staged:
                raise ValueError(f"Строка {key[1]} указана в пакете дважды.")
            staged[key] = key[1]
            return current(key)

        def display_name(key):
            if key in staged:
                return staged[key]
            values = dict(zip(register_fields(key[0]), json.loads(current(key)["cells"])))
            return _record_name(values, key[1])

        for item in items[0]:
            _check_keys(item, ("register_id", "row_id", "values"), ("source_path", "sources"))
            key = row_key(item["register_id"], item["row_id"])
            if key[0] == TASKS:
                raise ValueError("Для реестра дел используйте раздел tasks.")
            labels = register_fields(key[0])
            previous = stage(key)
            values = item["values"]
            if not isinstance(values, dict) or values.keys() - labels.keys():
                raise ValueError(f"Неизвестные поля реестра {key[0]}.")
            old_values = dict(zip(labels, json.loads(previous["cells"]))) if previous else {}
            old_source = {"source_path": previous["source_path"], "sources": json.loads(previous["sources"])} \
                if previous else {"source_path": None, "sources": []}
            source = {name: item.get(name, value) for name, value in old_source.items()}
            cells = [values.get(name, old_values.get(name)) for name in labels]
            validate_register_row(key[1], cells, source["source_path"], source["sources"], len(labels))
            staged[key] = _record_name({**old_values, **values}, key[1])
            edit = [{"field": k, "label": labels[k], **v} for k, v in _delta(old_values, values).items()]
            sources = _delta(old_source, source)
            action = _action(previous is not None, edit or sources)
            preview["rows"].append({"register_id": key[0], "row_id": key[1], "action": action,
                                    "name": staged[key], "fields": edit, "source_changes": sources})
            if action != "unchanged":
                writes["rows"].append((*key, cells, source["source_path"], source["sources"]))

        for item in items[1]:
            _check_keys(item, ("task_id", "values"))
            key = row_key(TASKS, item["task_id"])
            previous = stage(key)
            if list(register_fields(TASKS)) != list(TASK_FIELDS):
                raise ValueError("Схема реестра дел отличается от поддерживаемой.")
            values = item["values"]
            if not isinstance(values, dict) or values.keys() - TASK_FIELDS.keys():
                raise ValueError("Некорректные поля поручения.")
            before = _task(previous) if previous else None
            old_values = {key: before[key] for key in TASK_FIELDS} if before else {}
            after = _task_values({**old_values, **values})
            staged[key] = after["name"]
            edit = [{"field": k, "label": TASK_FIELDS[k], **v} for k, v in _delta(old_values, after).items()]
            action = _action(before is not None, edit)
            preview["tasks"].append({"task_id": key[1], "name": after["name"], "action": action, "fields": edit})
            if action != "unchanged":
                writes["tasks"].append((key[1], before, after))

        for item in items[2]:
            _check_keys(item, ("left_register", "left_row", "right_register", "right_row", "basis"))
            left = row_key(item["left_register"], item["left_row"])
            right = row_key(item["right_register"], item["right_row"])
            basis = item["basis"]
            if left[0] == right[0] or not isinstance(basis, str) or not basis.strip() or len(basis) > 500:
                raise ValueError("Укажите записи из разных реестров и основание связи до 500 символов.")
            if not all(current(key) is not None or key in staged for key in (left, right)):
                raise ValueError("Одна из записей связи отсутствует в проекте и в пакете.")
            first, second = sorted((left, right))
            key = (*first, *second)
            if key in old_links:
                raise ValueError("Одна связь указана в пакете дважды.")
            previous = db.execute("select basis from project_register_links where left_register=? and left_row=? "
                                  "and right_register=? and right_row=?", key).fetchone() \
                if "project_register_links" in tables else None
            old_links[key] = previous[0] if previous else None
            action = _action(previous is not None, old_links[key] != basis)
            preview["links"].append({**item, "action": action, "previous_basis": old_links[key],
                                     "left_name": display_name(left), "right_name": display_name(right)})
            if action != "unchanged":
                writes["links"].append((*key, basis))

        counts = Counter(item["action"] for group in preview.values() for item in group)
        token = _digest(["project-batch-v1", self.project_id, changes, fields,
                         sorted(originals.items()), sorted(old_links.items())])
        return {"preview_token": token, "counts": {a: counts[a] for a in ("create", "update", "unchanged")},
                **preview}, writes

    def preview(self, changes):
        with connection(self.db_path, readonly=True) as db:
            db.execute("begin")
            preview, _ = self._plan(db, changes)
            return preview

    def apply(self, changes, preview_token, request_id):
        self.workspace.valid_id(request_id)
        if not isinstance(preview_token, str) or not re.fullmatch(r"[a-f0-9]{64}", preview_token):
            raise ValueError("Сначала выполните предпросмотр пакета.")
        fingerprint = _digest([changes, preview_token])
        receipt_id = "project-batch:" + request_id
        with connection(self.db_path) as db:
            db.execute("begin immediate")
            previous = db.execute("select payload_hash,result from requests where request_id=?", (receipt_id,)).fetchone()
            if previous:
                if fingerprint != previous["payload_hash"]:
                    raise BatchConflict("Идентификатор запроса уже использован для другого пакета.")
                return json.loads(previous["result"])
            try:
                preview, writes = self._plan(db, changes)
            except ValueError as error:
                raise BatchConflict(f"Пакет больше нельзя применить. Повторите предпросмотр. {error}") from error
            if preview_token != preview["preview_token"]:
                raise BatchConflict("Данные пакета или записи проекта изменились. Повторите предпросмотр.")

            for statement in (SCHEMA + LINK_SCHEMA + WORK_SCHEMA).strip().rstrip(";").split(";"):
                db.execute(statement)
            for args in writes["rows"]:
                upsert_register_row(db, *args, reason=changes["reason"])
            timestamp = now()
            for task_id, before, after in writes["tasks"]:
                save_confirmed_task(db, task_id, after, before["sources"] if before else [])
                event = dict(task_id=task_id, before=before, after=after, source=None,
                             reason=changes["reason"], origin="batch")
                db.execute("insert into meeting_proposals values (?,?,'accepted',?,?,?)",
                           (_digest([receipt_id, task_id]), task_id, encode(event), timestamp, timestamp))
            db.executemany("""insert into project_register_links values(?,?,?,?,?)
                              on conflict(left_register,left_row,right_register,right_row)
                              do update set basis=excluded.basis""", writes["links"])
            result = {"project_id": self.project_id, "request_id": request_id, "applied": True,
                      "reason": changes["reason"],
                      "counts": preview["counts"], "written": {kind: len(entries) for kind, entries in writes.items()}}
            db.execute("insert into requests values (?,?,?)", (receipt_id, fingerprint, encode(result)))
            return result
