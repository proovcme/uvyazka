"""Trace defects and replenishment without mutating stock or authorizing a release."""
from collections import defaultdict
from decimal import Decimal

KINDS = dict(service_issue="Дефект после монтажа", consumer_notice="Уведомление потребителя",
             replacement="Восполнение по претензии")
REQUIRED = dict(service_issue=["event_on", "assessment"], consumer_notice=["event_on", "recipient"],
                replacement=["claim_no", "due_on", "event_on"])
FIELDS = {k: set(v) for k, v in REQUIRED.items()}
FIELDS["service_issue"].add("cause_code")
FIELDS["replacement"].add("assessment")
LABELS = dict(cause_code="Код причины", recipient="Кого уведомили", claim_no="Номер претензии",
              indicator="Критерий результативности")
HINTS = dict(service_issue="Выберите паспорт одного экземпляра. Укажите дату обнаружения и описание дефекта.",
             consumer_notice="Выберите один дефект и приложите подтверждение передачи сообщения. Отправки из системы нет.",
             replacement="Выберите действие «Претензия» по возврату и поступившие взамен партии целиком. Укажите дату сверки и согласованный срок восполнения. Решение специалиста запишите в оценке.")


def analyse(rows, ids, supply, one, refs, has_record, flag, norm):
    batches = supply["batches"]
    purchases = supply["purchases"]
    issues, replacements, reviews = {}, {}, {}
    notices = defaultdict(list)
    cases = {}
    groups = defaultdict(list)
    for batch, entry in batches.items():
        for key, case in entry.get("cases", {}).items():
            cases[key] = (batch, case)
            if rows[key].get("cause_code"):
                groups[entry["spec"], norm(rows[key]["cause_code"])].append(key)
    for uid in ids:
        r = rows[uid]
        if r["kind"] == "consumer_notice":
            issue = one(uid, "service_issue", "Дефект после монтажа")
            notices[issue].append(uid)
            if r["event_on"] < rows[issue]["event_on"]:
                flag(uid, "Сообщение датировано раньше обнаружения дефекта")

    shares, allocated, marked = {}, defaultdict(Decimal), set()
    for uid in ids:
        if rows[uid]["kind"] != "claim_share":
            continue
        claim = one(uid, "hold_action", "Претензия")
        delivery = one(uid, "delivery", "Партия поставки")
        if rows[claim]["measure"] != "claim":
            raise ValueError("Для распределения выберите действие «Претензия»")
        row, receipt = rows[uid], rows[delivery]
        if row["unit"] != receipt["unit"]:
            raise ValueError("Единица распределения отличается от партии")
        qty = Decimal(row["quantity"])
        allocated[delivery] += qty
        if "quantity" in receipt and allocated[delivery] > Decimal(receipt["quantity"]):
            raise ValueError("Сумма распределений превышает размер партии")
        serials = refs(uid, "serial_item")
        if serials and (receipt["unit"] not in ("шт", "шт.") or len(serials) != qty):
            raise ValueError("Количество паспортов должно совпадать с долей в штуках")
        for serial in serials:
            if supply["serials"][serial]["batch"] != delivery:
                raise ValueError("Паспорт относится к другой партии")
            identity = (norm(rows[serial]["manufacturer"]), norm(rows[serial]["serial_no"]))
            if identity in marked:
                raise ValueError("Заводской номер уже распределён")
            marked.add(identity)
        shares[uid] = dict(claim=claim, batch=delivery, serials=serials)
    linked_shares = set()
    used = set()
    claims = set()
    for uid in ids:
        r = rows[uid]
        if r["kind"] == "service_issue":
            serial = one(uid, "serial_item", "Паспорт экземпляра")
            item = supply["serials"][serial]
            batch = item["batch"]
            if r.get("cause_code"):
                groups[batches[batch]["spec"], norm(r["cause_code"])].append(uid)
            installed = item["installations"]
            if len(installed) != 1 or not has_record(serial):
                flag(uid, "Уточните место монтажа экземпляра")
            for key in installed:
                if rows[key]["event_on"] > r["event_on"]:
                    flag(uid, "Дата дефекта раньше монтажа")
                for target in (key, supply["installations"][key]["work"]):
                    flag(target, "Проверить дефект экземпляра № " + rows[serial]["serial_no"])
            recorded = any(has_record(n) and rows[n]["event_on"] >= r["event_on"] for n in notices[uid])
            if not recorded:
                flag(uid, "Проверьте уведомление потребителя")
            issues[uid] = dict(serial=serial, batch=batch, installations=installed,
                               notices=notices[uid], recorded=recorded)
        elif r["kind"] == "replacement":
            claim = one(uid, "hold_action", "Претензия")
            if rows[claim]["measure"] != "claim":
                raise ValueError("Для восполнения выберите действие «Претензия»")
            key = one(claim, "batch_hold", "Несоответствие партии")
            batch, case = cases[key]
            if case["state"] != "returned":
                raise ValueError("Восполнение возможно после возврата поставщику")
            returned = case["returned"] or key
            start = max(rows[claim]["event_on"], rows[returned]["event_on"])
            if r["event_on"] < start:
                raise ValueError("Дата сверки раньше возврата или претензии")
            if r["due_on"] < rows[claim]["event_on"]:
                flag(uid, "Срок восполнения раньше даты претензии")
            original = batches[batch]
            contracts = purchases[original["purchase"]]["contracts"]
            if len(contracts) != 1:
                raise ValueError("Уточните договор исходной поставки")
            identity = (contracts[0], norm(r["claim_no"]))
            if key in claims or identity in claims:
                raise ValueError("Повтор восполнения по возврату или номеру претензии")
            claims.update([key, identity])
            deliveries = refs(uid, "delivery")
            parts = refs(uid, "claim_share")
            sources = {d: d for d in deliveries}
            if allocated.keys() & sources.keys():
                raise ValueError("Партию нельзя зачесть целиком и по долям")
            for part in parts:
                share = shares[part]
                if share["claim"] != claim or part in linked_shares:
                    raise ValueError("Доля относится к другой претензии или уже использована")
                if share["batch"] in sources:
                    raise ValueError("Для одной претензии объедините доли партии в одну запись")
                linked_shares.add(part)
                sources[share["batch"]] = part
                deliveries.append(share["batch"])
            unit = rows[key]["unit"]
            quantity = Decimal(0)
            unknown = unit != rows[batch]["unit"] or batches[batch]["sent_back"] is None
            late = []
            evidence = [key, returned, claim, batch, contracts[0], uid, *deliveries, *parts]
            for part in parts:
                evidence.extend(shares[part]["serials"])
            if not all(has_record(k) for k in evidence):
                flag(uid, "Перепроверьте документы возврата, претензии и поставки")
                unknown = True
            for other in deliveries:
                new = batches[other]
                record = rows[other]
                if other == batch or sources[other] in used:
                    raise ValueError("Партию нельзя зачесть повторно или в счёт собственного возврата")
                used.add(sources[other])
                if (new["spec"] != original["spec"] or purchases[new["purchase"]]["contracts"] != contracts
                        or norm(record["supplier"]) != norm(rows[batch]["supplier"]) or record["unit"] != unit):
                    raise ValueError("Сверьте позицию, договор, поставщика и единицу восполнения")
                if not start <= record["received_on"] <= r["event_on"]:
                    raise ValueError("Поступление должно быть между возвратом с претензией и датой сверки")
                if record["received_on"] > r["due_on"]:
                    late.append(other)
                if "quantity" in record:
                    quantity += Decimal(rows[sources[other]]["quantity"])
                else:
                    unknown = True
            remaining = None if unknown else Decimal(rows[key]["quantity"]) - quantity
            overdue = r["event_on"] > r["due_on"] and remaining is not None and remaining > 0
            if unknown:
                flag(uid, "Недостаточно данных для сверки восполнения")
            elif remaining != 0:
                flag(uid, "Ожидается восполнение" if remaining > 0 else "Поступило больше возвращённого количества")
            if overdue or late:
                flag(uid, "Нарушен согласованный срок восполнения")
            if not r.get("reviewer") or not r.get("assessment"):
                flag(uid, "Нужно решение специалиста по претензии")
            replacements[uid] = dict(claim=claim, case=key, batch=batch, returned=returned, deliveries=deliveries,
                                     received=None if unknown or not deliveries else format(quantity, "f"),
                                     remaining=None if unknown else format(remaining, "f"), late=late, overdue=overdue)
            if parts:
                replacements[uid]["shares"] = parts

    for uid in sorted(shares.keys() - linked_shares):
        flag(uid, "Свяжите распределение со сверкой восполнения по этой претензии")

    for (spec, code), keys in groups.items():
        keys.sort(key=lambda k: (rows[k]["event_on"], k))
        for key in keys:
            if key not in cases:
                continue
            actions = cases[key][1]["actions"]
            for uid in actions:
                r = rows[uid]
                if r["measure"] != "prevention":
                    continue
                if not r.get("indicator") or not r.get("due_on") or r["due_on"] < r["event_on"]:
                    flag(uid, "Укажите критерий и срок проверки после выполнения меры")
                later = [k for k in keys if rows[k]["event_on"] > r["event_on"]]
                decisions = [k for k in actions if rows[k]["measure"] == "effectiveness"
                             and uid in refs(k, "hold_action") and has_record(k) and rows[k].get("reviewer")]
                if later and not any(rows[d]["event_on"] >= rows[later[-1]]["event_on"] for d in decisions):
                    flag(uid, "Повтор после выполнения меры · проверьте результативность")
                if not decisions:
                    flag(uid, "Нужна документированная оценка специалиста")
                elif r.get("due_on") and rows[decisions[0]]["event_on"] > r["due_on"]:
                    flag(uid, "Результативность проверена позже заданного срока")
                reviews[uid] = dict(spec=spec, case=key, code=code, occurrences=keys, later=later, decisions=decisions)
    if issues or replacements or reviews or shares:
        supply["aftercare"] = dict(issues=issues, replacements=replacements, reviews=reviews)
        if shares:
            supply["aftercare"]["shares"] = shares
