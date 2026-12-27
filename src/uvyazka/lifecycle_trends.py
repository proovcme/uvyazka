"""Comparisons of saved plan checks and traceable recurrences within one project."""
from collections import defaultdict, deque

from .lifecycle_supply import norm

CHANGES = dict(added="Появились", kept="Остались", gone="Сняты проверкой", unknown="Нет сравнения")


def compare(old, new, previous, current):
    """Match repeated identical messages one-to-one. A lost basis is never a resolution."""
    def identity(item):
        return item["metric"], item["key"], (item.get("rule") or item["reason"]) if item["metric"] == "review" else None

    pending = defaultdict(deque)
    for item in previous:
        pending[identity(item)].append(item)

    def entry(a, b):
        row = b or a
        key = row["key"]
        state = "kept" if a and b else "added" if b else "gone"
        gap = None
        if not old:
            gap = "В начале периода нет версии плана"
        elif key and key not in new["rows"]:
            gap = "Запись удалена из плана"
        elif key and (key in new["assessment"].get("stale", {}) or key in old["assessment"].get("stale", {})):
            gap = "Основания требуют перепроверки"
        elif key and key in old["rows"] and old["rows"][key]["kind"] != new["rows"][key]["kind"]:
            gap = "Изменился вид записи"
        elif not b and row["metric"] == "review" and old["rows"][key].get("mark_type") != new["rows"][key].get("mark_type"):
            gap = "Изменился вид отметки о приложении"
        elif not b and row["metric"] == "volume":
            delta = new["assessment"].get("balances", {}).get(key, {}).get("volumes", {})
            if old["rows"][key].get("unit") != new["rows"][key].get("unit") or any(
                    delta.get(d["pair"]) is None for d in a["differences"]):
                gap = "Больше нет сопоставимых объёмов"
        elif not b and row["metric"] == "deadline":
            r = new["rows"][key]
            if not (r.get("due_on") or r.get("finish")):
                gap = "Срок больше не указан"
            elif any(i["id"] == key for i in new["assessment"]["issues"]):
                gap = "По записи остались вопросы, проверьте исполнение"
        return dict(row, change="unknown" if gap else state, explanation=gap,
                    in_previous=bool(old and (not key or key in old["rows"])), in_current=not key or key in new["rows"],
                    previous=a, current=b, revision=(new if b else old)["revision"])

    for b in current:
        queue = pending[identity(b)]
        yield entry(queue.popleft() if queue else None, b)
    for queue in pending.values():
        for a in queue:
            yield entry(a, None)


def measures(snapshots):
    for plan_id, snap in snapshots.items():
        rows, report = snap["rows"], snap["assessment"]
        reviews = report.get("supply", {}).get("aftercare", {}).get("reviews", {})
        for key, check in reviews.items():
            action = rows[key]
            yield dict(ref=plan_id+"/"+key, plan_id=plan_id, revision=snap["revision"], key=key,
                       title=action["title"], event_on=action["event_on"], code=rows[check["case"]]["cause_code"])


def _evidence(snap, key):
    r = snap["rows"][key]
    return bool(key not in snap["assessment"].get("stale", {}) and r.get("owner") and r.get("document"))


def repeats(snapshots):
    """Match only within saved local checks or explicit plan/measure references."""
    groups = defaultdict(list)
    actions = {a["ref"]:a for a in measures(snapshots)}
    candidates = {}
    for plan_id, snap in snapshots.items():
        checks = snap["assessment"].get("supply", {}).get("aftercare", {}).get("reviews", {})
        for measure, check in checks.items():
            for event in check["later"]:
                candidates[plan_id,event,plan_id+"/"+measure] = False
        for key, r in snap["rows"].items():
            if r.get("prevention_ref"):
                candidates[plan_id,key,r["prevention_ref"]] = True
    for (plan_id, event, target), explicit in candidates.items():
        snap = snapshots[plan_id]
        r = snap["rows"][event]
        ref = r.get("incident_ref", "")
        action = actions.get(target)
        decision = problem = None
        if not action:
            problem = "Связанная мера недоступна на дату среза"
        else:
            source = snapshots[action["plan_id"]]
            measure = action["key"]
            check = source["assessment"]["supply"]["aftercare"]["reviews"][measure]
            if norm(action["code"]) != norm(r["cause_code"]):
                problem = "Код причины не совпадает с основанием меры"
            elif action["event_on"] >= r["event_on"]:
                problem = "Событие не позднее меры"
            elif not all(_evidence(source,k) for k in (measure,check["case"])) or not _evidence(snap,event):
                problem = "Проверьте документы и ответственных"
            decisions = [source["rows"][k] for k in check["decisions"] if _evidence(source,k)]
            if decisions:
                last = max(decisions,key=lambda d:(d["event_on"],int(d["sequence"])))
                decision = {k:last.get(k) for k in ("id","event_on","reviewer","assessment","document")}
        link = dict(plan_id=plan_id, revision=snap["revision"], key=event, title=r["title"],
                    event_on=r["event_on"], owner=r.get("owner"), code=r["cause_code"],
                    incident_ref=ref, measure=action and action["key"], action=action and action["title"],
                    action_on=action and action["event_on"], action_plan=action and action["plan_id"],
                    action_revision=action and action["revision"], explicit=explicit, problem=problem,
                    decision=decision, after_review=bool(decision and r["event_on"]>decision["event_on"]),
                    valid=not problem)
        groups[norm(ref) if ref else (plan_id,event)].append(link)
    for links in groups.values():
        first = links[0]
        if not first["incident_ref"]:
            problem = "Не указан общий номер события"
        elif len({(norm(x["code"]), x["event_on"]) for x in links}) > 1:
            problem = "У одного номера разные даты или причины"
        else:
            problem = next((x["problem"] for x in links if x["problem"]),None)
        yield dict(incident_ref=first["incident_ref"], code=first["code"] if not problem else None,
                   event_on=first["event_on"] if not problem else None, links=links, problem=problem)
