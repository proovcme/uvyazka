"""A profile has one current revision per discipline, lifecycle stage and file format."""
import json
from .core import connection, encode, now
from . import cde_publish as pub
from .model_delivery import snapshot, saved_rule, _evaluate
from .review_work import text
from .lifecycle import _table


def field(value, name):
    return " ".join(text(value, name, 100).split())


def publish(ws, project, *, discipline, stage, rules, reason, expected=0):
    discipline = field(discipline, "дисциплина")
    stage = field(stage, "этап")
    reason = text(reason, "основание", 500)
    if (type(expected) is not int or not isinstance(rules, list) or not 1 <= len(rules) <= 32
            or not all(type(uid) is int for uid in rules) or len(set(rules)) != len(rules)):
        raise ValueError("Выберите от 1 до 32 разных правил")
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        db.execute("""create table if not exists delivery_profiles(
            id integer primary key, scope text, revision integer, at text, payload text,
            unique(scope,revision))""")
        sources = []
        formats = set()
        for uid in rules:
            dataset, rule = saved_rule(db, uid)
            model = snapshot(db, dataset, "editor")
            fmt = model["source"].get("format")
            if not fmt:
                raise ValueError("В снимке не определён формат")
            formats.add(fmt.upper())
            sources.append(dict(uid=uid, dataset=dataset, basis=rule["basis"], section=rule["section"]))
        if len(formats) != 1:
            raise ValueError("Выберите правила одного формата")
        fmt = formats.pop()
        scope = encode([discipline.casefold(),stage.casefold(),fmt])
        head = db.execute("select * from delivery_profiles where scope=? order by revision desc limit 1",
                          (scope,)).fetchone()
        if (head["id"] if head else 0) != expected:
            raise ValueError("Для этого сочетания уже есть профиль. Откройте актуальную редакцию")
        if head:
            for prev in json.loads(head["payload"])["rules"]:
                snapshot(db, prev["dataset"], "editor")
        revision = head["revision"]+1 if head else 1
        data = dict(profile=json.loads(head["payload"])["profile"] if head else
                    db.execute("select coalesce(max(id),0)+1 from delivery_profiles").fetchone()[0],
                    discipline=discipline, stage=stage, format=fmt, rules=sources, reason=reason,
                    title=f"{discipline} · {stage} · {fmt}", actor=pub.principal())
        stamp = now()
        uid = db.execute("insert into delivery_profiles(scope,revision,at,payload) values(?,?,?,?)",
                         (scope,revision,stamp,encode(data))).lastrowid
    return dict(id=uid,revision=revision,at=stamp,**data)


def apply(ws, project, *, uid, dataset, expected=0):
    if type(uid) is not int or type(expected) is not int:
        raise ValueError("Выберите редакцию профиля")
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        row = _table(db,"delivery_profiles") and db.execute("""select * from delivery_profiles
            where id=? and id=(select max(id) from delivery_profiles where scope=(
                select scope from delivery_profiles where id=?))""",(uid,uid)).fetchone()
        if not row:
            raise ValueError("Нужна действующая редакция профиля")
        spec = json.loads(row["payload"])
        m = snapshot(db,dataset,"editor")
        if (m["source"].get("format") or "").upper() != spec["format"]:
            raise ValueError("Формат снимка не соответствует профилю")
        db.execute("""create table if not exists delivery_runs(id integer primary key, profile integer,
            dataset text, at text, payload text)""")
        current = db.execute("select coalesce(max(id),0) from delivery_runs where profile=? and dataset=?",
                             (spec["profile"],dataset)).fetchone()[0]
        if current != expected:
            raise ValueError("Результат уже обновлён. Откройте свежий срез")
        checks = []
        for source in spec["rules"]:
            _, rule = saved_rule(db,source["uid"])
            r = _evaluate(ws,project,dataset=dataset,section=rule["section"],minimum=rule["minimum"],
                          fields=rule["fields"],basis=rule["basis"],constraints=rule.get("constraints",{}),
                          transaction=db,expected=0,replay=True)
            checks.append(dict(uid=source["uid"], **{k:r[k] for k in (
                "basis","section","minimum","fields","constraints","total","invalid","missing","mismatch","passed")}))
        stamp = now()
        data = dict(uid=uid,revision=row["revision"],title=spec["title"],checks=checks,
                    passed=all(c["passed"] for c in checks),actor=pub.principal(),sha256=m["source"]["sha256"])
        rid = db.execute("insert into delivery_runs(profile,dataset,at,payload) values(?,?,?,?)",
                         (spec["profile"],dataset,stamp,encode(data))).lastrowid
    return dict(id=rid,profile=spec["profile"],dataset=dataset,at=stamp,**data)
