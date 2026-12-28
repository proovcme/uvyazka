"""Procurement and receipt records scoped to a version of one project plan."""
from collections import defaultdict
from decimal import Decimal
import re

from . import lifecycle_holds as holds
from . import lifecycle_claims as claims
from . import lifecycle_complaints as complaints
from . import lifecycle_records as paperwork

KINDS = dict(spec_item="Позиция спецификации", purchase="Позиция лота", delivery="Партия поставки",
             verification_plan="Перечень верификации", supply_doc="Документ партии",
             inspection="Входной контроль", stock="Движение партии", catalog_item="Исполнение в каталоге",
             serial_item="Паспорт экземпляра", installation="Установленный экземпляр")
FIELDS = {
    "catalog_item": {"manufacturer","model","execution","edition","condition"},
    "serial_item": {"manufacturer","model","execution","serial_no","condition"},
    "installation": {"tag","location","event_on"},
    "spec_item": {"spec_no","section","position","manufacture","model","product_code","supplier",
                  "quantity","unit","mass","remark"},
    "purchase": {"lot_no","quantity","unit","due_on"},
    "delivery": {"batch_no","supplier","received_on","location","quantity","unit","model"},
    "verification_plan": {"control_mode","norm_ref","method","check_point","sample_count",
                          "decision_rule","instrument","marking","resource_limit","event_on"},
    "supply_doc": {"purpose","event_on","missing_docs","norm_ref","sample_id"},
    "inspection": {"event_on","control_mode","finding","method","assessment"},
    "stock": {"event_on","sequence","operation","location","destination","quantity","unit"},
}
OPTIONS = {"manufacture": ("standard","custom","imported"),
           "control_mode": ("full","sampling"), "finding": ("conforms","nonconforming","inconclusive"),
           "purpose": ("quality","exception","sample","release","ban"),
           "operation": ("transfer","issue","return")}
REQUIRED = {"spec_item": ["spec_no","unit"], "purchase":["lot_no","unit"],
            "catalog_item":["manufacturer","model","edition"], "serial_item":["manufacturer","model","serial_no"],
            "installation":["tag","location","event_on"],
            "verification_plan":["control_mode","norm_ref","check_point","method","decision_rule","event_on"],
            "delivery":["batch_no","received_on","supplier","location","unit"],
            "inspection":["event_on","finding","control_mode","assessment"],
            "supply_doc":["purpose","event_on"], "stock":["event_on","sequence","operation","location","quantity","unit"]}
LABELS = dict(spec_no="Обозначение спецификации",section="Раздел",position="Позиция",manufacture="Изготовление",
              manufacturer="Изготовитель",model="Марка",execution="Исполнение",edition="Выпуск каталога",
              serial_no="Заводской номер",tag="Монтажное обозначение",condition="Условия применения",
              check_point="Свойство и точка контроля",sample_count="Минимум образцов",
              decision_rule="Критерий и правило решения",instrument="Средства контроля",
              marking="Указания по маркировке",resource_limit="Допустимый расход ресурса",
              product_code="Код продукции",supplier="Поставщик",quantity="Количество",unit="Единица",
              mass="Масса единицы с единицей измерения",remark="Примечание",
              lot_no="Номер лота",due_on="План поставки",batch_no="Номер партии",received_on="Дата поступления",
              location="Место хранения",purpose="Назначение документа",event_on="Дата события",
              missing_docs="Недостающие документы",norm_ref="Нормативный документ",sample_id="Обозначение пробы",
              control_mode="Охват контроля",finding="Результат контроля",assessment="Результаты и обоснование",
              method="Метод и критерии контроля",sequence="Порядок в течение дня",operation="Операция",
              destination="Куда перемещено")
