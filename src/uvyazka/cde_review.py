"""Receipt, review decisions and changes in a manifest have independent meanings."""
from datetime import date, datetime
import json

from . import cde_publish as pub
from .core import connection, now, encode
from .lifecycle import _table
from .review_work import text


def _events(db,package):
    if not _table(db,"cde_responses"):
        return []
    return [dict(id=r[0],**json.loads(r[1])) for r in db.execute(
        "select id,payload from cde_responses where package=? order by id",(package,))]


def annotate(db,package,lines,published,received=False):
    history=_events(db,package)
    by_code={item["code"]:dict(event=e["id"],**item) for e in history for item in e["items"]}
    counts=dict(accepted=0,returned=0,pending=0)
    due=next((e["due"] for e in reversed(history) if e["due"]),None)
    for line in lines:
        if line["kind"]=="reference" or not published:
            continue
        result=by_code.get(line["code"],dict(status="pending"))
        line["review"]=result
        counts[result["status"]]+=1
    overdue=bool(counts["pending"] and due and due<date.today().isoformat())
    receipt_due=next((e["receipt_due"] for e in reversed(history) if e.get("receipt_due")),None)
    late=bool(published and not received and receipt_due and receipt_due<date.today().isoformat())
    return dict(history=history,due=due,overdue=overdue,receipt_due=receipt_due,receipt_overdue=late,**counts)


def _date(value):
    try:
        if not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value:
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("Проверьте дату") from None


def respond(ws,project,key,*,package,revision,evidence,items,answered_on=None,due=None,receipt_due=None,
            expected_event=0,correction=None):
    from .cde_packages import _get
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"publisher")
        pack=_get(db,key,package,revision)
        issue=db.execute("select * from cde_issues where id=? and source_id=?",(pack["issue"],key)).fetchone()
        if not issue or issue["state"]!="published":
            raise ValueError("Сначала опубликуйте комплект")
        issued=datetime.fromisoformat(issue["published_at"]).astimezone().date()
        if due is not None and _date(due)<issued:
            raise ValueError("Срок ответа раньше выдачи")
        if receipt_due is not None and (pack["receipt"] or _date(receipt_due)<issued):
            raise ValueError("Проверьте срок получения и наличие подтверждения")
        if not isinstance(items,list) or (not items and not due and not receipt_due):
            raise ValueError("Укажите срок или решение хотя бы по одному документу")
        if items and not issued<=_date(answered_on)<=date.today():
            raise ValueError("Дата ответа должна быть между выдачей и сегодняшним днём")
        lines=json.loads(pack["data"])["lines"]
        state=annotate(db,package,lines,True)
        history=state["history"]
        if type(expected_event)!=int or (history[-1]["id"] if history else 0)!=expected_event:
            raise ValueError("Поступил другой ответ. Обновите опись")
        if not state["pending"] and (items or due) and correction is None:
            raise ValueError("По всем документам уже есть решения")
        pending={x["code"]:x for x in lines if x.get("review",{}).get("status")=="pending"}
        amendment=None
        if correction is not None:
            from .cde_packages import listing
            if (not isinstance(correction,dict) or len(items)!=1 or not isinstance(items[0],dict)
                    or type(correction.get("event"))!=int or due or receipt_due):
                raise ValueError("Исправляйте одно решение за раз")
            current=next(p for p in listing(db,{key}) if p["id"]==package)
            line=next((l for l in current["lines"] if l["code"]==items[0].get("code")),None)
            if not line or line.get("review",{}).get("event")!=correction["event"] or line.get("successor"):
                raise ValueError("Ответ изменился или по нему уже собран комплект")
            prior=next(e for e in history if e["id"]==correction["event"])
            if answered_on<prior["answered_on"]:
                raise ValueError("Дата исправления раньше ответа")
            pending={line["code"]:line}
            amendment=dict(event=prior["id"],reason=text(correction.get("reason"),"причина исправления",500))
        decisions=[]
        for item in items:
            if not isinstance(item,dict) or item.get("status") not in ("accepted","returned"):
                raise ValueError("Проверьте решение")
            code=item.get("code")
            line=pending.pop(code,None) if isinstance(code,str) else None
            if not line or type(item.get("version"))!=int or item["version"]!=line["version"]:
                raise ValueError("Позиция уже рассмотрена или редакция не совпадает с описью")
            reason=text(item.get("reason"),"причина возврата",500) if item["status"]=="returned" else None
            if amendment and (item["status"],reason)==(line["review"]["status"],line["review"]["reason"]):
                raise ValueError("Решение осталось прежним")
            decisions.append(dict(code=line["code"],version=line["version"],sha256=line["sha256"],
                                  status=item["status"],reason=reason))
        entry=dict(actor=pub.principal(),recorded_at=now(),answered_on=answered_on if items else None,
                   evidence=text(evidence,"основание",500),due=due,receipt_due=receipt_due,
                   items=decisions,revision=revision,issue=issue["id"])
        if amendment:
            entry["correction"]=amendment
        db.execute("""create table if not exists cde_responses(id integer primary key,
                     package integer not null,payload text not null)""")
        event=db.execute("insert into cde_responses(package,payload) values(?,?)",(package,encode(entry))).lastrowid
        pub.log(db,key,issue["id"],"review",entry["evidence"])
        return dict(event=event,**entry)


def compare(ws,project,key,previous,current):
    """Align the latest saved manifests by designation, never by ordinal or filename."""
    from .cde_packages import listing
    if type(previous)!=int or type(current)!=int or previous==current:
        raise ValueError("Выберите два разных комплекта")
    with connection(ws.db_path(project),readonly=True) as db:
        db.execute("begin")
        pub.require(db,key,"reader")
        packs={p["id"]:p for p in listing(db,{key})}
        if not {previous,current}<=packs.keys():
            raise ValueError("Оба комплекта должны быть из выбранного хранилища")
        old,new=packs[previous],packs[current]
        left={x["code"].casefold():x for x in old["lines"]}
        right={x["code"].casefold():x for x in new["lines"]}
        # A confirmed rename binds the pair in both comparison directions.
        for parent,child,side in ((old,new,left),(new,old,right)):
            origin=child.get("reissue",{})
            if origin.get("package")==parent["id"]:
                remap={l["before"].casefold():l["after"].casefold() for l in origin["links"]}
                mapped={remap.get(k,k):v for k,v in side.items()}
                if len(mapped)==len(side):
                    side.clear()
                    side.update(mapped)
        counts=dict(same=0,replaced=0,edited=0,added=0,removed=0,incomplete=0)
        rows=[]
        for code in dict.fromkeys([*right,*left]):
            a,b=left.get(code),right.get(code)
            changes=[k for k in ("name","kind","path","version","sha256","code")
                     if a and b and a.get(k)!=b.get(k)]
            if not a:
                status="added"
            elif not b:
                status="removed"
            elif any(x["status"]=="missing" for x in (a,b)):
                status="incomplete"
            elif "sha256" in changes and a.get("sha256") and b.get("sha256"):
                status="replaced"
            elif changes:
                status="edited"
            else:
                status="same"
            counts[status]+=1
            rows.append(dict(code=(b or a)["code"],status=status,changes=changes,before=a,after=b))
        def header(pack):
            return {k:pack[k] for k in ("id","revision","title","recipient","state","issue","published_at")}
        return dict(before=header(old),after=header(new),rows=rows,counts=counts,review=new["review"])
