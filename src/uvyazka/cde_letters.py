"""Immutable transmittals. Dispatch evidence is separate from publication and receipt."""
from datetime import date,datetime
from html import escape
import json

from . import cde_publish as pub
from .cde_distribution import annotate
from .cde_packages import listing
from .cde_review import _date
from .core import connection,encode,now
from .lifecycle import _table
from .review_work import text


def attach(db,packs):
    index={p["id"]:p for p in packs}
    if _table(db,"cde_letters"):
        for r in db.execute("select * from cde_letters order by id desc"):
            if r["package"] in index:
                index[r["package"]].setdefault("letters",[]).append(dict(
                    id=r["id"],**json.loads(r["payload"]),dispatch=json.loads(r["dispatch"]) if r["dispatch"] else None))


    if _table(db,"cde_mail_checks"):
        letters={l["id"]:l for p in packs for l in p.get("letters",[])}
        for r in db.execute("select * from cde_mail_checks order by id desc"):
            if r["letter"] in letters:
                letters[r["letter"]].setdefault("checks",[]).append(dict(id=r["id"],**json.loads(r["payload"])))
    for p in packs:
        letters=p.get("letters",[])
        for l in letters:
            l["failure"]=_failure(l)
        last=next(iter(letters),{})
        status=("received" if p.get("receipt") else last["failure"]["kind"] if last.get("failure") else
                "retry_pending" if last.get("retry") and not last["dispatch"] else
                "resent" if last.get("retry") else "sent" if last.get("dispatch") else "waiting")
        p["delivery"]=dict(status=status,attempts=sum(bool(l["dispatch"]) for l in letters))


def _failure(letter):
    sent=(letter.get("dispatch") or {}).get("outlook") or {}
    parent=sent.get("message_id")
    candidates=[]
    for check in letter.get("checks",[]):
        for index,n in enumerate(check["notices"]):
            if (not parent or parent!=n["parent"] or not n["recipient"] or
                    n["recipient"].casefold()!=check["address"].casefold() or
                    n["kind"] not in ("failed","delayed","delivered") or n.get("partial")):
                continue
            try:
                at=datetime.fromisoformat(n["received_at"]).astimezone()
                if at<datetime.fromisoformat(sent["sent_at"]).astimezone():
                    continue
            except (TypeError,ValueError):
                continue
            candidates.append((at,dict(check=check["id"],index=index,previous_address=check["address"],
                                        **{k:n[k] for k in ("kind","code","received_at","parent","reference")})))
    if candidates:
        at,latest=max(candidates,key=lambda x:x[0])
        if latest["kind"]!="delivered" and all(c["kind"]==latest["kind"] for t,c in candidates if t==at):
            return latest


