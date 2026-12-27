"""Read local sent mail only on explicit request. A signature image is never proof of delivery."""
from collections import Counter
from datetime import date,datetime
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import cde_publish as pub
from .cde_distribution import annotate
from .cde_letters import attach
from .cde_packages import listing
from .cde_review import _date
from .core import connection,digest,encode,now
from .outlook_mail import OutlookMail, OutlookUnavailable, _locator
from .review_work import text


def attachments(mail,reference):
    backend,_=_locator(reference)
    with TemporaryDirectory(prefix="uvyazka-receipt-") as directory:
        operation="cache_export" if backend=="cache" else "export"
        results=mail.worker(operation,dict(references=[reference],directory=directory,max_bytes=128*1024**2),90)
        if len(results)!=1 or results[0]["reference"]!=reference:
            raise ValueError("Экспортировано другое сообщение")
        info=results[0]
        files=[]
        for item in info["attachments"]:
            if item.get("hidden"):
                continue
            number=item["number"]
            if type(number)!=int or number<0:
                raise ValueError("Неверный номер вложения")
            path=Path(directory)/"0"/str(number)
            ok="file" in item and path.is_file() and item.get("method") in (1,None)
            files.append(dict(name=item["name"],number=number,sha256=digest(path) if ok else None))
    return info,files


def compare(lines,archive,files):
    available=Counter(f["sha256"] for f in files if f["sha256"])
    exact=bool(available[archive])
    missing=[]
    matched=[]
    for line in lines:
        if line["kind"]=="reference":
            continue
        sha=line["sha256"]
        if available[sha]:
            matched.append(line["code"])
            available[sha]-=1
        else:
            missing.append(line["code"])
    return dict(archive=exact,matched=matched,missing=missing,
                unavailable=sum(f["sha256"] is None for f in files))


def _context(db,key,package,expected):
    pub.require(db,key,"publisher")
    packs=listing(db,{key})
    annotate(db,packs)
    attach(db,packs)
    p=next((x for x in packs if x["id"]==package and x["state"]=="published"),None)
    if not p or p.get("annulled") or not p.get("letters"):
        raise ValueError("Выберите комплект с зарегистрированным письмом")
    letter=p["letters"][0]
    if letter["id"]!=expected or letter["dispatch"]:
        raise ValueError("Состояние письма изменилось. Обновите список")
    return p,letter


def check(ws,project,key,*,package,expected,query,reference=None,recipient="",basis="",confirm=False):
    if type(package)!=int or type(expected)!=int:
        raise ValueError("Укажите номера комплекта и письма")
    with connection(ws.db_path(project),readonly=True) as db:
        p,letter=_context(db,key,package,expected)
    mail=OutlookMail(ws)
    query=text(query,"поиск Outlook",200).strip()
    try:
        search=mail.search(project,query=query,from_date=letter["issued_on"],limit=100,scan_limit=5000)
        messages=[{k:m[k] for k in ("reference","subject","to","sent_at")} for m in search["messages"]
                  if m["direction"]=="out" and m.get("sent_at") and m.get("has_attachments")]
        if not reference:
            return dict(messages=messages,partial=not search["complete"] or search["matched"]>100)
        selected=next((m for m in messages if m["reference"]==reference),None)
        if not selected:
            raise ValueError("Сообщение отсутствует среди исходящих. Обновите поиск")
        info,files=attachments(mail,reference)
    except OutlookUnavailable as exc:
        raise ValueError("Не удалось прочитать локальный Outlook. Проверьте профиль и кэш") from exc
    if any(selected[k]!=info[k] for k in ("subject","sent_at","to")):
        raise ValueError("Сведения о сообщении изменились")
    sent_on=info["sent_at"][:10]
    if not _date(letter["issued_on"])<=_date(sent_on)<=date.today():
        raise ValueError("Проверьте дату отправки относительно письма")
    identity=text(recipient or p["recipient"],"адресат",250).strip()
    candidates=[s.strip().casefold() for s in re.split(r"[;\n]",info["to"])]
    explicit=identity.casefold()!=p["recipient"].casefold()
    checks=compare(p["lines"],letter["sha256"],files)
    checks.update(recipient_match=identity.casefold() in candidates,mapping=explicit,files=files)
    if confirm is not True:
        return checks
    if not checks["recipient_match"] or not checks["archive"]:
        raise ValueError("Для подтверждения нужны адресат в поле «Кому» и точный ZIP комплекта")
    mapping=text(basis,"основание связи с адресатом",500) if explicit else ""
    proof=next(f for f in files if f["sha256"]==letter["sha256"])
    addresses={r["address"].strip().casefold() for r in info.get("recipients",[]) if r.get("type")==1
               and "@" in (r.get("address") or "") and identity.casefold() in
               ((r.get("name") or "").strip().casefold(),r["address"].strip().casefold())}
    address=next(iter(addresses)) if len(addresses)==1 else ""
    if retry:=letter.get("retry"):
        if (not address or not info.get("message_id") or
                datetime.fromisoformat(info["sent_at"]).astimezone()<datetime.fromisoformat(retry["received_at"]).astimezone()):
            raise ValueError("Нужны новое сообщение после уведомления и однозначный SMTP-адрес")
        if address!=retry["previous_address"].casefold():
            mapping=text(basis,"основание смены адреса",500)
    event=dict(sent_on=sent_on,evidence="Outlook · "+info["subject"],actor=pub.principal(),recorded_at=now(),
               outlook=dict(reference=reference,message_id=info.get("message_id"),sent_at=info["sent_at"],
                            recipient=identity,address=address,basis=mapping,attachment=proof))
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        _context(db,key,package,expected)
        prior=[json.loads(r[0]).get("outlook") or {} for r in db.execute(
                "select dispatch from cde_letters where package=? and dispatch is not null",(package,))]
        if any(m.get("reference")==reference or (info.get("message_id") and
               m.get("message_id")==info["message_id"]) for m in prior):
            raise ValueError("Это сообщение уже связано с письмом комплекта")
        db.execute("update cde_letters set dispatch=? where id=?",(encode(event),expected))
        pub.log(db,key,p["issue"],"dispatch",event["evidence"])
    return dict(package=package,letter=expected,dispatch=event)
