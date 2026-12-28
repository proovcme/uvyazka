"""Read-only, offline map of one CAD snapshot. Never infer a height datum."""
import json
from pathlib import Path

from . import cde_publish as pub
from .cde_alignment import primitive
from .cde_coordinates import _history
from .cde_points import expand
from .cde_xref import read
from .core import connection


def snapshot(db,row):
    if not row or not row.get("snapshot") or row["format"] not in ("DWG","DXF"):
        raise ValueError("Сначала прочитайте снимок DWG или DXF")
    snap=row["snapshot"]
    blocks,items,total=read(db,snap["dataset_id"])
    direct,points,stats=expand(blocks,items,row["format"])
    skipped=stats.get("skipped",0)+total-len(items)
    for item in direct:
        if item["category"]=="POINT":
            point=primitive(item,row["format"])
            if point:
                points.append(point)
            else:
                skipped+=1
    if not points:
        raise ValueError("В снимке нет доступных точек POINT. Проверьте блоки и ссылки")
    entries=[dict(id=p["id"],xy=p["points"][0],z=p["z"],path=p.get("blocks",[]),
                  tilted=p.get("tilted",False)) for p in points]
    return dict(points=entries,version=row["version"],path=row["path"],sha=row["sha256"],skipped=skipped,
              unit={4:"мм",5:"см",6:"м",7:"км"}.get(snap["insunits"],"не подтверждены"))


def render(ws,project,key,version,*,offline=True,previous=None):
    with connection(ws.db_path(project),readonly=True) as db:
        pub.require(db,key,"reader")
        history=_history(db,{key})
        data=snapshot(db,history.get(version))
        if previous is not None:
            earlier=history.get(previous)
            if not earlier or previous==version or earlier.get("format")!=history[version]["format"]:
                raise ValueError("Нужны два снимка одного формата")
            old=snapshot(db,earlier)
            paths={p["id"] for p in old.pop("points")}
            new={p["id"] for p in data["points"]}
            for point in data["points"]:
                point["added"]=point["id"] not in paths
            data.update(earlier=old,removed=len(paths-new),common=len(paths&new))
    template=(Path(__file__).parent/"ui"/"point-map.html").read_text(encoding="utf-8")
    if offline:
        script=(Path(__file__).parent/"ui"/"point-map.js").read_text(encoding="utf-8")
        template=template.replace('<script src="/point-map.js"></script>','<script>'+script+'</script>')
    return template.replace("<!--payload-->",json.dumps(data,ensure_ascii=False,allow_nan=False).replace("<","\\u003c"))