HINTS = dict(spec_item="Укажите обозначение спецификации и ссылку на лист и строку. Можно связать с оборудованием.",
             catalog_item="Привяжите строку спецификации и страницу каталога конкретного выпуска.",
             serial_item="Отметьте партию и исполнение в каталоге. Укажите реквизиты паспорта данного экземпляра.",
             installation="Выберите паспорт экземпляра, операцию выдачи и монтажную работу. Привяжите исполнительный документ. Испытание можно связать с этой записью.",
             verification_plan="Свяжите с позицией спецификации. Укажите редакцию перечня, дату и лицо, утвердившее её, в реквизитах и поле проверяющего.",
             purchase="Выберите одну позицию спецификации. Для заказанной позиции отметьте договор.",
             delivery="Выберите одну позицию лота. Привяжите документ о поступлении.",
             supply_doc="Для паспорта, акта или пробы выберите партию. Для передачи или запрета выберите входной контроль.",
             inspection="Отметьте партию, перечень верификации и документы партии. Для выборочного контроля добавьте акт отбора с обозначением пробы.",
             stock="Выберите партию. Для выдачи дополнительно отметьте документ о передаче. При возврате укажите склад назначения.")


KINDS.update(holds.KINDS)
FIELDS.update(holds.FIELDS)
OPTIONS.update(holds.OPTIONS)
REQUIRED.update(holds.REQUIRED)
LABELS.update(holds.LABELS)
HINTS.update(holds.HINTS)
KINDS.update(claims.KINDS)
FIELDS.update(claims.FIELDS)
REQUIRED.update(claims.REQUIRED)
LABELS.update(claims.LABELS)
HINTS.update(claims.HINTS)
KINDS.update(complaints.KINDS)
FIELDS.update(complaints.FIELDS)
REQUIRED.update(complaints.REQUIRED)
LABELS.update(complaints.LABELS)
HINTS.update(complaints.HINTS)
OPTIONS.update(complaints.OPTIONS)
KINDS.update(paperwork.KINDS)
FIELDS.update(paperwork.FIELDS)
REQUIRED.update(paperwork.REQUIRED)
LABELS.update(paperwork.LABELS)
HINTS.update(paperwork.HINTS)
OPTIONS.update(paperwork.OPTIONS)
for _kind in ("batch_hold", "service_issue"):
    FIELDS[_kind] = FIELDS[_kind] | {"incident_ref","prevention_ref"}
LABELS["prevention_ref"] = "Связанная мера в другом плане"
LABELS["incident_ref"] = "Номер события в проекте (общий для всех планов)"


def validate_card(row):
    kind = row["kind"]
    if "prevention_ref" in row:
        if not re.fullmatch(r"[\w.-]{1,80}/[\w.-]{1,80}",row["prevention_ref"]):
            raise ValueError("Выберите меру в формате план/запись")
        if not row.get("cause_code") or not row.get("incident_ref"):
            raise ValueError("Укажите общий номер события и код причины для связи с мерой")
    if kind not in KINDS:
        return
    for field in REQUIRED[kind]:
        if not row.get(field):
            raise ValueError("Заполните поле «"+LABELS[field]+"»")
    for field in FIELDS[kind] - {"assessment","method","remark","missing_docs","norm_ref"}:
        if len(row.get(field,""))>160:
            raise ValueError("Сократите поле «"+LABELS.get(field,field)+"» до 160 знаков")
    if kind in holds.KINDS:
        holds.validate(row)
    if kind in complaints.KINDS:
        complaints.validate(row)
    if kind in paperwork.KINDS:
        paperwork.validate(row)
    if kind=="stock":
        if not re.fullmatch("[1-9][0-9]{0,5}",row["sequence"]) or Decimal(row["quantity"])<=0:
            raise ValueError("Укажите положительный номер операции и количество")
        if row["operation"]=="transfer":
            if not row.get("destination") or norm(row["location"])==norm(row["destination"]):
                raise ValueError("Укажите разные места хранения")
        elif row.get("destination"):
            raise ValueError("Поле «Куда перемещено» используется только для перемещения между складами")
    if "sample_count" in row and not re.fullmatch("[1-9][0-9]{0,5}",row["sample_count"]):
        raise ValueError("Для выборки задайте целое положительное число образцов")


def norm(s):
    return " ".join(s.casefold().split())


def total(rows, keys, unit):
    if not keys or any("quantity" not in rows[k] or rows[k]["unit"]!=unit for k in keys):
        return None
    return format(sum(Decimal(rows[k]["quantity"]) for k in keys),"f")


def difference(a,b):
    if a is not None and b is not None:
        return format(Decimal(a)-Decimal(b),"f")


