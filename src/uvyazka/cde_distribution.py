"""Follow the holders of superseded copies. Never infer dispatch or disposal."""
from collections import defaultdict
from datetime import date, datetime
import json

from . import cde_publish as pub
from .cde_review import _date
from .core import connection, encode, now
from .lifecycle import _table
from .review_work import text


def annotate(db, packages):
    copies=defaultdict(list)
    events=defaultdict(dict)
    index={p["id"]:p for p in packages if p["state"]=="published"}
    if _table(db,"cde_copy_events"):
        for r in db.execute("select * from cde_copy_events"):
            if r["current"] in index and r["previous"] in index:
                events[r["current"],r["previous"],r["code"]][r["kind"]]=json.loads(r["payload"])
    for (current,previous,code),history in events.items():
        package=index[current]
        if ("recall" in history and package.get("full") and code==package["series"]
                and any(ref["package"]==previous for ref in package["full"]["previous"])):
            index[previous]["annulled"]=dict(package=current,**history["recall"])
    for p in index.values():
        for l in p["lines"]:
            if l.get("sha256"):
                copies[p["source_id"],l["code"].casefold(),l["sha256"]].append((p,l))
    for p in index.values():
        p["copies"]=[]
        for ref in p.get("full",{}).get("previous",[]):
            prior=index.get(ref["package"])
            if not prior or prior["source_id"]!=p["source_id"] or prior["recipient"]!=p["recipient"]:
                continue
            code=p["series"]
            history=events[p["id"],prior["id"],code]
            if prior.get("annulled") and prior["annulled"]["package"]!=p["id"]:
                # Preserve earlier notices, without opening a second recall for this archive.
                if not history:
                    continue
                history=dict(history,recall=prior["annulled"])
            sha=db.execute("select sha256 from cde_issues where id=?",(prior["issue"],)).fetchone()[0]
            p["copies"].append(dict(previous=prior["id"],recipient=prior["recipient"],code=code,whole=True,
                version=prior["issue"],replacement=p["issue"],after=code,sha256=sha,**history,
                state="recalled" if "recall" in history else "notified" if "notice" in history else "open"))
        for link in p.get("reissue",{}).get("links",[]):
            key=p["source_id"],link["before"].casefold(),link["sha256"]
            for prior,line in copies[key]:
                if (prior["published_at"],prior["issue"])>=(p["published_at"],p["issue"]):
                    continue
                history=events[p["id"],prior["id"],line["code"]]
                p["copies"].append(dict(previous=prior["id"],version=line["version"],
                    recipient=prior["recipient"],code=line["code"],sha256=line["sha256"],
                    after=link["after"],replacement=link["replacement"],**history,
                    state="recalled" if "recall" in history else "notified" if "notice" in history else "open"))


def record(ws,project,key,*,current,previous,code,kind,evidence,occurred_on):
    from .cde_packages import listing
    if type(current)!=int or type(previous)!=int or kind not in ("notice","recall"):
        raise ValueError("Проверьте вид записи и номера выдач")
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"publisher")
        packages=listing(db,{key})
        annotate(db,packages)
        package=next((p for p in packages if p["id"]==current),None)
        row=next((c for c in (package or {}).get("copies",[]) if c["previous"]==previous and c["code"]==code),None)
        if not row or row["state"]!=("open" if kind=="notice" else "notified"):
            raise ValueError("Копия недоступна или её статус изменился. Обновите опись")
        start=(datetime.fromisoformat(package["published_at"]).astimezone().date() if kind=="notice"
               else _date(row["notice"]["occurred_on"]))
        if row.get("whole") and kind=="recall":
            if not package["receipt"]:
                raise ValueError("Сначала подтвердите получение полного комплекта")
            start=max(start,_date(package["receipt"]["received_on"]))
        if not start<=_date(occurred_on)<=date.today():
            raise ValueError("Проверьте дату относительно выдачи, уведомления и текущего дня")
        payload=dict(evidence=text(evidence,"основание",500),occurred_on=occurred_on,
                     actor=pub.principal(),recorded_at=now(),recipient=row["recipient"],
                     version=row["version"],sha256=row["sha256"],replacement=row["replacement"])
        db.execute("""create table if not exists cde_copy_events(
            current integer,previous integer,code text,kind text,payload text,
            primary key(current,previous,code,kind))""")
        db.execute("insert into cde_copy_events values(?,?,?,?,?)",(current,previous,code,kind,encode(payload)))
        pub.log(db,key,package["issue"],kind,f"№ {previous} · {code} · {row['recipient']} · {evidence}")
        return payload
