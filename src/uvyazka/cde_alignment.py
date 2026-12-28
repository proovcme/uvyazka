"""Local CAD comparison sheet. Only bounded, decoded XY primitives leave SQLite."""
import json
from math import atan, ceil, isfinite, pi, sin
from pathlib import Path

from .cde_cad_plot import _shape, _bounds
from .cde_models import compare
from .core import connection
from .cde_points import expand,xyz


def _point(v):
    if isinstance(v,dict):
        v=[v.get("x"),v.get("y")]
    if isinstance(v,(list,tuple)) and len(v)>=2 and all(type(x) in (float,int) and isfinite(x) and abs(x)<1e15 for x in v[:2]):
        return v[:2]


def polyline(attr,fmt):
    """Signed bulge is the tangent of a quarter of the included angle in OCS."""
    dxf=fmt=="DXF"
    vertices=attr.get("points" if dxf else "vertices")
    flags=attr.get("flags" if dxf else "flag",0)
    if not isinstance(vertices,list) or not 2<=len(vertices)<=2000 or type(flags)!=int:
        return None,0
    points=list(map(_point,vertices))
    if not all(points):
        return None,0
    result=[points[0]]
    arcs=0
    for i in range(len(points)-1+(flags&1)):
        vertex=vertices[i]
        if dxf:
            if not isinstance(vertex,list) or len(vertex)<5:
                return None,0
            bulge=vertex[4]
        else:
            if not isinstance(vertex,dict):
                return None,0
            bulge=vertex.get("bulge",0)
        if type(bulge) not in (int,float) or not isfinite(bulge):
            return None,0
        x,y=points[i]
        end=points[(i+1)%len(points)]
        if bulge:
            dx,dy=end[0]-x,end[1]-y
            if dx==dy==0:
                return None,0
            sweep=4*atan(bulge)
            # Evaluate relative to the starting vertex to avoid large coordinate cancellation.
            steps=max(2,2*ceil(abs(sweep)*36/pi))
            if len(result)+steps>120000:
                raise ValueError("Слишком много вершин дуг для интерактивного совмещения")
            k=(1/bulge-bulge)/4
            cx,cy=dx/2-dy*k,dy/2+dx*k
            for j in range(1,steps):
                t=sweep*j/steps
                m=2*sin(t/2)**2
                result.append([x+cx*m+cy*sin(t),y+cy*m-cx*sin(t)])
            arcs+=1
        result.append(end)
    return result,arcs


def primitive(item,fmt):
    kind=item["category"]
    attr=item["properties"]
    if fmt=="DXF" and (item.get("evidence") or {}).get("block","").casefold()!="*model_space":
        return
    raw=False
    normal=attr.get("extrusion" if fmt=="DXF" else "extrusionDirection")
    if normal is not None and kind in ("LWPOLYLINE","CIRCLE","TEXT"):
        if isinstance(normal,dict):
            normal=[normal.get(k) for k in ("x","y","z")]
        if fmt=="DWG" and normal==[0,0,0] and kind=="LWPOLYLINE":
            raw=True
        elif normal!=[0,0,1]:
            return
    arcs=0
    if kind=="CIRCLE":
        r=attr.get("radius")
        if type(r) not in (float,int) or not 0<r<1e14:
            return
        coords=[attr.get("center")]
    elif kind=="LWPOLYLINE":
        coords,arcs=polyline(attr,fmt)
    elif fmt=="DWG":
        coords=_shape(item)
    elif kind=="LINE":
        coords=[attr.get("start"),attr.get("end")]
    elif kind in ("POINT","TEXT","MTEXT"):
        coords=[attr.get("location" if kind=="POINT" else "insert")]
    else:
        return
    if not coords:
        return
    points=list(map(_point,coords))
    if all(points):
        obj=dict(id=item["identifiers"]["handle"],kind=kind,points=points,radius=r if kind=="CIRCLE" else None,raw=raw,arcs=arcs)
        if kind=="POINT":
            obj["z"]=xyz(attr["position"] if fmt=="DWG" else coords[0])[2]
        return obj


