"""Literal suggestions for protocols with explicit spreadsheet task columns."""
from collections import Counter
from datetime import date
import hashlib
import json
import re

from .core import connection


def _column(cell):
    return cell["cell"].rstrip("0123456789")


def _text(value):
    return " ".join(value.casefold().split())


def _deadline(value):
    matches = re.findall(r"\b\d{2}\.\d{2}\.\d{4}\b|\b\d{4}-\d{2}-\d{2}\b", value)
    if not matches:
        return ""
    latest = matches[-1]
    if "." in latest:
        latest = "-".join(reversed(latest.split(".")))
    try:
        return date.fromisoformat(latest).isoformat()
    except ValueError:
        return ""


def _literal_rows(blocks, topic):
    aliases = {"поручение": "name", "задача": "name", "наименование": "name",
               "ответственный": "owner", "срок": "due", "№cor": "topic", "тема": "topic",
               "статус": "status", "согласован всеми сторонами": "approval", "комментарии": "comment",
               "комментарий": "comment", "следующее действие": "comment"}
    sheet, columns = None, {}
    for block, raw in blocks:
        locator = json.loads(raw)
        if locator.get("kind") != "excel_row":
            continue
        if locator["sheet"] != sheet:
            sheet, columns = locator["sheet"], {}
        cells = {_column(cell): cell["value"] for cell in locator["cells"] if "formula" not in cell}
        header = {aliases[_text(value)]: key for key, value in cells.items() if _text(value) in aliases}
        if {"name", "owner", "due"} <= header.keys():
            columns = header
            continue
        values = {key: cells.get(col, "").strip() for key, col in columns.items()}
        if not values.get("name") or not (values.get("owner") or values.get("due")):
            continue
        status = {"выполнено": "done", "на паузе": "paused", "ждём ответ": "waiting",
                  "на проверке": "review", "согласовано": "agreed"}.get(_text(values.get("status", "")))
        if status is None:
            status = {"да": "agreed", "выполнено": "done"}.get(_text(values.get("approval", "")), "open")
            if status == "open" and _text(values["due"]) == "пауза":
                status = "paused"
        task = {"name": values["name"], "owner": values["owner"], "due": _deadline(values["due"]),
                "status": status, "topic": values.get("topic") or topic,
                "next_action": values.get("comment", ""), "agenda": False}
        yield block, task


def propose_literal_tasks(work, protocol, topic=""):
    doc_id, sha = protocol["doc_id"], protocol["sha256"]
    with connection(work.db_path, readonly=True) as db:
        blocks = db.execute("""select p.page_number,p.locator from pages p join documents d using(doc_id,sha256,parser_revision)
                               where d.doc_id=? and d.sha256=? and d.extension in ('.xls','.xlsx','.xlsm')
                               order by p.page_number limit 4001""", (doc_id, sha)).fetchall()
        processed = {row[0] for row in db.execute("select id from meeting_proposals where state in ('accepted','dismissed','pending')")}
    literal = list(_literal_rows(blocks[:4000], topic))
    state = work.view()

    def key(task):
        topic = _text(task["topic"])
        code = re.fullmatch(r"cor\s*(\d+(?:(?:\.|\s*[-–]\s*)\d+)*)", topic)
        return ("cor", re.sub(r"\s+", "", code[1]).replace("–", "-")) if code else (_text(task["name"]), topic)

    count = Counter(key(task) for _, task in literal)
    active = {}
    for task in state["tasks"]:
        active.setdefault(key(task), []).append(task)
    pending = {key(proposal["after"]) for proposal in state["proposals"]}
    created = skipped = unchanged = 0
    for block, task in literal[:120]:
        identity = key(task)
        request = hashlib.sha256(f"{protocol['id']}/{sha}/{block}".encode()).hexdigest()
        if request in processed:
            unchanged += 1
            continue
        previous = active.get(identity, [])
        if count[identity] > 1 or len(previous) > 1 or identity in pending:
            skipped += 1
            continue
        if any(len(task[field]) > cap for field, cap in (("name", 300), ("owner", 300), ("topic", 300), ("next_action", 4000))):
            skipped += 1
            continue
        current = previous[0] if previous else None
        reason = "Поля перенесены из строки протокола. Подтвердите формулировку и статус."
        if current:
            task["agenda"] = current["agenda"]
            if all(task[field] == current[field] for field in task):
                unchanged += 1
                continue
        result = work.propose(task, current["id"] if current else None,
                              dict(doc_id=doc_id, sha256=sha, block=block, protocol_id=protocol["id"]),
                              reason, "protocol", request, task_version=current["version"] if current else None)
        created += result["state"] == "pending"
    return dict(proposed=created, skipped=skipped, unchanged=unchanged,
                partial=len(blocks) > 4000 or len(literal) > 120, rows=len(literal))
