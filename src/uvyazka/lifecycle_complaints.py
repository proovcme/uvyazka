"""Incoming complaints. Statements and drafts never count as a sent reply."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
import re

KINDS = dict(complaint="Обращение заказчика", complaint_event="Действие по обращению",
             claim_share="Распределение поставки")
REQUIRED = dict(complaint=["claim_no", "applicant", "event_on", "due_on", "request_text"],
                complaint_event=["response_step", "event_on", "sequence", "assessment"],
                claim_share=["quantity", "unit"])
FIELDS = {k: set(v) for k, v in REQUIRED.items()}
FIELDS["complaint"].update(("letter_no","letter_on"))
FIELDS["complaint_event"].update(("next_step","reply_to_no","reply_to_on"))
LABELS = dict(applicant="Заявитель", request_text="Ожидаемый результат",
              response_step="Этап обращения", next_step="Следующее действие",
              letter_no="Номер письма заявителя", letter_on="Дата письма заявителя",
              reply_to_no="На № в ответе", reply_to_on="Дата после «от» в ответе")
OPTIONS = dict(response_step=("acknowledge", "investigate", "reply_draft", "reply_sent",
                              "decline", "accept", "implement", "close_case", "reopen_case"))
HINTS = dict(complaint="Выберите входящее письмо Outlook или документ регистрации. Укажите срок ответа и требование заявителя.",
             complaint_event="Свяжите с обращением и последним действием. Для отправки приложите подтверждающий документ и укажите проверяющего. Для разбора можно добавить реплики совещаний.",
             claim_share="Выберите одну претензию поставщику и одну новую партию. Укажите долю в единицах партии и документ. Для поштучного учёта отметьте паспорта. Свяжите распределение со сверкой восполнения.")


def validate(row):
    for field in ("letter_on","reply_to_on"):
        if field in row and (not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", row[field]) or not date.fromisoformat(row[field])):
            raise ValueError("Укажите дату письма ГГГГ-ММ-ДД")
    if row["kind"] == "complaint" and row["due_on"] < row["event_on"]:
        raise ValueError("Срок ответа раньше получения обращения")
    if row["kind"] == "complaint_event":
        if row["response_step"] not in {"reply_draft", "reply_sent"} and ("reply_to_no" in row or "reply_to_on" in row):
            raise ValueError("Ссылку на исходное письмо указывают у ответа или его черновика")
        if not re.fullmatch("[1-9][0-9]{0,5}", row["sequence"]):
            raise ValueError("Укажите положительный номер события за день")
        if row["response_step"] in {"decline", "reopen_case"} and not row.get("next_step"):
            raise ValueError("Укажите следующее действие по открытому обращению")
    if row["kind"] == "claim_share" and Decimal(row["quantity"]) <= 0:
        raise ValueError("Укажите положительную долю поставки")


# Status changes require a separate record of each fact, in chronological order.
TRANSITIONS = {
    "acknowledge": ({"received"}, "review"),
    "investigate": ({"review", "declined", "draft"}, "review"),
    "reply_draft": ({"review", "declined", "draft"}, "draft"),
    "reply_sent": ({"review", "declined", "draft"}, "answered"),
    "accept": ({"answered"}, "accepted"),
    "decline": ({"answered"}, "declined"),
    "implement": ({"accepted"}, "implemented"),
    "close_case": ({"implemented"}, "closed"),
    "reopen_case": ({"closed"}, "review"),
}


def trace(rows, ids, one, refs, stale, flag, unique):
    events = defaultdict(list)
    result = {}
    for key in ids:
        if rows[key]["kind"] == "complaint_event":
            events[one(key, "complaint", "Обращение заказчика")].append(key)
    for key in ids:
        ticket = rows[key]
        if ticket["kind"] != "complaint":
            continue
        unique("complaint", ticket["claim_no"])
        ordered = sorted(events[key], key=lambda k: (rows[k]["event_on"], int(rows[k]["sequence"])))
        state = "received"
        previous = sent = None
        references = {}
        invalid = False
        for uid in [key, *ordered]:
            r = rows[uid]
            mail = any(a.get("channel") == "outlook" for a in r.get("communications", []))
            if uid == key:
                if bool(r.get("letter_no")) != bool(r.get("letter_on")):
                    flag(uid, "Укажите оба реквизита письма заявителя")
                if r.get("letter_on","") > r["event_on"]:
                    flag(uid, "Дата письма позже даты регистрации")
                if not (mail or r.get("document")) or not r.get("owner") or uid in stale:
                    flag(uid, "Проверьте входящее письмо или регистрацию обращения и ответственного")
                    invalid = True
                continue
            step = r["response_step"]
            if r["event_on"] < ticket["event_on"]:
                raise ValueError("Действие раньше получения обращения")
            if previous and (r["event_on"], r["sequence"]) == (rows[previous]["event_on"], rows[previous]["sequence"]):
                raise ValueError("Повтор номера события обращения за день")
            if refs(uid, "complaint_event") != ([previous] if previous else []):
                raise ValueError("Свяжите действие с последним событием этого обращения")
            previous = uid
            if step in {"reply_draft", "reply_sent"} and any(
                    (ticket.get("letter_no"), ticket.get("letter_on"), r.get("reply_to_no"), r.get("reply_to_on"))):
                source = (ticket.get("letter_no"), ticket.get("letter_on"))
                quoted = (r.get("reply_to_no"), r.get("reply_to_on"))
                if not all((*source, *quoted)) or uid in stale:
                    references[uid] = "unknown"
                    flag(uid, "Сверьте номер и дату исходного письма с ответом")
                elif source != quoted:
                    references[uid] = "conflict"
                    flag(uid, "Ответ ссылается на другие реквизиты письма заявителя")
                else:
                    references[uid] = "match"
            allowed, target = TRANSITIONS[step]
            if uid in stale or not r.get("owner"):
                flag(uid, "Перепроверьте основания и ответственного за действие")
                invalid = True
            if invalid:
                continue
            if state not in allowed:
                flag(uid, "Этап не подтверждён предыдущими действиями по обращению")
                invalid = True
                continue
            if step == "reply_sent" and not (r.get("document") and r.get("reviewer")):
                flag(uid, "Ответ остаётся черновиком до подтверждения отправки документом и проверяющим")
                state = "draft"
                continue
            if step == "reply_sent" and references.get(uid, "match") != "match":
                invalid = True
                continue
            if step in {"acknowledge", "decline", "accept"} and not (mail or r.get("document")):
                flag(uid, "Нужно письмо или документ, подтверждающий действие")
                invalid = True
                continue
            if step in {"implement", "close_case", "reopen_case"} and not (r.get("document") and r.get("reviewer")):
                flag(uid, "Нужны документ и проверяющий")
                invalid = True
                continue
            if step == "reply_sent" and not sent:
                sent = uid
                if r["event_on"] > ticket["due_on"]:
                    flag(uid, "Ответ отправлен позже согласованного срока")
            state = target
        if invalid:
            state = "recheck"
        if state != "closed":
            flag(key, "Обращение открыто · проверьте следующее действие")
        next_steps = [name for name, (allowed, _) in TRANSITIONS.items() if state in allowed]
        result[key] = dict(events=ordered, status=state, first_reply=sent, last=previous, next_steps=next_steps)
        if references:
            result[key]["references"] = references
    return result
