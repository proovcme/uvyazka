"""Meeting sources, proposed changes and confirmed project tasks in one database."""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import PurePosixPath
from uuid import uuid4

from .core import connection, encode, now
from .project_registers import LINK_SCHEMA, SCHEMA, upsert_register_row
from .readers import SUPPORTED

TASKS = "meeting-actions"
PROTOCOLS = "protocols"
MATERIAL_KINDS = {"Протокол", "Расшифровка", "Телемост", "Teams"}
STATES = {"open": "В работе", "waiting": "Ждём ответ", "review": "На проверке",
          "paused": "На паузе", "agreed": "Согласовано", "done": "Выполнено"}
TASK_FIELDS = dict(name="Поручение", topic="Тема", owner="Ответственный", due="Срок",
                   status="Статус", next_action="Следующее действие", agenda="К совещанию")
PROTOCOL_FIELDS = dict(file="Файл", date="Дата", topic="Тема", kind="Вид")

WORK_SCHEMA = """
create table if not exists meeting_proposals(
 id text primary key, task_id text not null, state text not null,
 payload text not null, created_at text not null, decided_at text);
create index if not exists meeting_proposals_task on meeting_proposals(task_id,state);
"""


class MeetingConflict(ValueError):
    pass


def _fields(labels):
    return [{"id": key, "label": value} for key, value in labels.items()]


def _present(db, table):
    return db.execute("select 1 from sqlite_master where name=?", (table,)).fetchone() is not None


def _raw_source(anchor):
    if not anchor:
        return None
    if "communications" in anchor:
        return {"communications": anchor["communications"]}
    return {key: anchor[key] for key in ("doc_id", "sha256", "block", "protocol_id")}


def _register(db, key, title, labels):
    db.execute("insert or ignore into project_registers values (?,?,?,?,0,?,0)",
               (key, title, encode(_fields(labels)), "[]", now()))
    fields = db.execute("select fields from project_registers where id=?", (key,)).fetchone()[0]
    return [field["id"] for field in json.loads(fields)]


def _put(db, register, row_id, cells, sources):
    path = sources[0]["path"] if sources else None
    upsert_register_row(db, register, row_id, cells, path, sources)


def save_confirmed_task(db, task_id, values, sources):
    _register(db, TASKS, "Дела по совещаниям", TASK_FIELDS)
    cells = [STATES[values[field]] if field == "status" else values[field] for field in TASK_FIELDS]
    _put(db, TASKS, task_id, cells, sources)


def _task(row):
    data = dict(zip(TASK_FIELDS, json.loads(row["cells"])))
    data["status"] = next((key for key, label in STATES.items() if label == data["status"]), data["status"])
    data.update(id=row["row_id"], sources=json.loads(row["sources"]))
    data["version"] = hashlib.sha256(encode(data).encode()).hexdigest()
    return data


def _clean_date(value):
    if not value:
        return ""
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Укажите дату в формате ГГГГ-ММ-ДД.")
    return value


def _task_values(task):
    if not isinstance(task, dict) or set(task) - TASK_FIELDS.keys():
        raise ValueError("Некорректные поля поручения.")
    values = {}
    for key in ("name", "owner", "topic", "next_action"):
        value = task.get(key, "")
        if not isinstance(value, str) or len(value) > (4000 if key == "next_action" else 300):
            raise ValueError("Текст поручения слишком длинный или некорректный.")
        values[key] = value.strip()
    values.update(due=_clean_date(task.get("due")), status=task.get("status", "open"), agenda=task.get("agenda", False))
    if (not values["name"] or not isinstance(values["status"], str)
            or values["status"] not in STATES or type(values["agenda"]) is not bool):
        raise ValueError("Укажите поручение и корректный статус.")
    return values


