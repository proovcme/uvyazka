"""Rules for a selected, versioned project configuration. No automatic approvals."""
from collections import defaultdict, deque
from datetime import date
from decimal import Decimal, localcontext
from graphlib import CycleError, TopologicalSorter
from itertools import combinations
import math
import re

from .review_work import identifier, text
from . import lifecycle_supply as supply
from . import lifecycle_quality as quality
from . import lifecycle_appraisal as appraisal

KINDS = {
    **supply.KINDS, **quality.KINDS, **appraisal.KINDS,
    "need": "Потребность", "requirement": "Требование", "design": "Решение", "evidence": "Подтверждающий документ",
    "calculation": "Расчёт", "equipment": "Оборудование", "contract": "Договор",
    "work": "Работа", "test": "Испытание", "check": "Проверка", "zone": "Ограничение",
    "lesson": "Опыт проекта", "defect": "Дефект", "step": "Шаг процесса",
    "communication": "Сведения из переписки или совещания", "defect_group": "Совокупное влияние дефектов",
}
DATES = ("start", "finish", "documented", "contracted", "delivered", "completed", "paid_on", "as_built",
         "volumes_on", "due_on", "received_on", "event_on")
AMOUNTS = ("quantity", "actual", "rate", "paid")
VOLUMES = {"quantity": "проект", "contract_quantity": "договор", "actual": "факт", "claimed": "акт"}
SOURCES = {k + "_source": k for k in VOLUMES}
EXTRA = {
    **supply.FIELDS, **quality.FIELDS, **appraisal.FIELDS,
    "step": {"rule"},
    "requirement": {"criterion", "method"}, "calculation": {"calculation_id"},
    "check": {"role", "task_id", "kit_run", "object_id", "kit_item"},
    "work": {*(set(DATES)-{"due_on","received_on","event_on"}), *AMOUNTS, *VOLUMES, *SOURCES, "unit", "currency", "box", "frame", "model_id", "element_id"},
    "equipment": {"box", "frame", "model", "tag", "model_id", "element_id"},
    "zone": {"box", "frame", "start", "finish", "model_id", "element_id"},
    "lesson": {"share", "context"}, "defect": {"visibility", "remedy", "severity", "assessment", "confirmed"},
    "defect_group": {"severity", "assessment"},
}
COMMON = {"id", "kind", "title", "basis", "owner", "reviewer", "depends", "document", "register", "communications"}
OPTIONS = {**supply.OPTIONS, **quality.OPTIONS, **appraisal.OPTIONS,
           "rule": ("evidence", "tests", "supply", "reconcile", "commission"),
           "role": ("verification", "validation"), "visibility": ("obvious", "hidden"),
           "remedy": ("removable", "irremovable"), "severity": ("critical", "minor")}


