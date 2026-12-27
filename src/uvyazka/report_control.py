"""Local reporting calendar, dated forecasts and explicit requests for a decision."""
from calendar import monthrange
from datetime import date, datetime, timedelta
import json

from .core import connection, encode, now
from .document_tables import number
from .lifecycle import _table
from .lifecycle_bi import METRICS
from .project_reports import TABLE, _header
from .review_work import text, identifier

EVENTS = "project_report_actions"
FORMS = {
    "schedule": {"title","owner","recipient","first","frequency","plan_id"},
    "attach": {"schedule","due","edition"},
    "delivered": {"schedule","due","evidence","sent_on"},
    "request": {"edition","line","title","owner","due"},
    "resolve": {"request","decision","note"},
}


def iso(value):
    try:
        if isinstance(value,str) and date.fromisoformat(value).isoformat()==value:
            return date.fromisoformat(value)
    except ValueError:
        pass
    raise ValueError("Укажите дату в формате ГГГГ-ММ-ДД")


def dates(start, frequency, end):
    """Anchor month-end dates to the original day, including after February."""
    day = start
    while day <= end:
        yield day.isoformat()
        if frequency=="monthly":
            year, month = day.year + (day.month==12), day.month%12+1
            day = date(year,month,min(start.day,monthrange(year,month)[1]))
        else:
            day += timedelta(days=7 if frequency=="weekly" else 14)


def _events(db):
    if not _table(db,EVENTS):
        return []
    return [dict(id=r["id"],created_at=r["created_at"],actor=r["actor"],action=r["action"],
                 **json.loads(r["payload"])) for r in db.execute("select * from project_report_actions order by id")]


def _edition(db, edition):
    number(edition,"edition",1)
    if _table(db,TABLE):
        row=db.execute("select * from project_status_reports where edition=?",(edition,)).fetchone()
        if row:
            return _header(row),json.loads(row["payload"])
    raise ValueError("Выпуск не найден в выбранном проекте")


def _plans(db):
    return {r[0]:r[1] for r in db.execute("select plan_id,name from lifecycle_plans")} if _table(db,"lifecycle_plans") else {}


def _protocols(db):
    if not _table(db,"lifecycle_plan_decisions"):
        return []
    return [dict(id=r[0],plan_id=r[1],revision=r[2],protocol=r[3],outcome=r[4],recorded_at=r[5])
            for r in db.execute("""select decision_id,plan_id,revision,json_extract(payload,'$.protocol'),
                 json_extract(payload,'$.outcome'),json_extract(payload,'$.recorded_at')
                 from lifecycle_plan_decisions order by decision_id desc""")]


def _validate(db, events, action, values, today):
    if action not in FORMS or set(values)!=FORMS[action]:
        raise ValueError("Проверьте состав полей действия")
    for k in ("title","recipient","owner","note","evidence"):
        if k in values:
            text(values[k],k,500)
    def parent(key,kind):
        number(values[key],key,1)
        item=next((x for x in events if x["id"]==values[key] and x["action"]==kind),None)
        if item is None:
            raise ValueError("Основание отсутствует в проекте")
        return item
    if action=="schedule":
        if values["frequency"] not in ("weekly","fortnight","monthly"):
            raise ValueError("Неизвестная периодичность")
        iso(values["first"])
        if values["plan_id"] is not None and identifier(values["plan_id"],"plan_id") not in _plans(db):
            raise ValueError("План не найден")
    elif action in ("attach","delivered"):
        rule=parent("schedule","schedule")
        due=iso(values["due"])
        if due>today or values["due"] not in dates(iso(rule["first"]),rule["frequency"],due):
            raise ValueError("Дата не соответствует наступившему сроку регламента")
        chain={x["action"]:x for x in events if x.get("schedule")==rule["id"] and x["due"]==values["due"]}
        if action in chain:
            raise ValueError("Отметка уже зарегистрирована")
        if action=="attach":
            header,_=_edition(db,values["edition"])
            if (header["as_of"],header["plan_id"],header["recipient"].strip().casefold()) != (
                    values["due"],rule["plan_id"],rule["recipient"].strip().casefold()):
                raise ValueError("Нужен выпуск на эту дату с тем же получателем и составом")
        else:
            if "attach" not in chain:
                raise ValueError("Сначала укажите подготовленный выпуск")
            header,_=_edition(db,chain["attach"]["edition"])
            created=datetime.fromisoformat(header["created_at"]).astimezone().date()
            if not created<=iso(values["sent_on"])<=today:
                raise ValueError("Дата передачи должна быть между выпуском и сегодняшним днём")
    elif action=="request":
        iso(values["due"])
        header,report=_edition(db,values["edition"])
        line=number(values["line"],"line",1,len(report["items"]))
        if any(x["action"]=="request" and x["edition"]==header["edition"] and x["line"]==line for x in events):
            raise ValueError("У этой строки уже есть запрос")
        item=report["items"][line-1]
        plan=next(p for p in report["plans"] if p["id"]==item["plan_id"])
        values.update(source=dict(plan_id=plan["id"],plan=plan["name"],revision=item["revision"],
                                  key=item["key"],title=item["title"],reason=item["reason"],
                                  change=report["changes"][item["change"]]))
    elif action=="resolve":
        request=parent("request","request")
        if any(x.get("request")==request["id"] for x in events):
            raise ValueError("Протокол уже связан с запросом")
        number(values["decision"],"decision",1)
        source=request["source"]
        protocol=next((p for p in _protocols(db) if p["id"]==values["decision"]),None)
        if not protocol or protocol["plan_id"]!=source["plan_id"] or protocol["revision"]<source["revision"]:
            raise ValueError("Выберите протокол этого плана по исходной или более поздней версии")
        values.update(protocol=protocol)