def scene(ws,project,key,version,previous,xref=None):
    data=compare(ws,project,key,version,previous,limit=0)
    if data["format"] not in ("DWG","DXF"):
        raise ValueError("Для совмещения XY нужны две редакции DWG или две DXF")
    layers=[]
    with connection(ws.db_path(project),readonly=True) as db:
        from .cde_coordinates import records
        from .cde_publish import role
        saved=[r for r in records(db,{key},detail=True) if r["version"]==version and r["previous"]==previous]
        from .cde_coordinates import _history
        from . import cde_xref
        choices=cde_xref.options(_history(db,{key}),{previous,version})
        stored=saved[0].get("xref",{}) if saved else {}
        if xref is None:
            xref={k:pin for k,pin in stored.items() if any(
                pin["version"]==x["version"] and pin["dataset"]==x["dataset"] for x in choices)}
            for k in sorted(list(xref),key=len):
                if "/" in k and k.rsplit("@",1)[0] not in xref:
                    del xref[k]
        if not isinstance(xref,dict) or len(xref)>32:
            raise ValueError("Проверьте выбор Xref")
        refs=[]
        cache={}
        for i,side in enumerate(("before","after")):
            blocks,items,total=cde_xref.read(db,data[side])
            linked,links=cde_xref.bind(db,blocks,i,xref,choices,cache,unit=data["units"][i])
            refs.extend(linked)
            direct,entities,stats=expand(blocks,items,data["format"],links)
            cde_xref.contribution(linked,entities)
            vertices=len(entities)
            for item in direct:
                entity=primitive(item,data["format"])
                if entity:
                    entities.append(entity)
                    vertices+=len(entity["points"])
                if total>30000 or vertices>120000:
                    raise ValueError("Слишком большой чертёж для интерактивного совмещения")
            entities.sort(key=lambda e:bool(e.get("blocks")))
            if not entities and not linked:
                raise ValueError("Нет поддерживаемых объектов XY в одной из редакций")
            # Do not let tessellation density of one arc skew the main viewport.
            inside=_bounds([e["points"][0] for e in entities]) if entities else None
            for e in entities:
                e["focus"]=all(inside(*p) for p in e["points"])
            layers.append(dict(source=data["sources"][i],unit=data["units"][i],dataset=data[side],
                               total=total,entities=entities,blocks=stats))
        if set(xref)-{ref["key"] for ref in refs}:
            raise ValueError("Внешняя ссылка отсутствует в чертеже")
        preview=stored!=xref
        from .cde_survey import listing
        surveys=listing(db,saved,detail=True)
        from .cde_benchmarks import listing as benchmarks
        marks=benchmarks(db,{key})
        level=role(db,key)
    return dict(format=data["format"],layers=layers,counts=data["counts"],registrations=saved,benchmarks=marks,
                xref=xref,refs=refs,preview=preview,options=choices if refs else [],
                editor=level in ("owner","publisher","editor"),publisher=level in ("owner","publisher"),surveys=surveys)


def render(ws,project,key,version,previous,*,offline=False,xref=None):
    data=scene(ws,project,key,version,previous,xref)
    ui=Path(__file__).parent/"ui"
    template=(ui/"alignment.html").read_text(encoding="utf-8")
    script='<script src="/alignment.js"></script>'
    if offline:
        data["options"]=[]
        for survey in data["surveys"]:
            for event in survey.get("recheck",{}).get("history",[]):
                event.pop("actor",None)
        data["editor"]=False
        data["publisher"]=False
        data["benchmarks"]=[]
        for s in data["surveys"]:
            s.pop("actor",None)
            s.pop("source_id",None)
            for row in s["rows"]:
                row.get("decision",{}).pop("actor",None)
                row.get("vertical",{}).get("decision",{}).pop("actor",None)
        for r in data["registrations"]:
            r.pop("actor",None)
            r.pop("source_id",None)
        script='<script>'+(ui/"alignment.js").read_text(encoding="utf-8")+'</script>'
    payload=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":")).replace("<","\\u003c")
    return template.replace("<!--script-->",script).replace("<!--payload-->",payload)