def validate(row):
    if not isinstance(row, dict) or not isinstance(row.get("kind"), str) or row["kind"] not in KINDS:
        raise ValueError("Укажите вид записи")
    kind = row["kind"]
    if set(row) - (COMMON | EXTRA.get(kind, set())):
        raise ValueError("Лишние поля в карточке")
    identifier(row.get("id"), "id")
    text(row.get("title"), "название", 300)
    text(row.get("basis"), "основание")
    refs = row.get("depends", [])
    if not isinstance(refs, list) or len(refs) > 60:
        raise ValueError("Укажите список зависимостей до 60 записей")
    if len(set(identifier(x, "depends") for x in refs)) != len(refs):
        raise ValueError("Повторная зависимость")
    for key, value in row.items():
        if key in {"document", "register", "box", "depends", "communications"}:
            continue
        if key == "confirmed":
            if value is not True:
                raise ValueError("Для дефекта нужно подтверждение")
            continue
        if key == "share":
            if type(value) is not bool:
                raise ValueError("Укажите признак межпроектного поиска")
            continue
        text(value, key, 300 if key in ("owner", "reviewer") else 4000)
        if key in OPTIONS and value not in OPTIONS[key]:
            raise ValueError("Неизвестный вариант для " + key)
        if key in DATES and (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) or not date.fromisoformat(value)):
            raise ValueError("Укажите дату ГГГГ-ММ-ДД")
        if (key in AMOUNTS or key in VOLUMES) and not re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,6})?", value):
            raise ValueError("Укажите неотрицательное число строкой, до шести знаков после точки")
    supply.validate_card(row)
    quality.validate_card(row,KINDS,EXTRA,COMMON)
    appraisal.validate_card(row)
    if "finish" in row and row.get("start", "") > row["finish"]:
        raise ValueError("Окончание раньше начала")
    if "communications" in row:
        links = row["communications"]
        if not isinstance(links, list) or not 1 <= len(links) <= 12 or not all(isinstance(a, dict) for a in links):
            raise ValueError("Выберите от одного до двенадцати фрагментов")
        if any(a in links[:i] for i,a in enumerate(links)):
            raise ValueError("Повтор фрагмента")
    if kind == "communication" and not row.get("communications"):
        raise ValueError("Выберите реплику или строку письма")
    if kind in {"defect", "defect_group"} and not (row.get("assessment") and row.get("owner")):
        raise ValueError("Укажите обоснование оценки и ответственного")
    if kind == "defect" and not (row.get("confirmed") and row.get("visibility") and row.get("remedy")):
        raise ValueError("Подтвердите дефект, укажите выявляемость и устранимость")
    if kind == "step" and "rule" not in row:
        raise ValueError("Выберите правило шага")
    if kind == "check":
        if row.get("kit_item") and not row.get("kit_run"):
            raise ValueError("Условие требует ссылки на сверку")
        if row.get("role") not in OPTIONS["role"]:
            raise ValueError("Выберите верификацию или валидацию")
        if "kit_run" in row and ("task_id" in row or not row.get("object_id")):
            raise ValueError("Для сверки оборудования укажите объект и отдельную карточку")
    if kind == "work":
        if any(k in row for k in (*VOLUMES, "rate")) and "unit" not in row:
            raise ValueError("Не указана единица объёма")
        for field, value in SOURCES.items():
            if field in row and (row[field] not in refs or value not in row):
                raise ValueError("Для источника объёма нужны значение и связь с карточкой")
        if ("rate" in row or "paid" in row) and not re.fullmatch("[A-Z]{3}", row.get("currency", "")):
            raise ValueError("Укажите код валюты, например RUB")
    if ("model_id" in row) != ("element_id" in row):
        raise ValueError("Укажите модель и элемент одновременно")
    if "box" in row:
        box = row["box"]
        if (not row.get("frame") or not isinstance(box, list) or len(box) != 6
                or not all(type(v) in (float, int) and abs(v) < 1e10 and math.isfinite(v) for v in box)
                or any(box[i] >= box[i + 3] for i in range(3))):
            raise ValueError("Нужны система координат и границы в метрах от минимума до максимума")
    if "document" in row:
        doc = row["document"]
        if not isinstance(doc, dict) or set(doc) != {"doc_id", "sha256", "locator"}:
            raise ValueError("Укажите документ, контрольную сумму и адрес")
        for key in doc:
            text(doc[key], key, 500)
    if "register" in row:
        reg = row["register"]
        if not isinstance(reg, dict) or set(reg) != {"register_id", "row_id"}:
            raise ValueError("Укажите реестр и строку")
        for key in reg:
            text(reg[key], key, 250)


def graph(rows):
    parents = {key: row.get("depends", []) for key, row in rows.items()}
    children = defaultdict(list)
    for key, refs in parents.items():
        for ref in refs:
            if ref not in rows:
                raise ValueError(f"Не найдено основание {ref} для {key}")
            children[ref].append(key)
    try:
        order = list(TopologicalSorter(parents).static_order())
    except CycleError as exc:
        raise ValueError("Цикл зависимостей " + " → ".join(exc.args[1])) from exc
    return parents, children, order


