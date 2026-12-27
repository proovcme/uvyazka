"""Local, append-only customer report editions. Opening a report never re-evaluates the plan."""
import json
from decimal import Decimal, localcontext
from datetime import datetime

from .core import connection, encode, now
from .document_tables import number
from .lifecycle import _snapshot, _table
from .lifecycle_bi import project_bi, METRICS
from .review_work import identifier, text

TABLE = "project_status_reports"


def _details(snap):
    report, rows = snap["assessment"], snap["rows"]
    works, risks = [], []
    for key, balance in report.get("balances", {}).items():
        totals = report.get("external", {}).get(key, {}).get("statement", {}).get("totals", {})
        row = {**rows[key], **totals}
        fields = ("title","owner","quantity","unit","contract_quantity","actual","claimed",
                  "currency","rate","paid","finish","completed")
        works.append(dict(key=key, recheck=key in report.get("stale", {}),
                          **{k:row.get(k) for k in fields},
                          **{k:balance.get(k) for k in ("budget","earned","balance")}))
    for scale, cases in report.get("quality", {}).get("risks", {}).items():
        for case in cases:
            row = rows[case["id"]]
            fields = ("title","event","owner","consequence","response","finish","likelihood","impact",
                      "residual_likelihood","residual_impact","assessment")
            risks.append(dict(key=case["id"], scale=rows[scale]["title"], recheck=case["recheck"],
                              incomplete=bool(case["missing"]), **{k:row.get(k) for k in fields}))
    return works, risks


def _changes(before, after):
    baseline = {w["key"]:w for w in before}
    for w in after:
        old = baseline.get(w["key"])
        if not old or old["recheck"] or w["recheck"] or not w["unit"] or old["unit"] != w["unit"]:
            continue
        currency = w["currency"] and old["currency"] == w["currency"]
        with localcontext() as ctx:
            ctx.prec = 44
            w["delta"] = {k:format(Decimal(w[k])-Decimal(old[k]),"f")
                          for k in ("actual","claimed","earned","paid")
                          if w[k] is not None and old[k] is not None and (k in ("actual","claimed") or currency)}


def save_report(workspace, project_id, *, request_id, as_of, compare_to, author, recipient,
                title, distribution, forecast="", plan_id=None, target=None, assumptions=""):
    """Freeze a local edition, including the comparison baseline. Does not sign or send it."""
    identifier(request_id,"request_id")
    for field, value in (("автор",author), ("получатель",recipient), ("название",title), ("доступ",distribution)):
        text(value,field,240)
    if forecast != "":
        text(forecast,"прогноз",2000)
    if plan_id is not None:
        identifier(plan_id,"plan_id")
    if not as_of or not compare_to:
        raise ValueError("Для отчёта нужны две даты")
    spec = dict(title=title,author=author,recipient=recipient,distribution=distribution,
                forecast=forecast,plan_id=plan_id,as_of=as_of,compare_to=compare_to)
    if assumptions:
        spec["assumptions"]=text(assumptions,"исходные условия",500).strip()
    if target is not None:
        if not isinstance(target,dict) or set(target)!={"metric","date","value"} or target["metric"] not in tuple(METRICS):
            raise ValueError("Укажите показатель, дату и ожидаемое количество")
        number(target["value"],"прогноз",0)
        spec["target"]=target
    with connection(workspace.db_path(project_id)) as db:
        db.execute("begin immediate")
        db.execute("""create table if not exists project_status_reports(
            edition integer primary key, request_id text unique not null,
            created_at text not null, specification text not null, payload text not null)""")
        saved = db.execute("select * from project_status_reports where request_id=?",(request_id,)).fetchone()
        if saved:
            if json.loads(saved["specification"]) != spec:
                raise ValueError("Для изменённого отчёта создайте новый выпуск")
            return _header(saved)
        created_at=now()
        if target is not None:
            from .report_control import iso
            if iso(target["date"]) <= max(iso(as_of),datetime.fromisoformat(created_at).astimezone().date()):
                raise ValueError("Для прогноза выберите дату после создания отчёта и конца периода")
        bi = project_bi(workspace,project_id,plan_id,as_of=as_of,compare_to=compare_to,limit=None,_db=db)
        if not bi["plans"]:
            raise ValueError("На конец периода нет сохранённых планов")
        bi["project_name"] = workspace.project(project_id)["name"]
        for plan in bi["plans"]:
            snap = _snapshot(db,plan["revision"],plan["id"])
            plan["works"], plan["risks"] = _details(snap)
            if plan["previous_revision"]:
                old = _snapshot(db,plan["previous_revision"],plan["id"])
                baseline, _ = _details(old)
                _changes(baseline,plan["works"])
            plan["reason"] = snap["reason"]
        # Keep both versions of changed observations, avoid duplicating unchanged messages.
        bi["items"] = [r for r in bi["items"] if r["change"]!="kept" or r["previous"]!=r["current"]]
        bi["total"] = len(bi["items"])
        payload = encode(dict(schema="uvyazka.status/1", **bi))
        cur = db.execute("""insert into project_status_reports(request_id,created_at,specification,payload)
                            values(?,?,?,?)""",(request_id, created_at,encode(spec),payload))
        return _header(db.execute("select * from project_status_reports where edition=?",(cur.lastrowid,)).fetchone())


def _header(row):
    return dict(edition=row["edition"],created_at=row["created_at"],**json.loads(row["specification"]))


def reports(workspace, project_id, edition=None, offset=0, limit=50):
    number(offset,"offset",0)
    number(limit,"limit",1,100)
    if edition is not None:
        number(edition,"edition",1)
    with connection(workspace.db_path(project_id), readonly=True) as db:
        exists = _table(db,TABLE)
        if edition is not None:
            row = db.execute("select * from project_status_reports where edition=?",(edition,)).fetchone() if exists else None
            if row is None:
                raise ValueError("Выпуск не найден в выбранном проекте")
            return dict(**_header(row),data=json.loads(row["payload"]))
        rows = db.execute("""select edition,created_at,specification from project_status_reports
            order by edition desc limit ? offset ?""",(limit+1,offset)).fetchall() if exists else []
        return dict(project_id=project_id, items=[_header(r) for r in rows[:limit]],
                    next_offset=offset+limit if len(rows)>limit else None)
