"""Private, read-only Outlook polling. No publishing or task creation."""

import argparse
import datetime as dt
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sqlite3
import time

from .core import Workspace
from .outlook_mail import OutlookMail, normalize_text


def key(mail):
    identity = mail.get("message_id") or mail["reference"]
    return hashlib.sha256((mail["direction"] + "|" + identity).encode()).hexdigest()


def classify(message):
    body = re.split(
        r"(?im)^(?:от:|from:|_{5,}|-{3,}\s*original message)", message["body"]
    )[0]
    lines = [
        re.sub(r"\s+", " ", x).strip() for x in re.split(r"[\n\r]+|(?<=[.!?])\s+", body)
    ]
    action = re.compile(
        r"прошу|просим|необходимо|требуется|нужно|поруча|направьте|предоставьте|согласуйте|до\s+\d{1,2}[./]",
        re.I,
    )
    cue = next(
        (
            x
            for x in lines
            if action.search(x)
            and not re.search(r"https?://|пароль|код входа", x, re.I)
        ),
        "",
    )
    files = [
        a["name"]
        for a in message.get("attachments", [])
        if not a.get("hidden")
        and re.search(
            r"\.(?:docx?|xlsx?|pdf|zip|dwg|rvt|ifc|pptx?|msg)$",
            a.get("name") or "",
            re.I,
        )
    ]
    protocol = "протокол" in normalize_text(" ".join([message["subject"], *files]))
    label = (
        "Проверить протокол"
        if protocol
        else "Возможное поручение"
        if cue
        else "Проверить ответ"
        if message["subject"].lower().startswith(("re:", "ответ:"))
        else "Переписка"
    )
    return label, cue[:420], files


