"""Read-only BI over the last saved assessment of each project plan."""
from collections import Counter
from contextlib import nullcontext
from datetime import date, timedelta
from decimal import Decimal
import json

from .core import connection
from .document_tables import number
from .lifecycle import _register, _table

METRICS = dict(deadline="Сроки на контроле", volume="Расхождения объёмов",
               decision="Решения на контроле", review="Замечания")
WARNING = ("Версии на конец выбранного дня по времени сервера. Источники заново не проверялись. "
           "Общие записи разных планов могут повторяться. Объёмы не суммируются.")


def _facts(snap, decision, today):
    rows = snap["rows"]
    report = snap["assessment"]
    stale = report.get("stale", {})
    supply = report.get("supply", {})
    care = supply.get("aftercare", {})
    facts = []

    def add(metric, key, reason, due=None, **extra):
        r = rows.get(key, {})
        facts.append(dict(metric=metric, key=key, title=r.get("title", snap["title"]),
                          owner=r.get("owner") or snap.get("plan_owner") or "", reason=reason,
                          due=due, stale=key in stale, **extra))

    def deadline(key, due, done, task):
        if not due or key in stale:
            return
        if done and done > due:
            add("deadline", key, task+" · позже срока", due, completed=done)
        elif not done and today > due:
            add("deadline", key, task+" · нет подтверждения в версии", due, completed=None)

    for issue in report["issues"]:
        add("review", issue["id"], issue["message"], rule=issue.get("rule"))
    flagged = {i["id"] for i in report["issues"]}
    for key in stale:
        if key not in flagged:
            add("review", key, "Перепроверить основания")
    for key, balance in report.get("balances", {}).items():
        statement = report.get("external", {}).get(key, {}).get("statement", {})
        row = {**rows[key], **statement.get("totals", {})}
        deadline(key, row.get("finish"), row.get("completed"), "Окончание работы")
        diff = balance.get("volumes", {})
        if key in stale or not diff:
            continue
        tests = (("contract_project", "Договор и проект"), ("actual_contract", "Выполнено и договор"),
                 ("claimed_actual", "Предъявлено и выполнено"), ("claimed_contract", "Предъявлено и договор"))
        gaps = [dict(pair=k, name=name, value=diff[k]) for k,name in tests
                if diff.get(k) is not None and Decimal(diff[k]) != 0]
        if gaps:
            add("volume", key, " · ".join(g["name"] for g in gaps), differences=gaps, unit=row.get("unit"),
                design=row.get("quantity"), contract=row.get("contract_quantity"),
                actual=row.get("actual"), claimed=row.get("claimed"))
    for key, line in supply.get("purchases", {}).items():
        if not rows[key].get("due_on") or any(d in stale for d in line["deliveries"]):
            continue
        pending = line.get("remaining_after_returns", line.get("received_remaining"))
        received = [rows[d]["received_on"] for d in line["deliveries"]]
        if pending is None and received:
            continue  # Another issue identifies missing quantities or incompatible units.
        done = max(received) if received and Decimal(pending) <= 0 else None
        deadline(key, rows[key]["due_on"], done, "Поставка по лоту")
    for key, item in care.get("complaints", {}).items():
        if item["status"] != "recheck":
            deadline(key, rows[key]["due_on"], rows[item["first_reply"]]["event_on"] if item["first_reply"] else None,
                     "Ответ заявителю")
    for key, item in care.get("replacements", {}).items():
        if key not in stale and (item["overdue"] or item["late"]):
            add("deadline", key, "Восполнение · на дату сверки "+rows[key]["event_on"], rows[key]["due_on"])
    for key, item in care.get("reviews", {}).items():
        done = rows[item["decisions"][0]]["event_on"] if item["decisions"] else None
        deadline(key, rows[key].get("due_on"), done, "Проверка меры")
    for key,item in care.get("instructions", {}).items():
        if item["status"] != "recheck":
            deadline(key, rows[key].get("due_on"), item["completed"], "Исполнение резолюции")
    if not decision:
        add("decision", None, "В плане нет протокола")
    elif decision["revision"] != snap["revision"]:
        add("decision", None, "После протокола обновлён состав плана", protocol=decision["protocol"])
    elif decision["outcome"] == "return":
        add("decision", None, "Возвращено на доработку", protocol=decision["protocol"])
    return facts


