"""Local project history. Reuse immutable versions, log deltas for mutable registers."""
import json

from .core import connection, encode, now
from .document_tables import bounded, number

LABELS = {"plan":"План проверки", "decision":"Протокол", "task":"Проверка", "engineering":"Инженерное дело",
          "fact":"Наблюдение", "meeting":"Поручение", "register":"Реестр", "file":"Исходный файл",
          "participant":"Участник", "impact":"Последствия изменения"}


def delta(before, after):
    return [{"field":k, "before":before.get(k), "after":after.get(k),
             "action":"add" if k not in before else "remove" if k not in after else "edit"}
            for k in sorted(before.keys() | after.keys())
            if k not in before or k not in after or encode(before[k]) != encode(after[k])]


def mutation(db, kind, key, title, before, after, *, revision=None, reason=None, actor=None, owner=None, plan_id=None):
    changes = delta(before, after)
    if changes:
        event = dict(kind=kind, key=key, title=title, revision=revision, reason=reason,
                     actor=actor, owner=owner, changes=changes, plan_id=plan_id)
        db.execute("insert into events(created_at,kind,payload) values(?,'im_mutation',?)",(now(),encode(event)))


def row_values(fields, cells, path, sources):
    values = {f["id"]:v for f,v in zip(fields, cells)}
    return dict(cells=values, path=path, sources=sources)


def row_change(db, register, row_id, title, revision, before, after, reason=None):
    if before == after and encode(before)==encode(after):
        return
    row = after or before
    name = next((str(v) for v in row["cells"].values() if v is not None and str(v).strip()),row_id)
    values = lambda r: ({"field."+k:v for k,v in r["cells"].items()} |
                        {"source_path":r["path"],"sources":r["sources"]}) if r else {}
    mutation(db,"register",[register,row_id],title+" · "+name[:160],values(before),values(after),
             revision=revision,reason=reason,owner=row["cells"].get("owner"))


def register_changes(db, register, title, fields, prepared, revision, reason):
    if revision == 1:
        mutation(db, "register", [register], title, {}, dict(row_count=len(prepared), fields=fields),
                 revision=revision, reason=reason)
        return
    meta = db.execute("select fields,title from project_registers where id=?", (register,)).fetchone()
    old_fields = json.loads(meta["fields"])
    mutation(db,"register",[register], title, dict(fields=old_fields,title=meta["title"]),
             dict(fields=fields,title=title),revision=revision,reason=reason)
    remaining = {r[1]:r for r in prepared}
    for old in db.execute("select row_id,cells,source_path,sources from project_register_rows where register_id=?",
                          (register,)):
        key,cells,path,sources = old
        new = remaining.pop(key, None)
        if new and old_fields==fields and (cells,path,sources)==new[3:]:
            continue
        previous = row_values(old_fields,json.loads(cells),path,json.loads(sources))
        current = row_values(fields,json.loads(new[3]),new[4],json.loads(new[5])) if new else None
        row_change(db,register,key,title,revision,previous,current,reason)
    for _,key,_,cells,path,sources in remaining.values():
        row_change(db,register,key,title,revision,None,row_values(fields,json.loads(cells),path,json.loads(sources)),reason)


# SQL identifiers and paths are fixed here. Old projects may only have a subset of the stores.
SOURCES = {
    "lifecycle_plan_versions": """select created_at stamp,'plan' kind,plan_id scope,plan_id item,revision,rowid seq
                                from lifecycle_plan_versions""",
    "lifecycle_plan_decisions": """select json_extract(payload,'$.recorded_at'),'decision',plan_id,plan_id,revision,
                                  decision_id from lifecycle_plan_decisions""",
    "review_tasks": """select json_extract(payload,'$.created_at'),'task',null,task_id,revision,rowid from review_tasks""",
    "engineering_records": """select json_extract(payload,'$.created_at'),'engineering',null,item_id,revision,rowid
                             from engineering_records""",
    "facts": """select json_extract(payload,'$.recorded_at'),'fact',null,fact_id,revision,rowid from facts""",
    "meeting_proposals": """select decided_at,'meeting',null,task_id,null,rowid from meeting_proposals
                             where state='accepted'""",
    "events": """select created_at,json_extract(payload,'$.kind'),json_extract(payload,'$.plan_id'),
                 json_extract(payload,'$.key'),json_extract(payload,'$.revision'),event_id
                 from events where kind='im_mutation'""",
}


