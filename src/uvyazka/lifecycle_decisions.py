"""Protocol evidence is a human record, independent of the live review of its grounds."""
from datetime import date
import json

from .core import connection
from .document_tables import bounded, number
from .lifecycle_sources import resolve_source
from .review_work import text


def _person(db, ref):
    if not isinstance(ref, dict) or set(ref) != {"id", "revision"}:
        raise ValueError("Выберите человека из участников проекта")
    text(ref["id"], "participant", 180)
    number(ref["revision"], "revision", 1)
    if db.execute("select 1 from sqlite_master where name='file_register_participants'").fetchone():
        row = db.execute("""select * from file_register_participants
                         where id=? and revision=? and kind='person'""", (ref["id"], ref["revision"])).fetchone()
        if row:
            return dict(row)
    raise ValueError("Назначение участника изменено или недоступно")


def _document(ledger, db, ref):
    if not isinstance(ref, dict) or set(ref) != {"doc_id", "sha256", "edition", "locator"}:
        raise ValueError("Выберите документ, редакцию и пункт")
    for value in ref.values():
        text(value, "реквизиты документа", 500)
    doc, _ = ledger.ws.source_record(ledger.project, ref["doc_id"], _db=db)
    if (doc["sha256"] != ref["sha256"] or ledger.ws.source_state(
            ledger.project, doc["doc_id"], full_hash=True, _db=db)["status"] != "content_hash_matches"):
        raise ValueError("Файл изменился или недоступен")
    return dict(ref, path=doc["relative_path"], parser_revision=doc["parser_revision"])


def capture(ledger, db, snap, entry, details):
    if not isinstance(details, dict) or set(details) - {
            "result", "model_state", "options", "decided_on", "participant", "document",
            "authority", "verified_by", "communications", "risk_review"}:
        raise ValueError("Проверьте поля протокола")
    record = {}
    for key, label in (("result", "результат работы"), ("model_state", "состояние модели")):
        record[key] = text(details.get(key), label)
    day = text(details.get("decided_on"), "дата решения", 10)
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("Укажите дату решения")
    record["decided_on"] = day
    options = details.get("options")
    if not isinstance(options, list) or not 1 <= len(options) <= 20:
        raise ValueError("Укажите варианты дальнейших действий")
    names = set()
    for item in options:
        if not isinstance(item, dict) or set(item) != {"name", "selected"} or type(item["selected"]) is not bool:
            raise ValueError("Выберите варианты из перечня")
        name = text(item["name"], "вариант", 300).strip().casefold()
        if name in names:
            raise ValueError("Повтор варианта продолжения")
        names.add(name)
    if not any(item["selected"] for item in options):
        raise ValueError("Отметьте хотя бы один выбранный вариант")
    record["options"] = options
    if "risk_review" in details:
        review = details["risk_review"]
        keys = {"event", "consequence", "method", "response", "owner"}
        if not isinstance(review, dict) or set(review) != keys:
            raise ValueError("Уточните описание риска, метод, последствия, меры и ответственного")
        record["risk_review"] = {key:text(value, "сведения об оценке риска", 1000)
                                 for key,value in review.items()}
    if details.get("participant"):
        person = _person(db, details["participant"])
        if person["name"] != entry["actor"]:
            raise ValueError("Имя не соответствует выбранному участнику")
        record["participant"] = person
    for key in ("document", "authority"):
        if details.get(key):
            record[key] = _document(ledger, db, details[key])
    if details.get("verified_by"):
        if not record.get("participant") or not record.get("authority"):
            raise ValueError("Для проверки полномочий нужны участник и документ-основание")
        record["verified_by"] = text(details["verified_by"], "кто проверил полномочия", 200)
    refs = details.get("communications", [])
    if not isinstance(refs, list) or len(refs) > 12 or any(a in refs[:i] for i,a in enumerate(refs)):
        raise ValueError("Выберите до 12 разных фрагментов")
    record["communications"] = [resolve_source(ledger.ws, ledger.project, db, a) for a in refs]
    record["tasks"] = [
        dict(role=role, task_id=t["task_id"], revision=t["revision"], title=t["title"])
        for role, group in snap["assessment"]["readiness"]["groups"].items() for t in group["tasks"]
    ]
    record.update(point=snap["point"], stage=snap["stage"], object_id=ledger.plan["object_id"])
    return record


def missing(entry, point):
    record = entry.get("details", {})
    fields = {"result":"Результат работы", "model_state":"Состояние модели",
              "decided_on":"Дата решения", "options":"Варианты продолжения"}
    if point == "TPKR":
        fields.update(participant="Участник", document="Оформленный документ",
                      authority="Основание полномочий", verified_by="Кто проверил полномочия")
    gaps = [label for key,label in fields.items() if not record.get(key)]
    if point == "TPKR" and not entry.get("risks"):
        gaps.append("Оценка рисков")
    return gaps