def _cut(db, plan_id, day):
    # Stored timestamps are UTC. Ignore fractional seconds before SQLite can round across midnight.
    return db.execute("""select p.plan_id,p.name,p.object_id,v.payload,d.payload as decision,d.decision_id
        from lifecycle_plans p join lifecycle_plan_versions v on p.plan_id=v.plan_id
        left join lifecycle_plan_decisions d on d.decision_id=(
            select max(decision_id) from lifecycle_plan_decisions where plan_id=p.plan_id
            and revision<=v.revision and date(substr(json_extract(payload,'$.recorded_at'),1,19),'localtime')<=?)
        where v.revision=(select max(h.revision) from lifecycle_plan_versions h where h.plan_id=p.plan_id
            and date(substr(h.created_at,1,19),'localtime')<=?)
        and (? is null or p.plan_id=?) order by v.created_at desc,v.rowid desc""",(day,day,plan_id,plan_id))


def _read(row, day):
    snap = json.loads(row["payload"])
    decision = json.loads(row["decision"]) if row["decision"] else None
    return snap, decision, _facts(snap, decision, day)


def _protocol(row, decision):
    if decision:
        return dict(id=row["decision_id"], revision=decision["revision"], protocol=decision["protocol"],
                    outcome=decision["outcome"], recorded_at=decision["recorded_at"])


def _weekly(db, plan_id, last_day, weeks):
    """Fixed panel from the first observed sample. Retain the full coverage separately."""
    number(weeks,"weeks",2,26)
    end = date.fromisoformat(last_day)
    if end.toordinal() <= 7*(weeks-1):
        raise ValueError("Недостаточно дат для выбранного интервала")
    points, fixed, names = [], set(), {}
    available = _table(db,"lifecycle_plan_versions")
    for i in reversed(range(weeks)):
        day = (end - timedelta(weeks=i)).isoformat()
        plans = {}
        for row in _cut(db,plan_id,day) if available else ():
            snap, _, facts = _read(row,day)
            key = row["plan_id"]
            names[key] = row["name"]
            counts = Counter(item["metric"] for item in facts)
            plans[key] = dict(revision=snap["revision"], counts={k:counts[k] for k in METRICS})
        if not fixed and plans:
            fixed = set(plans)
        total = None
        if fixed and fixed.issubset(plans):
            total = {k:sum(plans[p]["counts"][k] for p in fixed) for k in METRICS}
        points.append(dict(date=day,counts=total,coverage=len(plans),plans=plans))
    return dict(items=points,plans=[dict(id=k,name=v,included=k in fixed) for k,v in names.items()],
                first_observation=next((x["date"] for x in points if x["counts"] is not None),None))


