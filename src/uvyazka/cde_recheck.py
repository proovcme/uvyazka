"""Persist the old and new measurements, including rows that cannot be paired."""
from collections import Counter
import json

from .review_work import text
from .lifecycle import _table


def snapshot(row):
    v=row["vertical"]
    point=(row.get("readings") or [None,None])[1]
    return dict(xy=[point["x"],point["y"]] if point else None,line=row["line"],id=row["id"],handles=row["handles"],target=v["target"],
                measured=v["z"][1],delta=v["delta"][1],limit=v["limit"],status=v["status"])


def compare(db,key,reg,settings,data):
    if not settings or not settings.get("previous"):
        return
    previous=settings["previous"]
    if type(previous)!=int or not _table(db,"cde_surveys"):
        raise ValueError("Выберите исходную проверку")
    old=db.execute("select payload from cde_surveys where source_id=? and registration=? and id=?",
                   (key,reg["id"],previous)).fetchone()
    if not old:
        raise ValueError("Проверки должны относиться к одной привязке")
    before=json.loads(old[0])
    a,b=before.get("vertical"),data["vertical"]
    if not a or not b or any(a[k].casefold()!=b[k].casefold() for k in ("datum","benchmark")):
        raise ValueError("Нужны один репер и одна система высот")
    reason=text(settings.get("reason"),"основание повторной проверки",500)
    def unique(rows):
        freq=Counter(r["id"].casefold() for r in rows)
        return {r["id"].casefold():r for r in rows if r["id"] and freq[r["id"].casefold()]==1
                and r["vertical"]["status"]!="invalid"}
    from .cde_survey import number
    radius=number(settings.get("radius"),optional=True,limit=True)
    if radius is not None:
        frames={tuple(s[k].strip().casefold() for k in ("system","axes")) for s in reg["sources"]}
        if not 0.000001<=radius<=1000000:
            raise ValueError("Радиус поиска от 0,000001 до 1 000 000 мм")
        if len(frames)!=1 or any(v in {"","—","?","-","нет"} or v.startswith(("не ","неизвест"))
                for v in next(iter(frames))):
            raise ValueError("Для поиска по XY подтвердите общую систему координат и направления осей")
    old_rows=unique(before["rows"])
    new_rows=unique(data["rows"])
    pairs=[]
    used=set()
    for r in data["rows"]:
        name=r["id"].casefold()
        l=old_rows.get(name)
        if name not in new_rows or not l or l["handles"]!=r["handles"]:
            pairs.append(dict(before=None,after=snapshot(r),state="unpaired",change=None))
            continue
        used.add(l["line"])
        left,right=snapshot(l),snapshot(r)
        pairs.append(evaluate(left,right))
    pairs.extend(dict(before=snapshot(r),after=None,state="unpaired",change=None)
                 for r in before["rows"] if r["line"] not in used)
    data["recheck"]=dict(radius=radius,previous=previous,reason=reason,sha256=before["sha256"],
                         before=a.get("passport"),after=b.get("passport"),rows=pairs,
                         counts=dict(Counter(r["state"] for r in pairs)))


def evaluate(left,right):
    change=None
    if None in (left["delta"],right["delta"]) or "missing" in (left["status"],right["status"]):
        state="missing"
    else:
        change=right["delta"]-left["delta"]
        state=("resolved" if (left["status"],right["status"])==("exceeded","within") else
               "new" if (left["status"],right["status"])==("within","exceeded") else
               "changed" if change or left["limit"]!=right["limit"] or left["target"]!=right["target"] else "same")
    return dict(before=left,after=right,state=state,change=change)


def events(db):
    history={}
    if _table(db,"cde_pairs"):
        for r in db.execute("select * from cde_pairs order by id"):
            history.setdefault(r["survey"],[]).append(dict(id=r["id"],**json.loads(r["payload"])))
    return history


def nearby(old,new,radius):
    """Use actual POINT positions in the registered XY frame, in millimetres."""
    from math import floor,hypot
    from collections import defaultdict
    cells=defaultdict(list)
    def cell(p):
        return tuple(floor(n/radius) for n in p["xy"])
    for row in new:
        if row.get("xy"):
            cells[cell(row)].append(row)
    for a in old:
        if not a.get("xy"):
            continue
        x,y=cell(a)
        for i in range(x-1,x+2):
            for j in range(y-1,y+2):
                for b in cells.get((i,j),()):
                    if a["handles"]==b["handles"]:
                        continue
                    dx,dy=[q-p for p,q in zip(a["xy"],b["xy"])]
                    distance=hypot(dx,dy)
                    if distance<=radius:
                        yield dict(before=a,after=b,method="xy",distance=distance,dx=dx,dy=dy)


