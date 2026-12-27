"""Observations about a segregated quantity. No disposition is inferred from a repair."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
import re

KINDS = dict(batch_hold="Несоответствие партии", hold_action="Действие по несоответствию")
FIELDS = {
    "batch_hold": {"event_on", "sequence", "quantity", "unit", "location", "route", "isolation", "label_no", "assessment", "cause_code"},
    "hold_action": {"event_on", "sequence", "measure", "assessment", "finding", "method", "due_on", "indicator"},
}
OPTIONS = dict(route=("segregate", "direct_return"),
               measure=("prohibit", "custody", "claim", "sample_record", "correction", "retest",
                        "restore", "supplier_return", "cause", "prevention", "effectiveness"))
LABELS = dict(route="Действие при выявлении", isolation="Место изоляции", label_no="Номер ярлыка",
              measure="Действие по несоответствию")
REQUIRED = dict(batch_hold=["event_on","sequence","quantity","unit","location","route","assessment"],
                hold_action=["event_on","sequence","measure","assessment"])
HINTS = dict(batch_hold="Отметьте одну партию и приложите акт. Укажите количество с общей судьбой и склад, откуда его изъяли. Для разных решений создайте отдельные записи.",
             hold_action="Отметьте несоответствие и предыдущие основания этого случая. Укажите документ действия. Для повторного контроля нужны метод и результат. Для возврата в остаток нужны положительный контроль и проверяющий.")


def validate(row):
    if not re.fullmatch("[1-9][0-9]{0,5}",row["sequence"]):
        raise ValueError("Укажите положительный номер события за день")
    if row["kind"] == "batch_hold":
        if Decimal(row["quantity"]) <= 0:
            raise ValueError("Укажите положительное количество")
        if row["route"] == "direct_return" and row.get("isolation"):
            raise ValueError("При немедленном возврате не указывайте место изоляции")
    elif row["measure"] != "prevention" and (row.get("indicator") or row.get("due_on")):
        raise ValueError("Критерий и срок относятся к корректирующему действию")
    elif row["measure"] != "retest" and row.get("finding"):
        raise ValueError("Результат контроля указывают у повторной проверки")


def moment(row):
    return row["event_on"], int(row["sequence"])


def process(rows, parents, key, actions, problems, flag):
    """A later action never retroactively changes the state on an earlier day."""
    record = rows[key]
    direct = record["route"] == "direct_return"
    state = "returned" if direct else "held"
    last_control = fixed = ban = None
    papers = defaultdict(list)
    release = returned = None
    if not direct:
        if not record.get("label_no"):
            flag(key, "Укажите номер ярлыка несоответствия")
        if not record.get("isolation") or record["isolation"].strip().casefold() == record["location"].strip().casefold():
            flag(key, "Уточните отдельное место изоляции")
    elif not record.get("reviewer"):
        flag(key, "Уточните ответственное лицо при возврате поставщику")
    for uid in actions:
        r = rows[uid]
        what = r["measure"]
        refs = [k for k in parents[uid] if rows[k]["kind"] == "hold_action"]
        if any(k not in actions for k in refs):
            raise ValueError("Выбрано действие по другому несоответствию")
        if moment(r) <= moment(record) or any(moment(r) <= moment(rows[k]) for k in refs):
            raise ValueError("Событие должно следовать за своими основаниями")
        if what in {"restore","supplier_return","prohibit"} and not r.get("reviewer"):
            flag(uid, "Укажите лицо, принявшее решение")
        if what in {"supplier_return","correction","retest","restore"} and state in {"returned","restored"}:
            raise ValueError("Количество уже возвращено. Для нового случая создайте отдельную запись")
        if what == "prohibit":
            if state == "restored":
                raise ValueError("После возврата в остаток зарегистрируйте новый случай")
            ban = uid
        elif what == "supplier_return":
            state, returned = "returned", uid
        elif what == "correction":
            state, fixed, last_control = "corrected", uid, None
        elif what == "retest":
            last_control = uid
            if not fixed or fixed not in refs or fixed in problems:
                flag(uid, "Свяжите проверку с подтверждённым исправлением")
            if not r.get("method") or not r.get("finding"):
                flag(uid, "Укажите метод и результат повторного контроля")
            state = "verified" if uid not in problems and r.get("finding") == "conforms" else "held"
        elif what == "restore":
            if (state != "verified" or not last_control or last_control not in refs or not ban
                    or ban not in refs or {key, ban, uid, last_control}.intersection(problems)):
                flag(uid, "Нужны действующий запрет, последний положительный контроль и документ решения")
            else:
                state, release = "restored", uid
        elif what in {"prevention", "effectiveness"}:
            needed = "cause" if what == "prevention" else "prevention"
            if not any(k in refs and k not in problems for k in papers[needed]):
                flag(uid, "Привяжите анализ причины" if needed == "cause" else "Привяжите корректирующее действие")
        papers[what].append(uid)
    missing = []
    for kind, title in (("prohibit","запрет передачи"), ("claim","претензия"),
                        ("custody","сохранная расписка"), ("sample_record","акт отбора")):
        if not any(k not in problems for k in papers[kind]):
            missing.append(title)
    if missing:
        flag(key, "Проверьте комплект документов · " + ", ".join(missing))
    if state not in {"returned","restored"}:
        flag(key, {"corrected":"После исправления нужен повторный контроль",
                   "verified":"Нет подтверждённого решения о возврате в остаток"}.get(state,"Количество остаётся в изоляции"))
    if papers["prevention"] and not any(k not in problems and papers["prevention"][-1] in parents[k]
                                         for k in papers["effectiveness"]):
        flag(key, "Проверить результативность последнего корректирующего действия")
    return dict(actions=actions, state=state, missing=missing, release=release, returned=returned,
                recheck=bool(problems.intersection([key,*actions])))


def movements(rows, batch, entry, flag, through=None):
    """Replay the same actions for the current plan and a close-of-day view."""
    receipt = rows[batch]
    def include(uid):
        return not through or rows[uid]["event_on"] <= through
    ledger = {k: ("stock",k) for k in entry["movements"] if include(k)}
    for k,case in entry.get("cases",{}).items():
        if include(k):
            ledger[k] = (rows[k]["route"],k)
            for field in ("release","returned"):
                action = case[field]
                if action and include(action):
                    ledger[action] = (field,k)
    if (through and receipt["received_on"] > through) or "quantity" not in receipt or any(
            rows[k]["unit"] != receipt["unit"] for _,k in ledger.values()):
        return dict(balances=None, issued=None, isolated=None, sent_back=None)
    stock = defaultdict(Decimal)
    stock[receipt["location"]] = Decimal(receipt["quantity"])
    issued = isolated = sent = Decimal(0)
    for uid in sorted(ledger, key=lambda x: moment(rows[x])):
        action, key = ledger[uid]
        r = rows[key]
        amount, location = Decimal(r["quantity"]), r["location"]
        op = r["operation"] if action == "stock" else action
        if op == "returned":
            isolated -= amount
            sent += amount
        elif op == "release":
            isolated -= amount
            stock[location] += amount
        elif op == "return":
            issued -= amount
            stock[location] += amount
            if issued < 0:
                flag(uid,"Возвращено больше, чем выдано по партии")
        else:
            stock[location] -= amount
            if stock[location] < 0:
                flag(uid,"Недостаточный остаток партии · "+location)
            if op == "transfer":
                stock[r["destination"]] += amount
            elif op == "segregate":
                isolated += amount
            elif op == "direct_return":
                sent += amount
            else:
                issued += amount
    return dict(balances={k:format(v,"f") for k,v in stock.items()}, issued=format(issued,"f"),
                isolated=format(isolated,"f"), sent_back=format(sent,"f"))


def stock_at(workspace, project_id, plan_id, revision, through):
    """Reconstruct movements up to a date using evidence of the requested version."""
    from .lifecycle import Lifecycle
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", through) or not date.fromisoformat(through):
        raise ValueError("Укажите дату в формате ГГГГ-ММ-ДД")
    data = Lifecycle(workspace, project_id, plan_id).read(revision)
    if not data["report"]:
        raise ValueError("Выберите сохранённую версию")
    rows = data["snapshot"]["rows"]
    result = {}
    for batch, entry in data["report"].get("supply", {}).get("batches", {}).items():
        issues = []
        def flag(key, message):
            issues.append(dict(id=key,message=message))
        counts = movements(rows,batch,entry,flag,through)
        related = [batch, *entry["movements"], *entry.get("cases",{})]
        for case in entry.get("cases",{}).values():
            related.extend(case["actions"])
        stale = [k for k in related if k in data["report"]["stale"] and rows[k].get("event_on","")<=through]
        result[batch] = dict(**counts, issues=issues, stale=stale, unit=rows[batch]["unit"],
                             arrived=rows[batch]["received_on"]<=through)
    return dict(project_id=project_id, plan_id=plan_id, revision=data["snapshot"]["revision"],
                through=through, batches=result,
                warning="Движения на конец дня по выбранной версии. Спорные записи учтены. Выдачу подтверждает отдельное решение.")
