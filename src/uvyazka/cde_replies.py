"""Link a direct Outlook reply only after publisher review; never infer receipt from a header."""
from datetime import datetime
import re

from . import cde_publish as pub
from .cde_distribution import annotate
from .cde_letters import attach
from .cde_packages import listing,_save_receipt
from .cde_review import _date
from .core import connection
from . import outlook_delivery as delivery
from .outlook_mail import OutlookMail,OutlookUnavailable,reply_ids


def _context(db,key,package,expected):
    pub.require(db,key,"publisher")
    packs=listing(db,{key})
    annotate(db,packs)
    attach(db,packs)
    p=next((x for x in packs if x["id"]==package and x["state"]=="published"),None)
    if not p or p.get("annulled") or p["receipt"] or not p.get("letters"):
        raise ValueError("Комплект уже закрыт или недоступен")
    letter=p["letters"][0]
    sent=(letter["dispatch"] or {}).get("outlook")
    if letter["id"]!=expected or not sent or reply_ids(sent.get("message_id"))!=[sent.get("message_id")]:
        raise ValueError("Проверьте письмо и Message-ID подтверждённой отправки")
    return p,sent


def recipient(mail,sent):
    identity=sent["recipient"].strip().casefold()
    address=sent.get("address")
    if not address and re.fullmatch(r"[^\s<>@;]+@[^\s<>@;]+",identity):
        address=identity
    if not address:
        original=mail.read(sent["reference"],max_chars=1)
        if original["message_id"]!=sent["message_id"]:
            raise ValueError("Исходное письмо изменилось")
        addresses={r["address"].strip().casefold() for r in original.get("recipients",[])
                   if r.get("type")==1 and (r.get("name") or "").strip().casefold()==identity and "@" in (r.get("address") or "")}
        if len(addresses)==1:
            address=next(iter(addresses))
    if not address:
        raise ValueError("Нет однозначного адреса получателя. Проверьте квитанцию вручную")
    return address.casefold()


def candidate(message,sent,address):
    if (delivery.kind(message) or message.get("direction")!="in" or sent["message_id"] not in reply_ids(message.get("in_reply_to"))
            or not message.get("received_at") or not message.get("reference")):
        return
    try:
        if datetime.fromisoformat(message["received_at"])<datetime.fromisoformat(sent["sent_at"]):
            return
    except (TypeError,ValueError):
        return
    result={k:message.get(k) or "" for k in ("reference","message_id","in_reply_to","received_at","subject","sender_address")}
    result["verified"]=result["sender_address"].strip().casefold()==address
    return result


def review(ws,project,key,*,package,expected,reference=None,confirm=False,monitor=False,incoming=None,received_on=None,evidence=None):
    if type(package)!=int or type(expected)!=int:
        raise ValueError("Выберите комплект и письмо")
    with connection(ws.db_path(project),readonly=True) as db:
        p,sent=_context(db,key,package,expected)
    mail=OutlookMail(ws)
    try:
        address=recipient(mail,sent)
        result=mail.search(project,project_terms=[],from_date=sent["sent_at"][:10],
                           reply_to=sent["message_id"],limit=100,scan_limit=5000)
        matches=[row for m in result["messages"] if (row:=candidate(m,sent,address))]
        if not reference and not confirm:
            notices=[]
            reports=[m for m in result["messages"] if m.get("direction")=="in" and m.get("reference")
                     and m.get("received_at") and delivery.kind(m) and delivery.linked(m,sent["message_id"])]
            for m in reports[:20]:
                try:
                    if datetime.fromisoformat(m["received_at"])<datetime.fromisoformat(sent["sent_at"]):
                        continue
                except (TypeError,ValueError):
                    continue
                info=mail.read(m["reference"],max_chars=8000)
                if info.get("reference")==m["reference"] and info.get("received_at")==m["received_at"]:
                    if note:=delivery.notice(info,sent["message_id"],address):
                        notices.append(note)
            partial=(not result["complete"] or result["matched"]>100 or len(reports)!=len(notices)
                     or any(n.get("partial") for n in notices))
            if monitor is True:
                with connection(ws.db_path(project)) as db:
                    db.execute("begin immediate")
                    if _context(db,key,package,expected)[1]!=sent:
                        raise ValueError("Отправка изменилась")
                    delivery.record(db,expected,address,notices,partial)
            return dict(address=address,messages=matches,partial=partial,notices=notices)
        row=next((r for r in matches if r["reference"]==reference and r["verified"]),None)
        if not row:
            raise ValueError("Прямой ответ от адресата не найден. Обновите поиск")
        info=mail.read(reference,max_chars=4000)
        if candidate(dict(info,direction="in"),sent,address)!=row:
            raise ValueError("Ответ изменился. Обновите поиск")
        if confirm is not True:
            return dict(**row,body=info.get("body",""),truncated=bool(info.get("next_offset")))
    except OutlookUnavailable as exc:
        raise ValueError("Проверьте доступ к локальному Outlook") from exc
    if _date(received_on)>_date(row["received_at"][:10]):
        raise ValueError("Получение комплекта датировано позже ответа")
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        current,dispatch=_context(db,key,package,expected)
        if dispatch!=sent:
            raise ValueError("Отправка изменилась")
        receipt=_save_receipt(db,key,package,current["revision"],received_on,evidence,incoming,
                              reply=dict(row,parent=sent["message_id"]))
    return dict(package=package,receipt=receipt)