def paths(edges, origins):
    """Shortest explanation per reachable record, even when several paths converge."""
    found = {key: [key] for key in origins}
    queue = deque(found)
    while queue:
        key = queue.popleft()
        for other in edges.get(key, []):
            if other not in found:
                found[other] = found[key] + [other]
                queue.append(other)
    return found


def compare(before, after):
    changes = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key, {}), after.get(key, {})
        fields = {k: {"before": old.get(k), "after": new.get(k)} for k in sorted(old.keys() | new.keys())
                  if old.get(k) != new.get(k)}
        if fields:
            changes.append(dict(id=key, title=(new or old)["title"], fields=fields,
                                action="added" if not old else "removed" if not new else "changed"))
    affected = {}
    for rows in (before, after):
        _, children, _ = graph(rows)
        affected.update(paths(children, [c["id"] for c in changes if c["id"] in rows]))
    return dict(changes=changes, affected=affected)


def reconcile_volumes(row):
    """Cumulative quantities for one scope, cutoff and unit. No valuation or acceptance."""
    def diff(a, b):
        if a in row and b in row:
            return format(Decimal(row[a]) - Decimal(row[b]), "f")

    return dict(contract_project=diff("contract_quantity", "quantity"),
                actual_contract=diff("actual", "contract_quantity"),
                claimed_actual=diff("claimed", "actual"),
                claimed_contract=diff("claimed", "contract_quantity"))


def work_balance(row):
    def amount(key):
        return Decimal(row[key]) if key in row else None

    planned, actual, rate, paid = map(amount, AMOUNTS)
    with localcontext() as ctx:
        ctx.prec = 44
        budget = planned * rate if planned is not None and rate is not None else None
        earned = actual * rate if actual is not None and rate is not None else None
        balance = earned - paid if earned is not None and paid is not None else None
    return {k: format(v, "f") if v is not None else None for k, v in
            (("budget", budget), ("earned", earned), ("balance", balance))}


def intersections(rows, day=None):
    """Positive-volume envelope overlap, never an engineering clearance verdict."""
    boxes = [r for r in rows.values() if r.get("box") and
             (not day or r.get("start", "") <= day <= r.get("finish", "9999-12-31"))]
    for a, b in combinations(boxes, 2):
        if (a["kind"] == "zone") == (b["kind"] == "zone"):
            continue
        if a.get("start", "") > b.get("finish", "9999") or b.get("start", "") > a.get("finish", "9999"):
            continue
        if a["frame"] != b["frame"]:
            yield [a["id"], b["id"], "Разные системы координат"]
            continue
        if all(max(a["box"][i], b["box"][i]) < min(a["box"][i+3], b["box"][i+3]) for i in range(3)):
            pair = (b, a) if a["kind"] == "zone" else (a, b)
            yield [pair[0]["id"], pair[1]["id"], "Пересечение габаритов"]


def execute_steps(rows, parents, order, issues, stale, balances, flag):
    """Run declarative checks in dependency order. A waiting step cannot unblock a successor."""
    steps = []
    done = set()
    blocked = {i["id"] for i in issues}
    for key in order:
        row = rows[key]
        if row["kind"] != "step":
            continue
        rule = row["rule"]
        waits = [p for p in parents[key] if rows[p]["kind"] == "step" and p not in done]
        inputs = [p for p in parents[key] if rows[p]["kind"] != "step"]
        problems = []
        if not inputs:
            problems.append("Выбрать входные записи")
        if not waits:
            for ref in inputs:
                item = rows[ref]
                if ref in blocked or ref in stale:
                    problems.append("Разобрать замечания к исходной записи")
                if rule == "evidence" and not item.get("document"):
                    problems.append("Указать версию документа и адрес")
                elif rule == "tests" and item["kind"] != "check":
                    problems.append("Выбрать карточки проверок")
                elif rule in ("supply", "reconcile", "commission"):
                    if item["kind"] != "work":
                        problems.append("Выбрать карточки работ")
                    elif rule == "supply" and not all(item.get(k) for k in ("contracted", "delivered", "start")):
                        problems.append("Уточнить даты договора, поставки и начала")
                    elif rule == "reconcile" and (balances[ref]["budget"] is None or balances[ref]["balance"] is None):
                        problems.append("Уточнить объёмы, цену и оплату")
                    elif rule == "commission" and not (item.get("completed") and item.get("as_built")):
                        problems.append("Подтвердить выполнение и наличие исполнительной документации")
        message = ("Ожидает предыдущий шаг" if waits else " · ".join(dict.fromkeys(problems)))
        if message:
            flag(key, message)
        if not message and key not in blocked:
            done.add(key)
        steps.append(dict(id=key, rule=rule, waiting_for=waits, inputs=inputs,
                          state="waiting" if waits else "passed" if key in done else "blocked"))
    return steps


