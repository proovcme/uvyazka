"""Bounded DSN extraction. Only report fields leave the Outlook adapter."""
from email.parser import BytesParser, BytesHeaderParser
from email import policy
from email.errors import MessageError
import re

from .outlook_mail import reply_ids

LIMIT=1024*1024
MAX_ROWS=100
STATUS="message/delivery-status"
HEADERS="text/rfc822-headers"
MESSAGE="message/rfc822"
ACTIONS={"failed":"5","delayed":"4","delivered":"2","relayed":"2","expanded":"2"}


def field(block,key):
    values=block.get_all(key,[])
    return str(values[0]).strip() if len(values)==1 else ""


def row(block,source,index):
    target=field(block,"Final-Recipient").partition(";")[2].strip()
    if not re.fullmatch(r"[^;@\s<>]+@[^;@\s<>]+",target) or len(target)>320:
        target=""
    status=field(block,"Status")
    action=field(block,"Action").lower()
    if not re.fullmatch(r"[245]\.\d{1,3}\.\d{1,3}",status):
        status=""
    if action not in ACTIONS:
        action=""
    ok=bool(target and action and status.startswith(ACTIONS[action]+"."))
    transport,_,detail=field(block,"Diagnostic-Code").partition(";")
    code=re.match(r"\s*(\d{3})\b",detail) if transport.lower()=="smtp" else None
    return dict(recipient=target,action=action,code=status,valid=ok,
                smtp=code[1] if code else "",part=source,index=index)


def split_report(raw,mime,source):
    """Return original identifiers and per-recipient evidence, without quoted text."""
    if mime==STATUS:
        raw=b"Content-Type: message/delivery-status\r\n\r\n"+raw
    if mime==HEADERS:
        return reply_ids(field(BytesHeaderParser().parsebytes(raw),"Message-ID")),[],False
    msg=BytesParser(policy=policy.default).parsebytes(raw)
    ids=[]
    incomplete=False
    if msg.get_content_type()=="multipart/report":
        parts=msg.get_payload()
        if not isinstance(parts,list) or len(parts)<2 or parts[1].get_content_type()!=STATUS:
            return [],[],True
        if len(parts)>2:
            original=parts[2]
            if original.get_content_type()==HEADERS:
                head=BytesHeaderParser().parsebytes(original.get_payload(decode=True) or b"")
                ids=reply_ids(field(head,"Message-ID"))
            elif original.get_content_type()==MESSAGE and original.is_multipart():
                ids=reply_ids(field(original.get_payload(0),"Message-ID"))
            if not ids:
                incomplete=True
        msg=parts[1]
    if msg.get_content_type()!=STATUS:
        return reply_ids(field(msg,"Message-ID")),[],False
    blocks=msg.get_payload()
    if not isinstance(blocks,list) or not blocks:
        return ids,[],True
    if not blocks[0].get("Final-Recipient"):
        ids.extend(reply_ids(field(blocks[0],"Original-Message-ID")))
        blocks=blocks[1:]
    rows=[row(block,source,i) for i,block in enumerate(blocks[:MAX_ROWS],1)]
    return ids,rows,incomplete or not rows or len(blocks)>MAX_ROWS or any(not r["valid"] for r in rows)


def extract(info,attachments,load):
    """load returns bytes or the Message-ID of an embedded MAPI message."""
    from .outlook_delivery import kind
    if kind(info) not in ("failed","report"):
        return
    ids=set()
    rows=[]
    partial=False
    remaining=LIMIT
    for i,attachment in enumerate(attachments):
        if i>=16:
            partial=True
            break
        mime=(attachment.get("mime_type") or "").partition(";")[0].strip().lower()
        embedded=attachment.get("method")==5
        if not embedded and mime not in (STATUS,HEADERS,MESSAGE,"multipart/report"):
            if not (attachment.get("name") or "").lower().endswith(".eml"):
                continue
            mime=MESSAGE
        if not embedded and (attachment.get("size") or 0)>remaining:
            partial=True
            continue
        try:
            raw=load(attachment,remaining)
            if isinstance(raw,str) and embedded:
                ids.update(reply_ids(raw))
                if not reply_ids(raw):
                    partial=True
                continue
            if not isinstance(raw,bytes) or not raw or len(raw)>remaining:
                partial=True
                continue
            remaining-=len(raw)
            original,items,missing=split_report(raw,mime,attachment["number"])
            ids.update(original)
            if missing or len(rows)+len(items)>MAX_ROWS:
                partial=True
            rows.extend(items[:MAX_ROWS-len(rows)])
        except (ValueError,TypeError,IndexError,MessageError,RecursionError,OSError,RuntimeError):
            partial=True
    if ids or rows or partial:
        parents=set(reply_ids(info.get("original_id"))+reply_ids(info.get("in_reply_to")))|ids
        info["dsn"]=dict(rows=rows,original=next(iter(ids)) if len(ids)==1 else "",
                         conflict=len(parents)>1,partial=partial or len(parents)>1)