def analyse_supply(rows, parents, order, stale, report_issue, external=None):
    """No receipt, inspection finding or stock event grants a release."""
    ids = [k for k in order if rows[k]["kind"] in KINDS]
    if not ids:
        return None
    specs, purchases, batches, lots = {}, {}, {}, {}
    linked, inspections, movements, docs = {}, {}, defaultdict(list), defaultdict(list)
    identities = set()
    problems = set(stale)

    def flag(key,message):
        problems.add(key)
        report_issue(key,message)

    def refs(uid,kind):
        return [k for k in parents[uid] if rows[k]["kind"]==kind]

    def one(uid,kind,label):
        links = refs(uid,kind)
        if len(links)!=1:
            raise ValueError(rows[uid]["title"]+" · выберите одно основание «"+label+"»")
        return links[0]

    def unique(kind,*values):
        key = (kind,*(norm(x) for x in values))
        if key in identities:
            raise ValueError("Повтор записи · "+KINDS[kind])
        identities.add(key)

    def has_record(uid):
        return bool(rows[uid].get("document") and rows[uid].get("owner") and uid not in stale)

    plans, catalogs, serials, installations = {}, {}, {}, {}
    cases, followup = defaultdict(list), defaultdict(list)
    identifiers, places = defaultdict(list), defaultdict(list)
    for uid in ids:
        r = rows[uid]
        kind = r["kind"]
        if not r.get("owner"):
            problems.add(uid)
        if kind not in {"purchase","complaint","complaint_event","attachment_check"} and not r.get("document"):
            flag(uid,"Указать документ и адрес записи")
        if kind in {"spec_item","purchase","delivery"} and "quantity" not in r:
            flag(uid,"Уточнить количество")
        if kind=="spec_item":
            locator = r.get("document",{}).get("locator","")
            if locator:
                unique(kind,r["spec_no"],r.get("section",""),locator)
            if r.get("manufacture")=="custom" and (r.get("model") or r.get("product_code")):
                flag(uid,"Сверить заполнение марки и кода для индивидуального изготовления")
            specs[uid] = dict(purchases=[],deliveries=[])
        elif kind=="catalog_item":
            spec = catalogs[uid] = one(uid,"spec_item","Позиция спецификации")
            if norm(r["model"])!=norm(rows[spec].get("model","")):
                flag(uid,"Уточнить соответствие марки каталога спецификации и основание замены")
        elif kind=="serial_item":
            batch = one(uid,"delivery","Партия поставки")
            catalog = one(uid,"catalog_item","Исполнение в каталоге")
            if catalogs[catalog]!=batches[batch]["spec"]:
                raise ValueError("Каталог относится к другой позиции спецификации")
            serials[uid] = dict(batch=batch,catalog=catalog,installations=[])
            identifiers[norm(r["manufacturer"]),norm(r["serial_no"])].append(uid)
            for name in ("manufacturer","model","execution","condition"):
                if not r.get(name) or not rows[catalog].get(name):
                    flag(uid,"Уточнить в паспорте и каталоге · "+LABELS[name])
                elif norm(r[name])!=norm(rows[catalog][name]):
                    flag(uid,"Расхождение с каталогом · "+LABELS[name])
            if norm(r["model"])!=norm(rows[batch].get("model","")):
                flag(uid,"Сверить марку в паспорте и партии")
        elif kind=="installation":
            serial = one(uid,"serial_item","Паспорт экземпляра")
            issue = one(uid,"stock","Выдача")
            work = one(uid,"work","Работа")
            batch = serials[serial]["batch"]
            if rows[issue]["operation"]!="issue" or batch not in parents[issue]:
                raise ValueError("Выберите выдачу именно этой партии")
            if r["event_on"]<rows[issue]["event_on"]:
                flag(uid,"Монтаж раньше выдачи")
            serials[serial]["installations"].append(uid)
            places[norm(r["location"]),norm(r["tag"])].append(uid)
            installations[uid] = dict(serial=serial,issue=issue,work=work,tests=[])
        elif kind=="purchase":
            spec = one(uid,"spec_item","Позиция спецификации")
            unique(kind,r["lot_no"],spec)
            lot = norm(r["lot_no"])
            lots.setdefault(lot,dict(number=r["lot_no"],items=[]))["items"].append(uid)
            contracts = refs(uid,"contract")
            if len(contracts)!=1:
                flag(uid,"Уточнить договор для позиции лота")
            elif not has_record(contracts[0]):
                flag(uid,"Перепроверить документ договора")
            purchases[uid] = dict(spec=spec,contracts=contracts,deliveries=[])
            specs[spec]["purchases"].append(uid)
            if r["unit"]!=rows[spec]["unit"]:
                flag(uid,"Единица лота отличается от спецификации")
        elif kind=="delivery":
            purchase = one(uid,"purchase","Позиция лота")
            spec = purchases[purchase]["spec"]
            unique(kind,spec,r["supplier"],r["batch_no"])
            batches[uid] = dict(purchase=purchase,spec=spec)
            purchases[purchase]["deliveries"].append(uid)
            specs[spec]["deliveries"].append(uid)
            if r["unit"]!=rows[purchase]["unit"]:
                flag(uid,"Единица поступления отличается от лота")
            if r["received_on"]>rows[purchase].get("due_on","9999"):
                flag(uid,"Партия поступила позже срока лота")
            for key, label in (("model","марку"),("supplier","поставщика")):
                if rows[spec].get(key) and norm(rows[spec][key])!=norm(r.get(key,"")):
                    flag(uid,"Сверить "+label+" со спецификацией")
        elif kind=="verification_plan":
            plans[uid] = one(uid,"spec_item","Позиция спецификации")
            if not r.get("reviewer"):
                flag(uid,"Уточнить, кто утвердил перечень")
            for key in ("instrument","marking","resource_limit"):
                if not r.get(key):
                    flag(uid,"Дополнить перечень · "+LABELS[key])
            if r["control_mode"]=="sampling" and not r.get("sample_count"):
                flag(uid,"Указать объём выборки")
        elif kind=="inspection":
            batch = one(uid,"delivery","Партия поставки")
            unique(kind,batch)
            inspections[batch] = uid
            linked[uid] = batch
            if r["event_on"]<rows[batch]["received_on"]:
                flag(uid,"Дата входного контроля раньше поступления")
            if not r.get("method"):
                flag(uid,"Указать метод и критерии контроля")
        elif kind=="supply_doc":
            if r["purpose"] in ("release","ban"):
                check = one(uid,"inspection","Входной контроль")
                batch = linked[check]
                if refs(uid,"delivery") not in ([],[batch]):
                    raise ValueError("Документ относится к другой партии")
                if r["event_on"]<rows[check]["event_on"]:
                    flag(uid,"Документ о решении датирован раньше контроля")
                if not r.get("reviewer"):
                    flag(uid,"Указать лицо, принявшее решение")
            else:
                batch = one(uid,"delivery","Партия поставки")
                if r["purpose"]=="sample":
                    if not r.get("sample_id"):
                        flag(uid,"Указать обозначение пробы")
                    else:
                        unique(kind,"sample",r["sample_id"])
                if r["purpose"]=="exception" and not (r.get("norm_ref") and r.get("missing_docs")):
                    flag(uid,"Указать нормативное основание и недостающие документы в акте")
            linked[uid] = batch
            docs[batch].append(uid)
        elif kind in holds.KINDS:
            if kind=="batch_hold":
                batch = one(uid,"delivery","Партия поставки")
                cases[batch].append(uid)
                linked[uid] = batch
                if r.get("label_no"):
                    unique(kind,batch,r["label_no"])
                if r["unit"]!=rows[batch]["unit"]:
                    flag(uid,"Единица изъятия отличается от партии")
                if r["event_on"]<rows[batch]["received_on"]:
                    flag(uid,"Несоответствие зарегистрировано раньше поступления")
            else:
                case = one(uid,"batch_hold","Несоответствие партии")
                batch = linked[case]
                followup[case].append(uid)
                if refs(uid,"delivery") not in ([],[batch]):
                    raise ValueError("Действие относится к другой партии")
            unique("stock",batch,r["event_on"],r["sequence"])
        elif kind=="stock":
            batch = one(uid,"delivery","Партия поставки")
            unique(kind,batch,r["event_on"],r["sequence"])
            movements[batch].append(uid)
            if r["event_on"]<rows[batch]["received_on"]:
                flag(uid,"Движение раньше поступления")
            if r["unit"]!=rows[batch]["unit"]:
                flag(uid,"Единица движения отличается от партии")

    replacement_batches = {k for uid in ids if rows[uid]["kind"] in {"replacement","claim_share"} for k in refs(uid,"delivery")}
    for key, entry in {**specs,**purchases}.items():
        r = rows[key]
        for field,items,msg in (("ordered","purchases","Лоты превышают потребность спецификации"),
                                ("received","deliveries","Поступило сверх указанного количества")):
            if items not in entry:
                continue
            entry[field] = total(rows,entry[items],r["unit"])
            delta = entry[field+"_remaining"] = difference(r.get("quantity"),entry[field])
            if field == "received" and any(cases[k] for k in entry[items]) and replacement_batches.intersection(entry[items]):
                continue  # Compare net receipts below, once returns are known.
            if delta is not None and Decimal(delta)<0:
                flag(key,msg+" · "+delta.lstrip("-")+" "+r["unit"])

    for batch,entry in batches.items():
        check = inspections.get(batch)
        actions = sorted(movements[batch],key=lambda k:(rows[k]["event_on"],int(rows[k]["sequence"])))
        entry.update(documents=docs[batch],inspection=check,movements=actions)
        def records(purpose):
            return [k for k in docs[batch] if rows[k]["purpose"]==purpose]
        def belongs(uid):
            keys = refs(uid,"supply_doc")
            if any(linked[k]!=batch for k in keys):
                raise ValueError(rows[uid]["title"]+" · выбран документ другой партии")
            return keys
        releases, bans = records("release"), records("ban")
        entry["programs"] = []
        if not check:
            flag(batch,"Нет записи входного контроля")
            status = "pending"
        else:
            c = rows[check]
            selected = belongs(check)
            def available(purpose):
                return [k for k in records(purpose) if k in selected and has_record(k)
                        and rows[k]["event_on"]<=c["event_on"]]
            quality = available("quality")
            exceptions = [k for k in available("exception") if rows[k].get("norm_ref") and rows[k].get("missing_docs")]
            if not (quality or exceptions):
                flag(check,"Привязать документ качества либо акт с основанием и перечнем недостающих документов")
            samples = [k for k in available("sample") if rows[k].get("sample_id")
                       and rows[k]["event_on"]>=rows[batch]["received_on"]]
            entry["samples"] = samples
            programs = entry["programs"] = refs(check,"verification_plan")
            if not programs:
                flag(check,"Уточнить применимый перечень верификации")
            for program in programs:
                rule = rows[program]
                if plans[program]!=entry["spec"]:
                    raise ValueError("Перечень относится к другой позиции спецификации")
                if rule["event_on"]>c["event_on"]:
                    flag(check,"Дата перечня позднее контроля")
                if rule["control_mode"]!=c["control_mode"]:
                    flag(check,"Охват контроля отличается от перечня")
                if rule["control_mode"]=="sampling" and len(samples)<int(rule.get("sample_count","1")):
                    flag(check,"Недостаточно зарегистрированных образцов · "+str(len(samples))+" из "+rule.get("sample_count","1"))
            if c["control_mode"]=="sampling" and not samples:
                flag(check,"Привязать акт отбора пробы этой партии")
            if c["finding"]=="nonconforming":
                status = "rejected"
                flag(batch,"Несоответствие · проверить изоляцию и запрет передачи")
                if not any(has_record(k) for k in bans):
                    flag(check,"Нет документа о запрете передачи")
            elif c["finding"]=="inconclusive":
                status = "pending"
                flag(check,"Требуется заключение по партии")
            elif bans:
                status = "banned"
                flag(check,"Есть запрет передачи · проверить основания")
            elif len(releases)!=1:
                status = "waiting"
                flag(check,"Уточнить решение о передаче в производство")
            else:
                status = "recorded"
            if releases and (bans or c["finding"]!="conforms"):
                flag(check,"Документ передачи противоречит результату контроля или запрету")
        scope = {batch,entry["purchase"],entry["spec"],check,*docs[batch],*entry["programs"]}
        if status=="recorded" and problems.intersection(scope):
            status = "review"
        entry["status"] = status
        if cases[batch]:
            entry["cases"] = {}
            for case in sorted(cases[batch],key=lambda k: holds.moment(rows[k])):
                steps = sorted(followup[case],key=lambda k: holds.moment(rows[k]))
                entry["cases"][case] = holds.process(rows,parents,case,steps,problems,flag)
        counts = holds.movements(rows,batch,entry,flag)
        entry.update(counts if cases[batch] else {k:counts[k] for k in ("balances","issued")})
        if cases[batch]:
            for case, detail in entry["cases"].items():
                detail["recheck"] |= case in problems
            if counts["sent_back"] and Decimal(counts["sent_back"])>0:
                flag(batch,"Сверить восполнение поставки после возврата поставщику")
        for key in actions:
            selected = belongs(key)
            if rows[key]["operation"]=="issue":
                if status!="recorded" or releases[0] not in selected or rows[releases[0]]["event_on"]>rows[key]["event_on"]:
                    flag(key,"Выдача без однозначного решения о передаче на дату операции")
        if status!="recorded" or problems.intersection(actions) or problems.intersection(cases[batch]):
            for work in rows:
                if rows[work]["kind"]=="work" and set(parents[work]).intersection([batch,*actions]):
                    flag(work,"Перепроверить выдачу партии · "+rows[batch]["batch_no"])
    for key, entry in {**specs, **purchases}.items():
        deliveries = [batches[k] for k in entry["deliveries"]]
        if not any("cases" in b for b in deliveries):
            continue
        retained = None
        if entry["received"] is not None and all(b.get("sent_back","0") is not None for b in deliveries):
            sent_back = sum(Decimal(b.get("sent_back","0")) for b in deliveries)
            retained = difference(entry["received"], sent_back)
        entry.update(retained=retained, remaining_after_returns=difference(rows[key].get("quantity"),retained))
        delta = entry["remaining_after_returns"]
        if delta is not None and Decimal(delta)<0 and replacement_batches.intersection(entry["deliveries"]):
            flag(key,"Поступило сверх указанного количества с учётом возвратов · "+delta.lstrip("-")+" "+rows[key]["unit"])
    if catalogs:
        for keys in identifiers.values():
            if len(keys)>1:
                for key in keys:
                    flag(key,"Повтор заводского номера у одного изготовителя")
        for keys in list(places.values())+[s["installations"] for s in serials.values()]:
            if len(keys)>1:
                for key in keys:
                    flag(key,"Повтор места монтажа или экземпляра в одной версии")
        for key,row in rows.items():
            if row["kind"]=="test":
                for ref in refs(key,"installation"):
                    installations[ref]["tests"].append(key)
        used = defaultdict(list)
        for key,item in installations.items():
            serial = serials[item["serial"]]
            batch = batches[serial["batch"]]
            used[item["issue"]].append(key)
            if not any(has_record(t) for t in item["tests"]):
                flag(key,"Уточнить подтверждение испытания экземпляра")
            if batch["status"]!="recorded" or problems.intersection([item["issue"],item["serial"],serial["catalog"]]):
                flag(key,"Перепроверить выдачу и паспорт экземпляра")
        for key,items in used.items():
            if rows[key]["unit"] not in ("шт","шт.") or Decimal(rows[key]["quantity"])<len(items):
                flag(key,"Сверить количество выданных и установленных экземпляров")
        for key,b in batches.items():
            items = [s for s in serials.values() if s["batch"]==key]
            if not items:
                continue
            if rows[key]["unit"] not in ("шт","шт.") or "quantity" not in rows[key] or Decimal(rows[key]["quantity"])<len(items):
                flag(key,"Сверить количество паспортов и размер партии")
            count = sum(len(s["installations"]) for s in items)
            if count and (b["issued"] is None or Decimal(b["issued"])<count):
                flag(key,"Сверить число установленных экземпляров с выдачей за вычетом возвратов")
    result = dict(specs=specs,purchases=purchases,lots=list(lots.values()),batches=batches,programs=plans,
                  catalogs=catalogs,serials=serials,installations=installations)
    claims.analyse(rows, ids, result, one, refs, has_record, flag, norm)
    tickets = complaints.trace(rows, ids, one, refs, stale, flag, unique)
    correspondence = paperwork.analyse(rows, ids, one, refs, external or {}, stale, flag, has_record, tickets)
    if tickets:
        result.setdefault("aftercare", dict(issues={}, replacements={}, reviews={}))["complaints"] = tickets
        result["aftercare"].update(correspondence)
    return result
