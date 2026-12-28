"""Immutable XY registrations. Recompute from the two source snapshots on write."""
from math import atan2, cos, sin, hypot
import json

from . import cde_publish as pub
from .core import connection, encode, now
from .lifecycle import _table
from .review_work import text

MM={"mm":1,"cm":10,"m":1000,"km":1000000}


def transform(points):
    (a,b,c),(d,e,f)=points
    x,y=b[0]-a[0],b[1]-a[1]
    u,v=e[0]-d[0],e[1]-d[1]
    if min(hypot(x,y),hypot(u,v))<1e-8:
        raise ValueError("Точки A и B должны различаться")
    angle=atan2(y*u-x*v,x*u+y*v)
    def rotate(p):
        return p[0]*cos(angle)-p[1]*sin(angle), p[0]*sin(angle)+p[1]*cos(angle)
    dx,dy=rotate(d)
    if (c is None)!=(f is None):
        raise ValueError("Выберите контрольную точку на обеих редакциях")
    error=None
    if c is not None:
        if min(hypot(p[0]-q[0],p[1]-q[1]) for p,q in ((a,c),(b,c),(d,f),(e,f)))<1e-8:
            raise ValueError("Точка C должна отличаться от A и B")
        rx,ry=rotate((f[0]-d[0],f[1]-d[1]))
        error=hypot(c[0]-a[0]-rx,c[1]-a[1]-ry)
    return dict(angle=angle,translation=[a[0]-dx,a[1]-dy],errorB=abs(hypot(x,y)-hypot(u,v)),errorC=error)


def _history(db,keys):
    history=[dict(r) for r in db.execute("select source_id,version,path,doc_id,sha256 from cde_versions order by version desc")
             if r["source_id"] in keys]
    for key in keys:
        pub.models(db,[r for r in history if r["source_id"]==key])
    return {r["version"]:r for r in history}


def _outdated(pair,history):
    versions={s["version"] for s in pair}
    for s in pair:
        item=history.get(s["version"])
        if not item or (item.get("snapshot") or {}).get("dataset_id")!=s["dataset"]:
            return "Снимок обновлён или недоступен"
    # An intermediate revision between two selected snapshots is already covered.
    covered=set(versions)
    for version in versions:
        trail=set()
        cursor=history[version].get("previous")
        while cursor in history and cursor not in trail:
            if cursor in versions:
                covered.update(trail)
                break
            trail.add(cursor)
            cursor=history[cursor].get("previous")
    for r in history.values():
        if r["version"] not in covered and r.get("previous") in covered:
            return "Получена следующая редакция"
    return None


def records(db,keys,*,detail=False):
    if not keys or not _table(db,"cde_registrations"):
        return []
    history=_history(db,keys)
    rows=[]
    for r in db.execute("select * from cde_registrations order by id desc"):
        if r["source_id"] in keys:
            data=json.loads(r["payload"])
            if not detail:
                data.pop("grids",None)
            status=_outdated(data["sources"]+list(data.get("xref",{}).values()),history)
            if status:
                pinned=[ref["source"] for ref in data.get("refs",[]) if ref.get("source")]
                for ref in data.get("refs",[]):
                    if ref.get("source"):
                        same_file=[s for s in pinned if s["path"]==ref["source"]["path"]]
                        if reason:=_outdated(same_file,history):
                            ref["outdated"]=reason
                            status=f'Xref · {ref["name"]} · {reason}'
            if not status and not data.get("model_space_only") and any(
                    s.get("path","").lower().endswith(".dwg") for s in data["sources"]):
                status="Перепроверьте опоры DWG после исключения служебных блоков"
            rows.append(dict(id=r["id"],source_id=r["source_id"],outdated=status,**data))
    return rows


def save(ws,project,key,*,previous,version,sources,basis,expected=0,xref=None):
    from .cde_alignment import scene
    if (any(type(x)!=int for x in (previous,version,expected)) or not isinstance(sources,list)
            or len(sources)!=2 or not all(isinstance(s,dict) for s in sources)):
        raise ValueError("Нужны два снимка и опорные точки")
    with connection(ws.db_path(project),readonly=True) as db:
        pub.require(db,key,"editor")
    view=scene(ws,project,key,version,previous,xref)
    pair=[]
    coords=[]
    for request,layer in zip(sources,view["layers"]):
        unit=request.get("unit")
        ids=request.get("handles")
        if (layer["dataset"]!=request.get("dataset") or not isinstance(unit,str) or unit not in MM
                or not isinstance(ids,list) or len(ids)!=3):
            raise ValueError("Проверьте редакцию и единицы")
        points={e["id"]:e["points"][0] for e in layer["entities"] if e["focus"] and not e["raw"]}
        if any(not isinstance(k,str) or k not in points for i,k in enumerate(ids) if i<2 or k is not None):
            raise ValueError("Выберите доступные опорные точки")
        metadata={k:text(request.get(k),label,180).strip() for k,label in (
            ("system","система координат"),("heights","система высот"),("axes","направления осей"))}
        raw=[points[k] if k else None for k in ids]
        coords.append([[n*MM[unit] for n in p] if p else None for p in raw])
        pair.append(dict(**layer["source"],dataset=layer["dataset"],handles=ids,points=raw,
                         unit=unit,declared=layer["unit"],**metadata))
    entry=dict(previous=previous,version=version,sources=pair,model_space_only=True,basis=text(basis,"основание",500),
               actor=pub.principal(),recorded_at=now(),result=transform(coords))
    from .cde_grid_delta import compare
    entry["xref"]={r["key"]:dict(version=r["source"]["version"],dataset=r["source"]["dataset"])
                   for r in view["refs"] if r.get("source")}
    entry["refs"]=view["refs"]
    for ref in entry["refs"]:
        i=int(ref["key"].split(":")[0])
        layer=view["layers"][i]
        ref["anchors"]=[e["id"] for e in layer["entities"] if e["id"] in pair[i]["handles"]
                        and ref["key"] in e.get("dependencies",[])]
    entry["tilted"]=sum(l["blocks"].get("tilted",0) for l in view["layers"])
    entry["grids"]=compare(view["layers"],entry)
    if entry["grids"]:
        from collections import Counter
        entry["grid_counts"]=dict(Counter(cell["state"] for grid in entry["grids"] for cell in grid["cells"]))
        entry["grid_counts"]["groups"]=len(entry["grids"])
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"editor")
        if reason:=_outdated(pair+list(entry["xref"].values()),_history(db,{key})):
            raise ValueError(reason+". Обновите сравнение")
        db.execute("""create table if not exists cde_registrations(id integer primary key,
                   source_id text,previous integer,version integer,payload text)""")
        last=db.execute("select max(id) from cde_registrations where source_id=? and previous=? and version=?",
                        (key,previous,version)).fetchone()[0] or 0
        if expected!=last:
            raise ValueError("Привязка уже обновлена. Откройте сравнение заново")
        rid=db.execute("insert into cde_registrations(source_id,previous,version,payload) values(?,?,?,?)",
                       (key,previous,version,encode(entry))).lastrowid
    return dict(id=rid,**entry)
