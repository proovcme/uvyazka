"""An explicitly acknowledged handover, separate from a decision to proceed."""
from datetime import date
import json

from .core import connection,encode,now
from .lifecycle import _table,_head,_snapshot
from .review_work import text
from .cde_publish import principal


def latest(db,plan,revision):
    return db.execute("""select decision_id,payload from lifecycle_plan_decisions
        where plan_id=? and revision=? order by decision_id desc limit 1""",(plan,revision)).fetchone()


def items(db,source,revision):
    row=latest(db,source,revision)
    if not row:
        return []
    decision=json.loads(row["payload"])
    detail=decision.get("details",{})
    options=[(f"option:{i}",o["name"],decision["actor"]) for i,o in enumerate(detail.get("options",[]))
             if o["selected"]]
    if risk:=detail.get("risk_review"):
        options.append(("response",risk["response"],risk["owner"]))
    snap=_snapshot(db,revision,source)
    options.extend(("risk:"+k,v["response"],v["owner"]) for k,v in snap["rows"].items()
                   if v["kind"]=="risk_case" and v.get("response"))
    return [dict(item=k,title=title,owner=owner,protocol=decision["protocol"],decision=row[0],
                 outcome=decision["outcome"]) for k,title,owner in options]


def listing(db,plan=None,revision=None):
    if not _table(db,"lifecycle_transfers"):
        return []
    entries={}
    for row in db.execute("select id,transfer,payload from lifecycle_transfers order by id"):
        e=json.loads(row["payload"])
        if not row["transfer"]:
            if plan and (plan not in (e["source"],e["target"]) or
                         revision<(e["revision"] if plan==e["source"] else e["target_revision"])):
                continue
            entries[row["id"]]=dict(e,id=row["id"],events=[])
        if (t:=entries.get(row["transfer"] or row["id"])) is not None:
            if plan==t["target"] and e.get("target_revision",0)>revision:
                continue
            t["events"].append(dict(id=row["id"],**e))
    for t in entries.values():
        last=t["events"][-1]
        decision=latest(db,t["source"],t["revision"])
        stale=(_head(db,t["source"])!=t["revision"] or not decision or decision[0]!=t["decision"])
        state=last["action"]
        if state not in ("returned","retired","replaced") and stale:
            state="stale"
        t.update(expected=last["id"],status=state,
                 overdue=state in ("sent","accepted","stale") and t["due"]<date.today().isoformat())
    return sorted(entries.values(),key=lambda t:(not t["overdue"],t["due"],t["id"]))


def view(db,plan,revision):
    history=listing(db,plan,revision)
    targets=[]
    choices=[]
    if revision and revision==_head(db,plan):
        targets=[dict(r) for r in db.execute("""select c.plan_id,p.name,p.stage,p.owner,
                   coalesce(max(v.revision),0) revision from lifecycle_cycles c
                   join lifecycle_plans p on p.plan_id=c.plan_id
                   left join lifecycle_plan_versions v on v.plan_id=c.plan_id
                   where c.previous_plan=? and c.previous_revision=? group by c.plan_id order by p.name""",
                   (plan,revision))]
        if targets:
            used={(t["decision"],t["item"]) for t in history if t["source"]==plan and t["status"]!="returned"}
            choices=[i for i in items(db,plan,revision) if (i["decision"],i["item"]) not in used]
    return dict(history=history,targets=targets,choices=choices)


def record(ledger,*,revision,action,actor,reason,transfer=None,expected=None,decision=None,item=None,
           target=None,target_revision=None,owner=None,due=None):
    plan=ledger.plan_id
    event=dict(action=action,actor=text(actor,"участник",200).strip(),account=principal(),at=now(),
               reason=text(reason,"основание",500).strip())
    with connection(ledger.path) as db:
        db.execute("begin immediate")
        if type(revision)!=int or revision!=_head(db,plan):
            raise ValueError("Обновите версию плана")
        if action in ("replace","retired"):
            old=next((x for x in listing(db,plan,revision) if x["id"]==transfer and x["source"]==plan),None)
            if (not old or type(transfer)!=int or type(expected)!=int or old["expected"]!=expected
                    or old["status"]!="stale"):
                raise ValueError("Проверьте исходную передачу и версию журнала")
            event["review_revision"]=revision
        if action in ("sent","replace"):
            if (action=="sent" and transfer is not None) or type(decision)!=int or type(target_revision)!=int:
                raise ValueError("Укажите основание и этап назначения")
            state=view(db,plan,revision)
            choice=next((x for x in state["choices"] if x["decision"]==decision and x["item"]==item),None)
            dest=next((x for x in state["targets"] if x["plan_id"]==target and x["revision"]==target_revision),None)
            if not dest or not choice:
                raise ValueError("Обязательство уже передано или связь этапов изменилась")
            if not isinstance(due,str) or date.fromisoformat(due).isoformat()!=due:
                raise ValueError("Проверьте срок")
            event.update(choice,source=plan,source_name=ledger.plan["name"],revision=revision,
                         target=target,target_name=dest["name"],target_revision=target_revision,
                         initial_owner=choice["owner"],due=due)
            event["owner"]=text(owner,"ответственный",200).strip()
            if action=="replace":
                event.update(action="sent",previous=transfer,previous_protocol=old["protocol"])
                transfer=None
        elif action!="retired":
            if type(transfer)!=int or type(expected)!=int:
                raise ValueError("Укажите передачу и версию журнала")
            t=next((t for t in listing(db,plan,revision) if t["id"]==transfer and t["target"]==plan),None)
            allowed={"sent":("accepted","returned"),"accepted":("completed",)}
            if not t or t["expected"]!=expected or action not in allowed.get(t["status"],()):
                raise ValueError("Обновите журнал и проверьте этап, протокол и состояние обязательства")
            event["target_revision"]=revision
        db.execute("""create table if not exists lifecycle_transfers(
                   id integer primary key,transfer integer,payload text not null)""")
        eid=db.execute("insert into lifecycle_transfers(transfer,payload) values(?,?)",(transfer,encode(event))).lastrowid
        if action=="replace":
            link=dict(action="replaced",successor=eid,protocol=event["protocol"],actor=event["actor"],
                      account=event["account"],reason=event["reason"],at=event["at"],review_revision=revision)
            db.execute("insert into lifecycle_transfers(transfer,payload) values(?,?)",(old["id"],encode(link)))
    return dict(transfer=transfer or eid,expected=eid)