def analyse(rows, pins, external):
    parents, children, order = graph(rows)
    issues, balances, stale, coverage = [], {}, {}, {}
    decisions = {"design", "equipment", "work"}

    def flag(key, message, rule=None):
        issues.append(dict(id=key, message=message, owner=rows[key].get("owner"),
                           **({"rule": rule} if rule else {})))

    for key in order:
        row = rows[key]
        kind = row["kind"]
        state = external.get(key, {})
        if state.get("stale"):
            stale[key] = [key]
        for ref in parents[key]:
            if ref in stale or pins[key]["links"][ref] != pins[ref]["revision"]:
                stale.setdefault(key, stale.get(ref, [ref]) + [key])
        if key in stale:
            flag(key, "Перепроверить основания")
        if not row.get("owner"):
            flag(key, "Назначить ответственного")
        if kind == "requirement":
            downstream = paths(children, [key])
            implementations = [k for k in downstream if rows[k]["kind"] in decisions]
            checks = [k for k in downstream if rows[k]["kind"] == "check"]
            roles = {rows[k]["role"] for k in checks}
            if not row.get("criterion") or not row.get("method"):
                flag(key, "Уточнить критерий и способ проверки")
            if not implementations:
                flag(key, "Связать требование с решением")
            if "validation" not in roles:
                flag(key, "Назначить валидацию")
            coverage[key] = dict(implementations=implementations, checks=checks)
        if kind in decisions and not any(rows[k]["kind"] == "requirement" for k in paths(parents, [key])):
            flag(key, "Установить исходное требование")
        if kind == "check":
            if not row.get("task_id") and not row.get("kit_run"):
                flag(key, "Назначить задачу проверки")
            if not any(rows[k]["kind"] == "requirement" for k in paths(parents, [key])):
                flag(key, "Связать проверку с требованием")
            if not state.get("matched"):
                kit_status = state.get("kit", {}).get("status")
                action = {"missing": "Уточнить неизвлечённое значение", "ambiguous": "Разобрать несколько значений",
                          "discrepancy": "Разобрать расхождение"}.get(kit_status, "Разобрать результат проверки")
                flag(key, "Перепроверить результат" if state.get("stale") else action)
        if kind == "defect":
            flag(key, "Рассмотреть зафиксированный дефект")
        if kind == "defect_group":
            if len(parents[key]) < 2 or any(rows[p]["kind"] != "defect" or not rows[p].get("confirmed")
                                            for p in parents[key]):
                raise ValueError("Для общей оценки отметьте не менее двух подтверждённых дефектов")
            flag(key, "Рассмотреть совокупное влияние дефектов")
        if kind == "zone" and "box" not in row:
            flag(key, "Указать границы ограничения")
        if kind == "work":
            statement = state.get("statement")
            if statement:
                row = row.copy()
                for problem in statement["problems"]:
                    flag(key,problem)
                for field, value in statement["totals"].items():
                    if field in VOLUMES:
                        if value is None:
                            row.pop(field,None)
                        else:
                            row[field] = value
            balances[key] = work_balance(row)
            if any(k in row for k in ("volumes_on", "claimed", "contract_quantity", *SOURCES)):
                comparison = balances[key]["volumes"] = reconcile_volumes(row)
                if "volumes_on" not in row:
                    flag(key, "Указать дату сверки накопленных объёмов")
                for field, name in VOLUMES.items():
                    source = row.get(field + "_source")
                    if field not in row:
                        flag(key, "Нет объёма · " + name)
                    elif statement and field in statement["totals"]:
                        continue
                    elif not source or not rows[source].get("document"):
                        flag(key, "Указать документ и строку · " + name)
                if comparison["contract_project"] and Decimal(comparison["contract_project"]):
                    flag(key, "Объём по договору отличается от проекта")
                for col, message in (("actual_contract", "Выполнено сверх договора"),
                                     ("claimed_actual", "Предъявлено больше, чем выполнено"),
                                     ("claimed_contract", "Предъявлено сверх договора")):
                    if comparison[col] is not None and Decimal(comparison[col]) > 0:
                        flag(key, message + " · " + comparison[col] + " " + row["unit"], "volume."+col)
            for col, event in (("start", "start"), ("finish", "finish"), ("actual_finish", "completed")):
                value = state.get("schedule", {}).get(col)
                if value and str(value)[:10] != row.get(event):
                    flag(key, "Сверить даты с графиком")
                    break
            if not any(rows[k]["kind"] == "contract" for k in parents[key]):
                flag(key, "Связать работу с договором")
            if not row.get("finish"):
                flag(key, "Указать срок окончания")
            if "actual" in row and "quantity" in row and Decimal(row["actual"]) > Decimal(row["quantity"]):
                flag(key, "Фактический объём выше планового")
            if balances[key]["balance"] is not None and Decimal(balances[key]["balance"]) < 0:
                flag(key, "Сверить оплату с объёмом работ", "work.payment")
            if row.get("delivered", "") > row.get("start", "9999"):
                flag(key, "Проверить поставку после начала работ")
    procurement = supply.analyse_supply(rows,parents,order,stale,flag,external)
    assurance = quality.analyse_quality(rows,parents,stale,flag)
    alternatives = appraisal.analyse_appraisal(rows, parents, order, stale, flag)
    collisions = list(intersections(rows))
    if len(collisions) > 400:
        raise ValueError("Более 400 пар. Разделите проверку по зонам и системам координат")
    for a, b, message in collisions:
        flag(a, message + " · " + rows[b]["title"])
    steps = execute_steps(rows, parents, order, issues, stale, balances, flag)
    missing = [role for role in OPTIONS["role"] if not any(
        r["kind"] == "check" and r["role"] == role and r.get("task_id") for r in rows.values())]
    metrics = {}
    for name, keys, ok in (
        ("owners", rows, lambda k: bool(rows[k].get("owner"))),
        ("implemented", coverage, lambda k: bool(coverage[k]["implementations"])),
        ("checked", coverage, lambda k: any(rows[c]["role"] == "validation" for c in coverage[k]["checks"]) and k not in stale
         and all(external.get(c, {}).get("matched") and c not in stale for c in coverage[k]["checks"])),
        ("contracts", [k for k in rows if rows[k]["kind"] == "work"],
         lambda k: any(rows[p]["kind"] == "contract" for p in parents[k])),
    ):
        metrics[name] = dict(count=sum(bool(ok(k)) for k in keys), total=len(keys))
    return dict(issues=issues, stale=stale, coverage=coverage, balances=balances, steps=steps,
                **({"supply":procurement} if procurement else {}),
                **({"quality":assurance} if assurance else {}),
                **({"appraisal":alternatives} if alternatives else {}),
                intersections=collisions, missing=missing, metrics=metrics,
                status="needs_attention" if issues or missing or not coverage else "ready_for_consideration")