class MailInbox:
    def __init__(self, workspace, project, folder=None):
        workspace.project(project)
        self.project = project
        self.folder = (
            folder
            or Path(os.environ["LOCALAPPDATA"])
            / "Uvyazka"
            / "mail"
            / hashlib.sha256(
                str(workspace.home.resolve()).lower().encode()
            ).hexdigest()[:12]
            / project
        )
        self.folder.mkdir(parents=True, exist_ok=True)
        self.db = self.folder / "queue.sqlite3"

    def connect(self):
        db = sqlite3.connect(self.db, timeout=15)
        db.executescript("""CREATE TABLE IF NOT EXISTS queue(
        id TEXT PRIMARY KEY,stamp TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS checks(stamp TEXT PRIMARY KEY,ok INTEGER,detail TEXT);""")
        return db

    def scan(self, outlook, mailbox, terms, now=None):
        now = now or dt.datetime.now().astimezone()
        db = self.connect()
        try:
            last = db.execute("SELECT max(stamp) FROM checks WHERE ok=1").fetchone()[0]
            start = dt.datetime.fromisoformat(last) if last else now
            first = (start - dt.timedelta(hours=2)).date().isoformat()
            hits = {}
            for term in terms:
                offset = 0
                while offset is not None:
                    result = outlook.search(
                        self.project,
                        mailbox=mailbox,
                        project_terms=[term],
                        folder_scope="inbox_sent",
                        from_date=first,
                        to_date=now.date().isoformat(),
                        limit=100,
                        offset=offset,
                        backend="profile",
                        include_body=True,
                    )
                    if (
                        not result["complete"]
                        or result["errors"]
                        or not result["mailboxes"]
                    ):
                        raise RuntimeError(
                            "Неполная проверка Outlook. Будет повторена."
                        )
                    for m in result["messages"]:
                        hits[key(m)] = m
                    offset = result["next_offset"]
            added = 0
            for uid, m in hits.items():
                if db.execute("SELECT 1 FROM queue WHERE id=?", (uid,)).fetchone():
                    continue
                msg = outlook.read(m["reference"], max_chars=12000)
                label, cue, files = classify(msg)
                row = dict(
                    id=uid,
                    date=m["date"],
                    direction=m["direction"],
                    subject=m["subject"],
                    sender=m["sender"],
                    reference=m["reference"],
                    category=label,
                    excerpt=cue,
                    files=files,
                    truncated=bool(msg.get("next_offset")),
                )
                with db:
                    added += db.execute(
                        "INSERT OR IGNORE INTO queue VALUES(?,?,?)",
                        (uid, m["date"], json.dumps(row, ensure_ascii=False)),
                    ).rowcount
            status = dict(found=len(hits), added=added, since=first)
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO checks VALUES(?,1,?)",
                    (now.isoformat(), json.dumps(status)),
                )
            return status
        except Exception as exc:
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO checks VALUES(?,0,?)",
                    (now.isoformat(), type(exc).__name__),
                )
            raise
        finally:
            db.close()
            self.render()

    def report(self, limit=50, offset=0):
        if not (1 <= limit <= 200 and offset >= 0):
            raise ValueError("Invalid page")
        db = self.connect()
        try:
            last = db.execute(
                "SELECT stamp,ok,detail FROM checks ORDER BY stamp DESC LIMIT 1"
            ).fetchone()
            rows = db.execute(
                "SELECT payload FROM queue ORDER BY stamp DESC,id LIMIT ? OFFSET ?",
                (limit, offset),
            )
            return dict(
                project_id=self.project,
                last=last,
                total=db.execute("SELECT count(*) FROM queue").fetchone()[0],
                messages=[json.loads(r[0]) for r in rows],
            )
        finally:
            db.close()

    def render(self):
        report = self.report(200)
        stamp, ok, _ = report["last"] or ("", 0, "")
        esc = html.escape
        cards = []
        for m in report["messages"]:
            cards.append(
                "<article><small>"
                + esc(m["date"][:16].replace("T", " "))
                + " · "
                + ("Исходящее" if m["direction"] == "out" else "Входящее")
                + " · "
                + esc(m["sender"])
                + " · № "
                + m["id"][:8]
                + "</small><h2>"
                + esc(m["subject"])
                + "</h2><b>"
                + esc(m["category"])
                + "</b>"
                + ("<p>" + esc(m["excerpt"]) + "</p>" if m["excerpt"] else "")
                + (
                    "<p>Вложения · " + esc(", ".join(m["files"])) + "</p>"
                    if m["files"]
                    else ""
                )
                + "</article>"
            )
        page = """<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Увязка · Разбор почты</title><style>body{font:16px/1.5 Segoe UI,sans-serif;background:#f4f7f9;color:#16283a;margin:36px auto;padding:0 20px;max-width:860px}article{padding:18px 22px;background:white;border-left:3px solid #19766f;margin:14px 0;overflow-wrap:anywhere}h2{font-size:18px;margin:6px 0}b{color:#176760;font-size:14px}small{color:#53677a}p{margin:8px 0}</style>"""
        page += (
            "<h1>Почта проекта · "
            + esc(self.project)
            + "</h1><p>"
            + ("Проверено" if ok else "Проверка не завершена")
            + " · "
            + esc(stamp[:19].replace("T", " "))
            + "</p>"
        )
        page += f"<p>Показано {len(cards)} из {report['total']}. Это подборка для проверки. Задачи в To Do не публикуются. Для поручения подтвердите номер письма, задачу и исполнителя в чате. Обновите страницу для нового среза.</p>"
        tmp = self.folder / "index.tmp"
        tmp.write_text(page + "".join(cards) + "</html>", encoding="utf8")
        tmp.replace(self.folder / "index.html")


def main():
    parser = argparse.ArgumentParser()
    for arg in ("home", "project", "mailbox"):
        parser.add_argument("--" + arg, required=True)
    parser.add_argument("--term", action="append", required=True)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    w = Workspace(args.home)
    inbox = MailInbox(w, args.project)
    import msvcrt

    with (inbox.folder / "watch.lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return
        while True:
            started = time.monotonic()
            for attempt in range(3):
                try:
                    result = inbox.scan(OutlookMail(w), args.mailbox, args.term)
                    if args.once:
                        print(result)
                    break
                except Exception:
                    if args.once:
                        raise
                    if attempt < 2:
                        time.sleep(15 * (attempt + 1))
            if args.once:
                return
            time.sleep(max(5, 300 - (time.monotonic() - started)))


if __name__ == "__main__":
    main()