def project_bi(workspace, project_id, plan_id=None, metric=None, offset=0, limit=100,
               *, as_of=None, compare_to=None, view="summary", weeks=8, _db=None):
    """Read both cutoffs from one transaction. End-of-day in the local server timezone."""
    from .lifecycle_trends import compare, repeats, CHANGES

    today = date.today().isoformat()
    day = today if as_of is None else as_of
    for value in [day] + ([compare_to] if compare_to is not None else []):
        try:
            valid = isinstance(value, str) and date.fromisoformat(value).isoformat() == value and value <= today
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("Укажите прошедшую дату или сегодня в формате ГГГГ-ММ-ДД")
    if compare_to is not None and (compare_to >= day or view != "summary"):
        raise ValueError("Первая дата должна предшествовать второй. Для повторов укажите только конечную дату")
    if view not in ("summary", "repeats", "weekly", "measures") or (metric is not None and (metric not in METRICS or view != "summary")):
        raise ValueError("Неизвестный показатель или режим BI")
    number(offset, "offset", 0)
    if limit is not None:
        number(limit, "limit", 1, 200)
    plans, items, names, snapshots = [], [], {}, {}
    with (nullcontext(_db) if _db is not None else connection(workspace.db_path(project_id), readonly=True)) as db:
        if _db is None:
            db.execute("begin")
        if view=="weekly":
            if plan_id and (not _table(db,"lifecycle_plans") or not db.execute(
                    "select 1 from lifecycle_plans where plan_id=?", (plan_id,)).fetchone()):
                raise ValueError("План не найден")
            series = _weekly(db,plan_id,day,weeks)
            end = offset+limit if limit else weeks
            series["items"] = series["items"][offset:end]
            return dict(project_id=project_id, date=day, today=today, metrics=METRICS,
                        view=view, total=weeks, next_offset=end if end<weeks else None, **series)
        if _table(db,"lifecycle_plan_versions"):
            if plan_id and not db.execute("select 1 from lifecycle_plans where plan_id=?", (plan_id,)).fetchone():
                raise ValueError("План не найден")
            baseline = {r["plan_id"]: r for r in _cut(db,plan_id,compare_to)} if compare_to else {}
            for row in _cut(db,plan_id,day):
                key = row["plan_id"]
                snap, decision, entries = _read(row,day)
                totals = Counter(i["metric"] for i in entries)
                obj = row["object_id"]
                if obj and obj not in names:
                    try:
                        values = _register(db,dict(register_id="objects",row_id=obj))["values"]
                        names[obj] = values.get("object") or next(iter(values.values()),"")
                    except ValueError:
                        names[obj] = "Объект отсутствует в реестре"
                plan = dict(id=key, name=row["name"], object_id=obj, object_name=names.get(obj),
                            stage=snap["stage"], revision=snap["revision"], saved=snap["created_at"],
                            counts={k:totals[k] for k in METRICS}, records=len(snap["rows"]),
                            protocol=decision["protocol"] if decision else None,
                            decision=_protocol(row,decision),
                            decision_revision=decision["revision"] if decision else None)
                plans.append(plan)
                if view in ("repeats","measures"):
                    snapshots[key] = snap
                    continue
                if compare_to:
                    old, protocol, before = _read(baseline[key],compare_to) if key in baseline else (None,None,[])
                    counts = Counter(i["metric"] for i in before)
                    plan.update(previous_revision=old["revision"] if old else None,
                                previous_decision=_protocol(baseline.get(key),protocol),
                                previous_protocol=protocol["protocol"] if protocol else None,
                                previous_counts={k:counts[k] for k in METRICS} if old else None)
                    entries = list(compare(old,snap,before,entries))
                    changes = Counter(i["change"] for i in entries)
                    plan["changes"] = {k:changes[k] for k in CHANGES}
                items.extend(dict(i,plan_id=key,revision=i.get("revision",plan["revision"])) for i in entries
                             if not metric or i["metric"] == metric)
        elif plan_id:
            raise ValueError("План не найден")
    if compare_to:
        priority = {"added":0,"gone":1,"unknown":2,"kept":3}
        items.sort(key=lambda i: priority[i["change"]])
    if view == "repeats":
        items = list(repeats(snapshots))
    if view == "measures":
        from .lifecycle_trends import measures
        items = list(measures(snapshots))
    end = offset+limit if limit else len(items)
    return dict(project_id=project_id, date=day, today=today, compare_to=compare_to, changes=CHANGES,
                view=view, metrics=METRICS, plans=plans, warning=WARNING,
                total=len(items), items=items[offset:end], next_offset=end if end<len(items) else None)