class MeetingWork:
    def __init__(self, workspace, project_id):
        self.workspace = workspace
        self.project_id = project_id
        self.db_path = workspace.db_path(project_id)

    def _init(self, db):
        db.executescript(SCHEMA + LINK_SCHEMA + WORK_SCHEMA)
        db.execute("begin immediate")

    def _get_task(self, db, task_id):
        row = db.execute("select * from project_register_rows where register_id=? and row_id=?",
                         (TASKS, task_id)).fetchone()
        return _task(row) if row else None

    def view(self):
        with connection(self.db_path, readonly=True) as db:
            db.execute("begin")
            if not _present(db, "project_registers"):
                return {"tasks": [], "proposals": [], "protocol_count": 0}
            protocol = db.execute("select row_count from project_registers where id=?", (PROTOCOLS,)).fetchone()
            tasks = [_task(row) for row in db.execute(
                "select * from project_register_rows where register_id=? order by position", (TASKS,)
            )]
            proposals = [dict(json.loads(row["payload"]), id=row["id"], created_at=row["created_at"])
                         for row in db.execute("select * from meeting_proposals where state='pending' order by created_at")
                         ] if _present(db, "meeting_proposals") else []
            return {"tasks": tasks, "proposals": proposals, "protocol_count": protocol[0] if protocol else 0}

    def history(self, task_id):
        with connection(self.db_path, readonly=True) as db:
            if not _present(db, "meeting_proposals"):
                return []
            return [dict(json.loads(row["payload"]), id=row["id"], decided_at=row["decided_at"])
                    for row in db.execute("select * from meeting_proposals where task_id=? and state='accepted' order by decided_at desc", (task_id,))]

    def _document(self, doc_id, sha256, *, db=None):
        doc, _ = self.workspace.source_record(self.project_id, doc_id, _db=db)
        if not sha256 or doc["sha256"] != sha256 or self.workspace.source_state(
            self.project_id, doc_id, full_hash=True, _db=db
        )["status"] != "content_hash_matches":
            raise MeetingConflict("Файл изменился или недоступен. Обновите источник перед продолжением.")
        return doc

    def register_source(self, doc_id, sha256, topic="", meeting_date="", kind="Протокол"):
        meeting_date = _clean_date(meeting_date)
        if not isinstance(topic, str) or len(topic) > 250 or kind not in MATERIAL_KINDS:
            raise ValueError("Уточните тему и вид материала совещания.")
        with connection(self.db_path) as db:
            self._init(db)
            doc = self._document(doc_id, sha256, db=db)
            if doc["extension"] not in SUPPORTED:
                raise ValueError("Выберите протокол или текст расшифровки.")
            if doc["extension"] in {".srt", ".vtt"} and doc["index_status"] != "text_indexed":
                raise ValueError("Субтитры не прочитаны. Проверьте кодировку UTF-8 и интервалы.")
            keys = _register(db, PROTOCOLS, "Протоколы", PROTOCOL_FIELDS)
            for entry in db.execute("select row_id,source_path,sources from project_register_rows where register_id=?", (PROTOCOLS,)):
                if any(source.get("sha256") == sha256 and (kind not in {"Телемост", "Teams"} or
                       source.get("path") == doc["relative_path"]) for source in json.loads(entry["sources"])):
                    return {"id": entry["row_id"], "doc_id": doc_id, "sha256": sha256, "reused": True}
            path = doc["relative_path"]
            row_id = "meeting-" + doc_id + "-" + sha256[:12]
            values = dict(file=PurePosixPath(path).name, topic=topic.strip(), date=meeting_date, kind=kind,
                          availability="В проекте", original=path)
            _put(db, PROTOCOLS, row_id, [values.get(key) for key in keys],
                 [{"path": path, "sha256": sha256, "format": doc["extension"].lstrip(".").upper()}])
            return {"id": row_id, "doc_id": doc_id, "sha256": sha256, "reused": False}

    def _source(self, db, source):
        if source is None:
            return None
        if isinstance(source, dict) and set(source) == {"communications"}:
            from .lifecycle_sources import resolve_source
            links = source["communications"]
            if not isinstance(links, list) or not 1 <= len(links) <= 12:
                raise ValueError("Укажите до 12 фрагментов источников")
            items = []
            for ref in links:
                try:
                    item = resolve_source(self.workspace, self.project_id, db, ref)
                except (ValueError, OSError) as exc:
                    raise MeetingConflict("Сначала перепроверьте источник поручения") from exc
                items.append(dict(path=item["path"], channel=item["channel"], register=ref["register_id"],
                                  record=ref["row_id"], doc_id=ref["doc_id"], sha256=ref["sha256"],
                                  parser=ref["parser_revision"], block=ref["block"],
                                  locator=dict(start=item["start"], line=item["line"])))
            return dict(communications=links, items=items)
        if not isinstance(source, dict) or set(source) != {"doc_id", "sha256", "block", "protocol_id"}:
            raise ValueError("Укажите протокол, версию файла и номер блока источника.")
        if type(source["block"]) is not int or source["block"] < 1:
            raise ValueError("Укажите номер блока источника.")
        doc = self._document(source["doc_id"], source["sha256"], db=db)
        row = db.execute("select sources from project_register_rows where register_id=? and row_id=?",
                         (PROTOCOLS, source["protocol_id"])).fetchone()
        if row is None or not any(item.get("sha256") == source["sha256"] for item in json.loads(row[0])):
            raise ValueError("Добавьте материал в реестр «Протоколы» перед разбором.")
        block = db.execute("select locator from pages where doc_id=? and sha256=? and parser_revision=? and page_number=?",
                           (doc["doc_id"], doc["sha256"], doc["parser_revision"], source["block"])
                           ).fetchone()
        if block is None:
            raise MeetingConflict("Указанный блок источника недоступен. Обновите протокол.")
        return dict(source, path=doc["relative_path"], parser=doc["parser_revision"], locator=json.loads(block[0]))

    def propose(self, task, task_id=None, source=None, reason="", origin="assistant", request_id=None, task_version=None, *, actor=None):
        values = _task_values(task)
        if not isinstance(reason, str) or len(reason) > 2000 or origin not in {"assistant", "human", "protocol"}:
            raise ValueError("Укажите основание изменения длиной до 2 000 символов.")
        if source is not None and (not isinstance(source, dict) or set(source) not in
                                   ({"communications"}, {"doc_id", "sha256", "block", "protocol_id"})):
            raise ValueError("Укажите протокол, версию файла и номер блока источника.")
        proposal_id = request_id or uuid4().hex
        self.workspace.valid_id(proposal_id)
        new_id = "act-" + proposal_id
        with connection(self.db_path) as db:
            self._init(db)
            existing = db.execute("select state,payload from meeting_proposals where id=?", (proposal_id,)).fetchone()
            if existing:
                prior = json.loads(existing["payload"])
                prior_source = _raw_source(prior["source"])
                proposed = prior.get("suggested", prior["after"])
                if (values != proposed or prior["task_id"] != (task_id or new_id) or reason != prior["reason"]
                        or origin != prior["origin"] or source != prior_source):
                    raise MeetingConflict("Этот запрос уже сохранён с другими данными.")
                return {"id": proposal_id, "task_id": prior["task_id"], "state": existing["state"]}
            before = self._get_task(db, task_id) if task_id else None
            if task_id and before is None:
                raise ValueError("Поручение не найдено.")
            if task_version is not None and (not before or task_version != before["version"]):
                raise MeetingConflict("Поручение изменилось. Откройте свежую карточку.")
            anchor = self._source(db, source)
            if origin != "human" and anchor is None:
                raise ValueError("Для предложения по протоколу требуется ссылка на исходный пункт.")
            payload = dict(task_id=task_id or new_id, before=before, after=values, source=anchor,
                           reason=reason, origin=origin)
            if actor:
                payload["proposed_by"] = actor
            db.execute("insert into meeting_proposals values(?,?, 'pending',?,?,null)",
                       (proposal_id, payload["task_id"], encode(payload), now()))
            return {"id": proposal_id, "task_id": payload["task_id"], "state": "pending"}

    def decide(self, proposal_id, decision, task=None, *, actor=None, account=None):
        if decision not in {"accepted", "dismissed"}:
            raise ValueError("Выберите подтверждение или отклонение.")
        edited = _task_values(task) if task is not None and decision == "accepted" else None
        with connection(self.db_path) as db:
            self._init(db)
            row = db.execute("select * from meeting_proposals where id=?", (proposal_id,)).fetchone()
            if row is None:
                raise ValueError("Предложение не найдено.")
            payload = json.loads(row["payload"])
            if row["state"] == decision:
                if edited is not None and edited != payload["after"]:
                    raise MeetingConflict("Предложение уже подтверждено с другими данными.")
                return {"id": proposal_id, "task_id": row["task_id"], "state": decision}
            if row["state"] != "pending":
                raise MeetingConflict("Решение по предложению уже принято.")
            if decision == "accepted":
                if edited is not None and edited != payload["after"]:
                    payload["suggested"] = payload["after"]
                    payload["after"] = edited
                before = payload["before"]
                current = self._get_task(db, row["task_id"])
                if current != before:
                    raise MeetingConflict("Поручение изменилось после подготовки предложения. Сверьте его с текущей карточкой.")
                anchor = payload["source"]
                sources = before["sources"][:] if before else []
                if anchor:
                    raw = _raw_source(anchor)
                    fresh = self._source(db, raw)
                    if fresh != anchor:
                        raise MeetingConflict("Разметка источника изменилась. Подготовьте предложение по новой версии.")
                for anchor in (anchor.get("items", [anchor]) if anchor else []):
                    loc = anchor["locator"]
                    file_ref = {"path": anchor["path"], "sha256": anchor["sha256"],
                                "note": f"Блок {anchor['block']}"}
                    if anchor.get("channel"):
                        address = loc.get("start") or (f"строка {loc['line']}" if loc.get("line") else "")
                        file_ref["note"] = anchor["channel"] + " · " + (address or file_ref["note"])
                    file_ref.update({key: loc[key] for key in ("sheet", "row") if key in loc})
                    if "pdf_page" in loc:
                        file_ref["page"] = loc["pdf_page"]
                    sources = [file_ref, *(source for source in sources if source != file_ref)][:20]
                    db.execute("insert into project_register_links values(?,?,?,?,?) on conflict do nothing",
                               (TASKS, row["task_id"], anchor.get("register", PROTOCOLS),
                                anchor.get("record") or anchor["protocol_id"], file_ref["note"]))
                save_confirmed_task(db, row["task_id"], payload["after"], sources)
            if actor:
                payload["decided_by"] = actor
            if account:
                payload["decision_account"] = account
            db.execute("update meeting_proposals set state=?,payload=?,decided_at=? where id=?",
                       (decision, encode(payload), now(), proposal_id))
            return {"id": proposal_id, "task_id": row["task_id"], "state": decision}
