"""Read the project timeline in one snapshot, without copying files or logging views."""
import json
import re
from collections import defaultdict

from .core import connection


_FIELDS = {
    "correspondence": ("date", "subject", "direction", "sender", "recipient", "counterparty",
                       "number", "summary", "object_id"),
    "documents": ("date", "file", "designation", "issuer", "issuer_id", "sent_by",
                  "document_kind", "object_id"),
    "project-comments": ("date", "name", "review", "scope", "action", "result", "object_id"),
    "objects": ("object", "position"),
}
_TASK_FIELDS = ("name", "owner", "status", "due", "next_action", "agenda", "topic")


def _records(db, key):
    meta = db.execute("select fields from project_registers where id=?", (key,)).fetchone()
    if not meta:
        return
    indexes = {field["id"]: i for i, field in enumerate(json.loads(meta[0]))}
    if key != "objects" and "date" not in indexes:
        return
    for row in db.execute("""select row_id,cells,sources from project_register_rows
                             where register_id=? order by position""", (key,)):
        cells = json.loads(row["cells"])
        if key != "objects" and not cells[indexes["date"]]:
            continue
        entry = {k: cells[indexes[k]] for k in _FIELDS[key] if k in indexes and cells[indexes[k]]}
        entry["id"] = row["row_id"]
        # A mailbox stamp is different from the date printed on the document.
        if key == "correspondence" and "notes" in indexes:
            clock = re.match(r"^(\d\d:\d\d:\d\d)\s+мск\b", str(cells[indexes["notes"]]), re.I)
            if clock:
                entry["clock"] = clock[1]
        if key in ("correspondence", "documents"):
            for source in json.loads(row["sources"]):
                note = str(source.get("note", ""))
                stamp = re.search(r"\b(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)\b", note)
                if stamp and "outlook" in note.lower() and stamp[1] == entry["date"]:
                    entry["clock"] = stamp[2]
                    break
        yield entry


def timeline(workspace, project_id):
    workspace.project(project_id)
    data = {"timeline": {}, "tasks": [], "notes": []}
    with connection(workspace.db_path(project_id), readonly=True) as db:
        db.execute("begin")
        tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
        related = defaultdict(list)
        if "project_register_links" in tables:
            for reg, row, obj in db.execute("""
                    select left_register,left_row,right_row from project_register_links where right_register='objects'
                    union select right_register,right_row,left_row from project_register_links where left_register='objects'"""):
                related[reg, row].append(obj)
        if "project_registers" in tables:
            for key in _FIELDS:
                entries = data["timeline"][key] = list(_records(db, key))
                for entry in entries:
                    objects = related.get((key, entry["id"]))
                    if objects:
                        entry["objects"] = objects
        if "meeting_proposals" in tables:
            for row in db.execute("""select task_id,decided_at,payload from meeting_proposals
                                     where state='accepted' and decided_at is not null
                                     order by decided_at desc, rowid desc"""):
                change = json.loads(row["payload"])
                task = dict(task_id=row["task_id"], decided_at=row["decided_at"],
                            decided_by=change.get("decided_by"), objects=related["meeting-actions", row["task_id"]])
                for key in ("before", "after"):
                    fields = change.get(key) or {}
                    task[key] = {k: fields[k] for k in _TASK_FIELDS if k in fields}
                data["tasks"].append(task)
        if "project_notes" in tables:
            data["notes"] = [dict(r) for r in db.execute(
                "select id,stamp,actor,body from project_notes order by id desc limit 100")]
    return data
