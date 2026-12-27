"""Conservative notification hints. A delivery report is never a human receipt."""
from email.parser import HeaderParser
from email.utils import parseaddr
import re

from .outlook_mail import reply_ids


def headers(raw):
    mail=HeaderParser().parsestr((raw or "")[:65536],headersonly=True)
    return dict(auto_submitted=mail.get("Auto-Submitted",""),original_id=mail.get("Original-Message-ID",""),
                report_type=mail.get_param("report-type") or "",failed_to=mail.get("X-Failed-Recipients",""),
                in_reply_to=mail.get("In-Reply-To",""))


def kind(info):
    cls=(info.get("message_class") or "").casefold()
    subject=(info.get("subject") or "").strip().casefold()
    auto=(info.get("auto_submitted") or "").split(";")[0].strip().casefold()
    if cls.endswith(".ndr") or info.get("failed_to"):
        return "failed"
    if cls.startswith("report.") or info.get("report_type") or subject.startswith((
        "undeliverable:", "недоставлено:", "не доставлено:", "delivery status notification",
        "mail delivery failed", "returned mail:", "delivery has failed", "невозможно доставить:")):
        return "report"
    if (auto and auto!="no") or cls.startswith("ipm.note.rules.oof") or subject.startswith((
            "automatic reply:", "auto reply:", "out of office:", "автоответ:", "автоматический ответ:")):
        return "auto"


def linked(info,parent):
    return parent in reply_ids(info.get("in_reply_to")) or (
        bool(kind(info)) and (parent in reply_ids(info.get("original_id"))
                             or parent==(info.get("dsn") or {}).get("original")))


def notice(info,parent,address):
    category=kind(info)
    if not category or not linked(info,parent):
        return
    dsn=info.get("dsn") or {}
    if dsn.get("conflict") or dsn.get("rows") or dsn.get("partial"):
        rows=dsn.get("rows",[])
        relevant=[r for r in rows if r["recipient"].casefold()==address]
        actions={r["action"] for r in relevant}
        conflict=dsn.get("conflict") or len(actions)>1
        verified=bool(relevant) and not conflict and all(r["valid"] for r in relevant)
        code=relevant[0]["code"] if verified and len({r["code"] for r in relevant})==1 else ""
        summary="Разные идентификаторы или статусы. Проверьте отчёт" if conflict else (
            "Отчёт разобран частично" if dsn.get("partial") and not relevant else
            "Нет строки для адресата комплекта" if not relevant else "Проверьте поля отчёта" if not verified else meaning(code))
        return dict(kind=relevant[0]["action"] if verified else "report",recipient=address if relevant else "",
                    code=code,detail=summary,reference=info["reference"],received_at=info["received_at"],
                    message_id=info.get("message_id",""),parent=parent,partial=bool(dsn.get("partial") or conflict),
                    original=dsn.get("original",""),results=[] if dsn.get("conflict") else [
                      dict(r,selected=r["recipient"].casefold()==address,detail=meaning(r["code"]) if r["valid"] else "Проверьте поля")
                      for r in rows])
    body=(info.get("body") or "")[:8000]
    def field(name,part):
        m=re.search(r"(?im)^"+name+r":[ \t]*([^\r\n]+)",part)
        return m[1].strip() if m else ""
    target=info.get("failed_to") or ""
    status=""
    if category!="auto":
        blocks=re.split(r"(?im)(?=^Final-Recipient:)",body)[1:]
        for block in blocks:
            recipient=parseaddr(field("Final-Recipient",block).split(";")[-1])[1]
            if recipient.casefold()!=address:
                continue
            target=recipient
            action=field("Action",block).lower()
            category={"failed":"failed","delayed":"delayed"}.get(action,"report")
            status=field("Status",block)
            break
        else:
            if blocks:
                category="report"
                target=""
            elif category=="failed":
                status=body
    code=re.search(r"\b[245]\.\d{1,3}\.\d{1,3}\b",status)
    code=code[0] if code else ""
    detail=meaning(code)
    if target.strip().casefold()!=address:
        if target:
            category="report"
            detail="В уведомлении указан другой адрес"
            code=""
        target=""
    return dict(kind=category,recipient=target,code=code,detail=detail,reference=info["reference"],
                received_at=info["received_at"],message_id=info.get("message_id",""),parent=parent)


def meaning(code):
    return {"5.1.1":"Адрес не найден","5.2.2":"Ящик переполнен","4.2.2":"Ящик переполнен",
            "5.7.1":"Доставка запрещена","4.4.1":"Нет ответа от сервера"}.get(code,"")


def record(db,letter,address,notices,partial):
    from .core import encode,now
    from .cde_publish import principal
    data=dict(address=address,notices=notices,partial=partial,checked_at=now(),actor=principal())
    db.execute("create table if not exists cde_mail_checks(id integer primary key,letter integer,payload text)")
    db.execute("insert into cde_mail_checks(letter,payload) values (?,?)",(letter,encode(data)))