def proposals_for(rows,radius):
    def candidates(side):
        items=[r[side] for r in rows if r["state"]=="unpaired" and r[side]
               and r[side]["status"] not in ("invalid","missing") and all(r[side]["handles"])]
        counts=Counter(tuple(r["handles"]) for r in items)
        return {tuple(r["handles"]):r for r in items if counts[tuple(r["handles"])]==1}
    old,new=candidates("before"),candidates("after")
    pairs=[dict(before=a,after=new[path],method="path") for path,a in old.items() if path in new]
    if radius:
        for p in nearby(old.values(),new.values(),radius):
            if len(pairs)>=2000:
                raise ValueError("Более 2000 вариантов. Уменьшите радиус поиска")
            pairs.append(p)
    return sorted(pairs,key=lambda p:(p["before"]["line"],p.get("distance",-1),p["after"]["line"]))


def apply_events(report,history,detail=True):
    rows=report["rows"]
    proposals=proposals_for(rows,report.get("radius"))
    latest={(e["before"],e["after"]):e for e in history}
    taken=set()
    for p in proposals:
        a,b=p["before"],p["after"]
        e=latest.get((a["line"],b["line"]))
        p["state"]=e["decision"] if e else "open"
        if p["state"]=="accept":
            taken.update(((0,a["line"]),(1,b["line"])))
            rows.append(dict(**evaluate(a,b),decision=e))
    pending=Counter()
    for p in proposals:
        a,b=p["before"]["line"],p["after"]["line"]
        if p["state"]=="open":
            if (0,a) in taken or (1,b) in taken:
                p["state"]="blocked"
            else:
                pending.update(((0,a),(1,b)))
    for p in proposals:
        p["conflict"]=p["state"]=="open" and max(pending[0,p["before"]["line"]],pending[1,p["after"]["line"]])>1
    report["conflicts"]=sum(p["conflict"] for p in proposals)
    def key(r):
        return (0,r["before"]["line"]) if r["before"] else (1,r["after"]["line"])
    report["rows"]=[r for r in rows if r["state"]!="unpaired" or key(r) not in taken]
    report["counts"]=dict(Counter(r["state"] for r in report["rows"]))
    report["pair_counts"]=dict(Counter(p["state"] for p in proposals))
    if detail:
        report.update(proposals=proposals,history=history)


def decide(ws,project,key,*,survey,before,after,decision,reason,expected):
    from . import cde_publish as pub
    from .core import connection,encode,now
    from .cde_coordinates import records
    from .cde_survey import listing
    if any(type(x)!=int for x in (survey,before,after,expected)) or decision not in ("accept","reject","open"):
        raise ValueError("Проверьте строки и решение")
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"editor")
        item=next((x for x in listing(db,records(db,{key}),detail=True) if x["id"]==survey),None)
        if not item or not item.get("recheck") or item["outdated"] or item["vertical"]["outdated"]:
            raise ValueError("Нужна актуальная повторная проверка")
        report=item["recheck"]
        if (report["history"] or [{"id":0}])[-1]["id"]!=expected:
            raise ValueError("Решения изменились. Обновите сравнение")
        match=next((p for p in report["proposals"] if (p["before"]["line"],p["after"]["line"])==(before,after)),None)
        if not match or match["state"]=="blocked" or (decision=="open")==(match["state"]=="open"):
            raise ValueError("Недоступная пара или решение. Сначала отмените предыдущее решение")
        payload=dict(method=match["method"],distance=match.get("distance"),radius=report.get("radius"),
                     before=before,after=after,decision=decision,reason=text(reason,"основание",500),
                     old=match["before"]["id"],new=match["after"]["id"],actor=pub.principal(),recorded_at=now())
        db.execute("create table if not exists cde_pairs(id integer primary key,survey integer,payload text)")
        db.execute("insert into cde_pairs(survey,payload) values(?,?)",(survey,encode(payload)))
        return next(x["recheck"] for x in listing(db,records(db,{key}),detail=True) if x["id"]==survey)
