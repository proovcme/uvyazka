"""Translate selected equipment comparisons into scoped, evidence-backed control items."""
import json

from .document_tables import fingerprint
from .equipment_comparison import FIELDS, PROFILES, ROLES
from .equipment_kit import REVISION
from .review_work import identifier


def condition(item):
    return ".".join(item[k] for k in ("left", "right", "field"))


def load_kit(db, object_id, run_id, cache):
    key = (object_id, run_id)
    if key not in cache:
        if not db.execute("select 1 from sqlite_master where type='table' and name='equipment_kit_runs'").fetchone():
            raise ValueError("Нет сохранённых сверок")
        row = db.execute("select payload from equipment_kit_runs where run_id=? and object_id=?",
                         (run_id, object_id)).fetchone()
        if not row:
            raise ValueError("Сверка объекта не найдена")
        cache[key] = json.loads(row[0])
    return cache[key]


def import_cards(db, plan, rows, selection):
    if not plan["object_id"]:
        raise ValueError("Для переноса выберите план конкретного объекта")
    if not isinstance(selection, dict) or set(selection) != {"run_id", "requirement_id", "conditions"}:
        raise ValueError("Нужны запуск сверки, требование и выбранные условия")
    req = identifier(selection["requirement_id"], "requirement_id")
    if rows.get(req, {}).get("kind") != "requirement":
        raise ValueError("Выберите требование текущего плана")
    run_id = identifier(selection["run_id"], "run_id")
    kit = load_kit(db, plan["object_id"], run_id, {})
    items = {condition(i): i for i in kit["items"]}
    keys = selection["conditions"]
    if (not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k in items for k in keys)
            or len(keys) != len(set(keys))):
        raise ValueError("Выберите разные условия из сохранённой сверки")
    result = []
    for key in sorted(keys):
        item = items[key]
        # Retain downstream links when a later run supersedes this pair for the same requirement.
        uid = "kit-" + fingerprint([plan["plan_id"], req, kit["profile"], key])[:40]
        old = rows.get(uid)
        if old and (old.get("kit_item") != key or old.get("depends") != [req]):
            raise ValueError("Изменены связи ранее перенесённого условия. Проверьте карточку")
        if old and old["kit_run"] == run_id:
            continue
        left, right = item["left"], item["right"]
        card = old.copy() if old else dict(
            id=uid, kind="check", title=f"{FIELDS[item['field']]} · {ROLES[left]} и {ROLES[right]}",
            owner=plan["owner"], role="validation" if "tz" in (left, right) else "verification",
            basis=f"{PROFILES[kit['profile']][0]} · {item['reason']}", depends=[req],
            object_id=plan["object_id"], kit_item=key)
        card.update(kit_run=run_id, basis=f"{PROFILES[kit['profile']][0]} · {item['reason']}")
        result.append(card)
    return result


def evaluate_kit(workspace, project_id, db, row, state, cache):
    kit = load_kit(db, row["object_id"], row["kit_run"], cache)
    roles = list(kit["sources"])
    items = kit["items"]
    details = {}
    if row.get("kit_item"):
        items = [i for i in items if condition(i) == row["kit_item"]]
        if len(items) != 1:
            raise ValueError("В сверке нет выбранного условия")
        item = items[0]
        roles = [item["left"], item["right"]]
        values = {}
        for role, side in zip(roles, ("left_evidence", "right_evidence")):
            values[role] = [dict(value=e["value"], page=e["source"]["page_number"],
                                 qualifier=e["qualifier"], basis=e.get("basis"), excerpt=e["excerpt"])
                            for e in item[side]]
        details = dict(status=item["status"], reason=item["reason"], values=values, field=item["field"])
    sources = {role: kit["sources"][role] for role in roles}
    counts = {s: sum(i["status"] == s for i in items) for s in kit["counts"]}
    state["kit"] = dict(counts=counts, sources=sources, profile=kit["profile"], **details)
    for source in sources.values():
        key = (source["doc_id"], source["sha256"], source["parser_revision"])
        if key not in cache:
            record, _ = workspace.source_record(project_id, source["doc_id"], _db=db)
            live = workspace.source_state(project_id, source["doc_id"], full_hash=True, _db=db)
            cache[key] = (live["status"] == "content_hash_matches" and
                          all(record[k] == source[k] for k in ("parser_revision", "sha256")))
        if kit["method"] != REVISION or not cache[key]:
            raise ValueError("Перепроверить комплект оборудования")
    state["matched"] = bool(items) and all(i["status"] == "match" for i in items)
    if row.get("kit_item") and any(p["status"] != "text" or p.get("truncated")
                                   for role in roles for p in kit["coverage"][role]):
        state["matched"] = False
        state["problem"] = "Проверьте страницы с OCR, пропусками или неполным чтением"