def _entry(db, row):
    stamp,kind,scope,key,rev,seq = row
    table = {"plan":"lifecycle_plan_versions","decision":"lifecycle_plan_decisions","task":"review_tasks",
             "engineering":"engineering_records","fact":"facts","meeting":"meeting_proposals"}.get(kind,"events")
    data = db.execute(f"select * from {table} where rowid=?", (seq,)).fetchone()
    item = json.loads(data["payload"])
    before = {}
    if rev and rev>1 and kind in {"plan","task","engineering","fact"}:
        column = {"plan":"plan_id","task":"task_id","engineering":"item_id","fact":"fact_id"}[kind]
        extra = " and kind=?" if kind=="engineering" else ""
        prior = db.execute(f"select payload from {table} where {column}=? and revision=?"+extra,
                           (key,rev-1)+((data["kind"],) if extra else ())).fetchone()
        before = json.loads(prior[0]) if prior else {}
    actor,account,owner,reason = item.get("actor"),None,item.get("owner"),item.get("reason")
    title = item.get("title")
    if kind=="plan":
        changes = []
        previous, current = before.get("rows",{}), item["rows"]
        for uid in sorted(previous.keys()|current.keys()):
            old, new = previous.get(uid,{}),current.get(uid,{})
            diff = delta(old,new)
            old_lines = {i["key"]:i for i in before.get("statements",{}).get(uid,[])}
            new_lines = {i["key"]:i for i in item.get("statements",{}).get(uid,[])}
            for change in delta(old_lines,new_lines):
                line = change["after"] or change["before"]
                change["field"] = line["document_number"]+" · "+line["position"]
                for side in ("before","after"):
                    if change[side]:
                        change[side] = {k:v for k,v in change[side].items() if k in
                                        ("edition","quantity","unit","scope","rate","currency","start","finish",
                                         "path","locator","cells","sha256")}
                diff.append(change)
            if not diff and before["pins"][uid] != item["pins"][uid]:
                diff = delta({"pins":before["pins"][uid]}, {"pins":item["pins"][uid]})
            changes.extend(dict(d, record_id=uid, record=(new or old)["title"], owner=(new or old).get("owner"))
                           for d in diff)
        changes += delta({k:before.get(k) for k in ("stage","point","title")} if before else {},
                         {k:item[k] for k in ("stage","point","title")})
        owner = item.get("plan_owner")
    elif kind=="decision":
        title = item["protocol"]
        changes = delta({}, {k:item.get(k) for k in ("outcome","protocol","risks","details")})
    elif kind=="meeting":
        actor,account = item.get("decided_by"),item.get("decision_account")
        title,owner = item["after"]["name"],item["after"].get("owner")
        changes = delta({k:v for k,v in (item.get("before") or {}).items() if k in item["after"]},item["after"])
    elif kind=="fact":
        title,reason = item.get("name"),item.get("correction_reason")
        changes = delta(before,item)
    elif kind in {"engineering","task"}:
        changes = delta(before,item)
    else:
        changes = item["changes"]
        key = item["key"]
    return dict(time=stamp,kind=kind,label=LABELS[kind],plan_id=scope,key=key,revision=rev,
                event_id=f"{kind}-{seq}",title=title,actor=actor,account=account,owner=owner,reason=reason,
                changes=changes, prior_revision=rev-1 if rev and rev>1 and kind not in {"decision","impact"} else None)


def journal(workspace, project_id, kind="", plan_id=None, offset=0, limit=10, change_offset=0, event_id=""):
    number(offset,"offset",0)
    number(limit,"limit",1,50)
    number(change_offset,"change_offset",0)
    if kind and kind not in LABELS:
        raise ValueError("Выберите раздел журнала")
    with connection(workspace.db_path(project_id), readonly=True) as db:
        db.execute("begin")
        tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
        sql = " union all ".join(q for name,q in SOURCES.items() if name in tables)
        rows = db.execute("""with history(stamp,kind,scope,item,revision,seq) as (""" + sql + """)
            select * from history where (?='' or kind=?) and (? is null or scope=?)
            and (?='' or kind||'-'||seq=?)
            order by stamp desc, seq desc, kind limit ? offset ?""",
            (kind,kind,plan_id,plan_id,event_id,event_id,limit+1,offset)).fetchall()
        entries = []
        for row in rows[:limit]:
            entry = _entry(db,row)
            changes = entry["changes"]
            entry["change_count"] = len(changes)
            entry["changes"] = changes[change_offset:change_offset+24]
            entry["next_change_offset"] = change_offset+24 if len(changes)>change_offset+24 else None
            for change in entry["changes"]:
                for k in ("before","after"):
                    raw = encode(change[k])
                    if len(raw)>600:
                        change[k]=dict(preview=raw[:600],truncated=True)
            entries.append(entry)
    return bounded(dict(project_id=project_id,items=entries,kinds=LABELS,next_offset=offset+limit if len(rows)>limit else None))