def inspect_decision(ledger, db, entry, snap, head, live):
    """Compare with the exact original selection, even after it has left the current plan."""
    record = entry.get("details", {})
    reasons = []
    person = record.get("participant")
    if person:
        try:
            if _person(db, {"id":person["id"],"revision":person["revision"]}) != person:
                raise ValueError()
        except ValueError:
            reasons.append("Изменилось назначение участника · " + person["name"])
    for key, label in (("document","Документ решения"), ("authority","Основание полномочий")):
        ref = record.get(key)
        if ref:
            try:
                current = _document(ledger, db, {k:ref[k] for k in ("doc_id","sha256","edition","locator")})
                if current != ref:
                    raise ValueError()
            except (ValueError, OSError):
                reasons.append(label + " изменён или недоступен · " + ref["path"])
    for item in record.get("communications", []):
        try:
            resolve_source(ledger.ws, ledger.project, db, item["anchor"])
        except (ValueError, OSError):
            reasons.append(item["channel"] + " · перепроверить «" + item["title"] + "»")
    old = snap["assessment"]
    traces = []
    if live is None:
        reasons.append("Не удалось повторно проверить состав плана")
    elif entry["stamp"] != live["stamp"]:
        from .lifecycle_model import graph, paths
        _, children, _ = graph(snap["rows"])
        for key, state in live["external"].items():
            before = old["external"][key]
            if state == before:
                continue
            delta = state.get("problem") or "Изменился результат проверки"
            if before.get("document") and "document" not in state:
                delta += " · " + before["document"]
            if state.get("calculation_revision") != before.get("calculation_revision"):
                delta = "Изменилась редакция расчёта"
            if state.get("task_revision") != before.get("task_revision"):
                delta = "Изменилась версия задачи"
            changed = [s for s in state.get("communications", []) if s.get("stale")]
            if changed:
                delta = "Проверить источник · " + ", ".join(s["channel"]+" · "+s["title"] for s in changed)
            routes = paths(children, [key])
            leaves = [node for node in routes if not children[node]]
            for leaf in leaves:
                traces.append(dict(reason=delta, ids=routes[leaf]))
        if not traces:
            reasons.append("Изменилось состояние проверок")
    historical = snap["revision"] != head
    if historical:
        reasons.append(f"Состав плана обновлён до версии № {head}")
    gaps = missing(entry, snap["point"])
    return dict(entry, plan_id=ledger.plan_id, missing=gaps, complete=not gaps,
                needs_review=bool(reasons or traces), review_reasons=reasons, trace_count=len(traces),
                traces=traces[:40], historical=historical)


def decision_index(workspace, project_id, object_id=None, offset=0, limit=20):
    """Latest recorded protocol of each plan, including plans with a newer undecided revision."""
    from .lifecycle import Lifecycle, _head, _snapshot
    number(offset, "offset", 0)
    number(limit, "limit", 1, 50)
    base = Lifecycle(workspace, project_id)
    items = []
    with connection(base.path, readonly=True) as db:
        db.execute("begin")
        rows = db.execute("""select p.plan_id,p.name,p.object_id,d.decision_id,d.payload from lifecycle_plans p
            join lifecycle_plan_decisions d on d.decision_id=(
                select max(decision_id) from lifecycle_plan_decisions where plan_id=p.plan_id)
            where (? is null or p.object_id=?) order by d.decision_id desc limit ? offset ?""",
            (object_id,object_id,limit+1,offset)).fetchall()
        for row in rows[:limit]:
            entry = json.loads(row["payload"])
            ledger = Lifecycle(workspace, project_id, row["plan_id"])
            head = _head(db, ledger.plan_id)
            snap = _snapshot(db, entry["revision"], ledger.plan_id)
            try:
                live = ledger._evaluate(db, snap)
            except (ValueError, OSError):
                live = None
            audit = inspect_decision(ledger, db, entry, snap, head, live)
            item = {key:audit[key] for key in ("plan_id","revision","protocol","outcome","actor","needs_review",
                                               "review_reasons","missing","complete","trace_count","historical")}
            item.update(name=row["name"], decision_id=row["decision_id"], object_id=row["object_id"],
                        point=snap["point"], stage=snap["stage"],
                        head=head, paths=[dict(reason=t["reason"], titles=[snap["rows"][k]["title"] for k in t["ids"]])
                                          for t in audit["traces"][:3]])
            items.append(item)
    return bounded(dict(project_id=project_id, items=items, next_offset=offset+limit if len(rows)>limit else None))