def record_action(workspace, project_id, *, request_id, actor, action, fields):
    identifier(request_id,"request_id")
    text(actor,"автор",200)
    if not isinstance(fields,dict) or not isinstance(action,str):
        raise ValueError("Нужны вид действия и его поля")
    payload=dict(fields)
    if action=="schedule":
        payload.setdefault("plan_id",None)
    signature=encode([actor,action,payload])
    with connection(workspace.db_path(project_id)) as db:
        db.execute("begin immediate")
        db.execute("""create table if not exists project_report_actions(
            id integer primary key, request_id text unique not null, signature text not null,
            created_at text not null, actor text not null, action text not null, payload text not null)""")
        saved=db.execute("select id,signature from project_report_actions where request_id=?",(request_id,)).fetchone()
        if saved:
            if saved["signature"]!=signature:
                raise ValueError("Повтор запроса с другим содержанием")
            return dict(id=saved["id"],action=action)
        _validate(db,_events(db),action,payload,date.today())
        cur=db.execute("""insert into project_report_actions(request_id,signature,created_at,actor,action,payload)
            values(?,?,?,?,?,?)""",(request_id,signature,now(),actor,action,encode(payload)))
        return dict(id=cur.lastrowid,action=action)


def _forecasts(db, headers, today):
    for h in headers:
        target=h.get("target")
        if not target:
            continue
        same=[x for x in headers if x["edition"]>h["edition"] and x["as_of"]==target["date"]
              and x["plan_id"]==h["plan_id"] and x["recipient"].strip().casefold()==h["recipient"].strip().casefold()]
        point=dict(edition=h["edition"],title=h["title"],author=h["author"],as_of=h["as_of"],
                   metric=METRICS[target["metric"]],expected=target["value"],date=target["date"],
                   actual=None,delta=None,observed=None,assumptions=h.get("assumptions",""),
                   status="pending" if target["date"]>=today else "missing")
        if same:
            observation=min(same,key=lambda x:x["edition"])
            _,before=_edition(db,h["edition"])
            _,after=_edition(db,observation["edition"])
            point.update(observed=observation["edition"],observed_assumptions=observation.get("assumptions",""))
            if {p["id"] for p in before["plans"]}!={p["id"] for p in after["plans"]}:
                point["status"]="scope"
            elif point["assumptions"]!=point["observed_assumptions"]:
                point["status"]="basis"
            elif all(target["metric"] in p["counts"] for p in after["plans"]):
                actual=sum(p["counts"][target["metric"]] for p in after["plans"])
                point.update(status="compared",actual=actual,delta=actual-target["value"])
            else:
                point["status"]="missing"
        yield point


def report_control(workspace, project_id):
    today=date.today()
    with connection(workspace.db_path(project_id),readonly=True) as db:
        db.execute("begin")
        headers=[_header(r) for r in db.execute("""select edition,created_at,specification
                from project_status_reports order by edition desc""")] if _table(db,TABLE) else []
        events=_events(db)
        marks={(e["schedule"],e["due"],e["action"]):e for e in events if "schedule" in e}
        resolutions={e["request"]:e for e in events if e["action"]=="resolve"}
        calendar,requests,rules=[],[],[]
        for e in events:
            if e["action"]=="schedule":
                rules.append(e)
                for due in dates(iso(e["first"]),e["frequency"],today+timedelta(days=42)):
                    attached=marks.get((e["id"],due,"attach"))
                    sent=marks.get((e["id"],due,"delivered"))
                    state="delivered" if sent else "prepared" if attached else (
                        "overdue" if due<today.isoformat() else "today" if due==today.isoformat() else "upcoming")
                    calendar.append(dict(schedule=e["id"],due=due,status=state,
                                         edition=attached["edition"] if attached else None,delivery=sent))
            if e["action"]=="request":
                requests.append(dict(e,resolution=resolutions.get(e["id"])))
        return dict(project_id=project_id,today=today.isoformat(),plans=_plans(db),schedules=rules,
                    calendar=sorted(calendar,key=lambda x:x["due"]),requests=requests,
                    forecasts=list(_forecasts(db,headers,today.isoformat())),editions=headers,protocols=_protocols(db))