def record(ws,project,key,*,package,revision,expected,number=None,issued_on=None,sender=None,signer=None,
           message=None,evidence=None,sent_on=None,retry=None):
    if any(type(n)!=int for n in (package,revision,expected)):
        raise ValueError("Проверьте номера описи и письма")
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"publisher")
        packs=listing(db,{key})
        annotate(db,packs)
        attach(db,packs)
        p=next((x for x in packs if x["id"]==package and x["revision"]==revision),None)
        if not p or p["state"]!="published" or p.get("annulled"):
            raise ValueError("Выберите опубликованный комплект получателя")
        from .cde_batch import grouped
        if p["receipt"] and grouped(db,package):
            raise ValueError("Этот адресат уже подтвердил получение")
        previous=next(iter(p.get("letters",[])),{})
        if previous.get("id",0)!=expected:
            raise ValueError("Журнал писем изменился. Обновите опись")
        if retry is not None:
            failure=previous.get("failure")
            if (not isinstance(retry,dict) or not failure or p["receipt"] or sent_on is not None or evidence is not None
                    or any(type(retry.get(k))!=int or retry[k]!=failure[k] for k in ("check","index"))):
                raise ValueError("Проверьте уведомление о недоставке и последнее письмо")
            if _date(issued_on)<_date(failure["received_at"][:10]):
                raise ValueError("Дата повторного письма раньше уведомления")
        elif sent_on is not None or evidence is not None:
            if not previous or previous["dispatch"]:
                raise ValueError("Нет письма, ожидающего подтверждение отправки")
            if not _date(previous["issued_on"])<=_date(sent_on)<=date.today():
                raise ValueError("Проверьте дату отправки")
            event=dict(evidence=text(evidence,"подтверждение отправки",500),sent_on=sent_on,
                       actor=pub.principal(),recorded_at=now())
            db.execute("update cde_letters set dispatch=? where id=?",(encode(event),expected))
            pub.log(db,key,p["issue"],"dispatch",event["evidence"])
            return dict(package=package,letter=expected,dispatch=event)
        if not retry and not p["receipt"] and (previous.get("failure") or
                previous.get("retry") and not previous["dispatch"]):
            raise ValueError("Продолжите повторную доставку последнего письма")
        if not datetime.fromisoformat(p["published_at"]).astimezone().date()<=_date(issued_on)<=date.today():
            raise ValueError("Проверьте дату письма относительно публикации")
        number=text(number,"исходящий номер",100).strip()
        if any(l["number"]==number and l["issued_on"]==issued_on for l in p.get("letters",[])):
            raise ValueError("Такое письмо уже зарегистрировано")
        old=[dict(package=c["previous"],code=c["code"],whole=c.get("whole",False),version=c["version"])
             for c in p["copies"] if c["recipient"]==p["recipient"] and not c.get("recall")]
        sha=db.execute("select sha256 from cde_issues where id=?",(p["issue"],)).fetchone()[0]
        data=dict(number=number,issued_on=issued_on,sender=text(sender,"отправитель",250),
            signer=text(signer,"подписант",250),message=text(message,"текст письма",3000),
            recipient=p["recipient"],title=p["title"],series=p.get("series"),revision=revision,
            archive=p["destination"].split("/")[-1],sha256=sha,issue=p["issue"],old=old,
            lines=[{k:l.get(k) for k in ("code","name","version","kind")} for l in p["lines"]],
            actor=pub.principal(),recorded_at=now())
        if retry is not None:
            data["retry"]=dict(**failure,letter=expected,number=previous["number"],
                               reason=text(retry.get("reason"),"основание повтора",500))
        db.execute("""create table if not exists cde_letters(id integer primary key,
                    package integer not null,payload text not null,dispatch text)""")
        lid=db.execute("insert into cde_letters(package,payload) values(?,?)",(package,encode(data))).lastrowid
        pub.log(db,key,p["issue"],"letter",number)
        return dict(package=package,letter=lid)


def render(ws,project,key,letter):
    with connection(ws.db_path(project),readonly=True) as db:
        pub.require(db,key,"reader")
        row=db.execute("""select l.package,l.payload from cde_letters l join cde_packages p on p.id=l.package
            where p.source_id=? and l.id=?""",(key,letter)).fetchone() if _table(db,"cde_letters") else None
        if not row:
            raise ValueError("Письмо недоступно")
    d=json.loads(row["payload"])
    e=lambda k:escape(d[k] or "")
    old=[]
    for c in d["old"]:
        what="комплект" if c["whole"] else "документ"
        label="выпуск" if c["whole"] else "редакция"
        old.append(f"<li>{what} {escape(c['code'])} · опись № {c['package']} · {label} № {c['version']}</li>")
    recall=("<p>После получения просим аннулировать ранее выданные экземпляры и подтвердить аннулирование.</p>"
            +"<ul>"+"".join(old)+"</ul>") if old else ""
    rows="".join(f"<tr><td>{escape(l['code'])}</td><td>{escape(l['name'])}</td><td>{l['version'] or 'Ссылка'}</td></tr>"
                 for l in d["lines"])
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Письмо № {e('number')}</title><style>
*{{box-sizing:border-box}}body{{margin:0 auto;max-width:820px;padding:5%;font:15px/1.5 'Segoe UI',sans-serif;color:#142c39;overflow-wrap:anywhere}}
header,footer{{border-top:3px solid #08786d;padding:16px 0}}aside{{margin:24px 0 32px 48%}}
h1{{font-size:23px;line-height:1.2}}table{{border-collapse:collapse;width:100%;margin:1em 0}}
td,th{{text-align:left;padding:7px;border-bottom:1px solid #c6d6d7}}tr,footer{{break-inside:avoid}}
small{{display:block;color:#426371}}@page{{size:A4;margin:20mm}}@media print{{body{{padding:0;font-size:11pt}}}}
</style><header><b>{e('sender')}</b><br>Исх. № {e('number')} от {_date(d['issued_on']):%d.%m.%Y}</header>
<aside>Кому<br><b>{e('recipient')}</b></aside><h1>О передаче документации · {e('series') or e('title')}</h1>
<p style="white-space:pre-wrap">{e('message')}</p>{recall}
<p>Приложение · {e('title')}, электронный архив {e('archive')}, 1 экз.</p>
<table><thead><tr><th>Обозначение</th><th>Документ</th><th>Редакция СОД</th></tr></thead>{rows}</table>
<footer>{e('signer')}<br><br><small>Комплект № {row['package']} · выпуск № {d['issue']} · SHA-256 {e('sha256')}</small></footer></html>"""
