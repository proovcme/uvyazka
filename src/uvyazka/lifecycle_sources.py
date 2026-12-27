"""Trace selected meeting statements and registered Outlook messages to a project page."""
import json
from pathlib import PurePosixPath

from .core import connection
from .document_tables import bounded, fingerprint, number
from .meeting_work import _present
from .review_work import text

CHANNELS = {"telemost": "Телемост", "teams": "Teams", "outlook": "Outlook", "meeting": "Совещание"}

SQL = """
select r.fields,b.cells,b.row_id,b.register_id,s.value as ref,
       d.doc_id,d.relative_path,d.sha256,d.parser_revision,p.page_number,p.text,p.locator
from project_register_rows b join project_registers r on r.id=b.register_id
join json_each(b.sources) s
join documents d on d.relative_path=json_extract(s.value,'$.path') and d.sha256=json_extract(s.value,'$.sha256')
join pages p on p.doc_id=d.doc_id and p.sha256=d.sha256 and p.parser_revision=d.parser_revision
where b.register_id in ('protocols','correspondence') and d.index_status='text_indexed'
and (b.register_id='protocols' or (json_extract(s.value,'$.outlook_reference') is not null
     and (d.relative_path='message.txt' or d.relative_path like '%/message.txt')
     and json_extract(s.value,'$.attachment') is null))
"""


def _item(row, query="", offset=None):
    fields = [f["id"] for f in json.loads(row["fields"])]
    data = dict(zip(fields, json.loads(row["cells"])))
    ref = json.loads(row["ref"])
    loc = json.loads(row["locator"])
    if row["register_id"] == "correspondence":
        channel = "outlook"
        title, date = ref.get("subject"), ref.get("received_at")
        speaker = ref.get("sender")
    else:
        channel = {"Телемост": "telemost", "Teams": "teams"}.get(data.get("kind"), "meeting")
        title, date = data.get("topic"), data.get("date")
        speaker = ", ".join(loc.get("speakers", []))
    title = str(title or PurePosixPath(row["relative_path"]).name)
    body = row["text"]
    start = max(0, body.casefold().find(query.casefold()) - 90) if offset is None else offset
    anchor = {k: row[k] for k in ("register_id", "row_id", "doc_id", "sha256", "parser_revision")}
    anchor.update(block=row["page_number"], channel=channel, offset=start, metadata=fingerprint([title, date, speaker, ref]))
    return dict(anchor=anchor, channel=CHANNELS[channel], title=title[:300], date=str(date or "")[:64],
                speaker=str(speaker or "")[:300], path=row["relative_path"], start=loc.get("start"),
                end=loc.get("end"), line=loc.get("line"), message_id=ref.get("message_id"),
                excerpt=body[start:start+900], truncated=len(body)>900)


def search_sources(workspace, project_id, query="", channel="", offset=0, limit=30):
    if not isinstance(query, str) or len(query)>200 or channel not in ("", *CHANNELS):
        raise ValueError("Уточните канал и строку поиска")
    number(offset, "offset", 0)
    number(limit, "limit", 1)
    if limit>60:
        raise ValueError("Не более 60 фрагментов за запрос")
    initial_offset = offset
    result = dict(project_id=project_id, items=[], next_offset=None)
    with connection(workspace.db_path(project_id), readonly=True) as db:
        if not _present(db, "project_register_rows"):
            return result
        sql = SQL
        args = []
        if channel:
            sql += " and b.register_id=?"
            args.append("correspondence" if channel=="outlook" else "protocols")
        if query:
            sql += " and (instr(casefold(p.text),?) or instr(casefold(b.cells),?) or instr(casefold(s.value),?))"
            args.extend([query.casefold()]*3)
        sql += " order by b.register_id,b.position desc,d.doc_id,p.page_number"
        for row in db.execute(sql,args):
            item = _item(row, query)
            if channel and channel != item["anchor"]["channel"]:
                continue
            if offset:
                offset -= 1
                continue
            if len(result["items"]) == limit:
                result["next_offset"] = initial_offset + limit
                break
            result["items"].append(item)
    return bounded(result)


def resolve_source(workspace, project_id, db, anchor):
    if not isinstance(anchor, dict):
        raise ValueError("Выберите фрагмент материала")
    for key in ("register_id", "row_id", "doc_id"):
        text(anchor.get(key), key, 250)
    number(anchor.get("block"), "block", 1)
    if not _present(db, "project_register_rows"):
        raise ValueError("Нет реестра источников")
    matches = db.execute(SQL + " and b.register_id=? and b.row_id=? and d.doc_id=? and p.page_number=?",
                         (anchor["register_id"], anchor["row_id"], anchor["doc_id"], anchor["block"]))
    offset = number(anchor.get("offset"), "offset", 0)
    candidates = (_item(row, offset=offset) for row in matches if offset < len(row["text"]))
    item = next((i for i in candidates if i["anchor"] == anchor), None)
    if not item or workspace.source_state(project_id, anchor["doc_id"], full_hash=True, _db=db)["status"] != "content_hash_matches":
        raise ValueError("Материал изменился или недоступен. Проверьте прежнюю цитату и выберите источник заново")
    return item
