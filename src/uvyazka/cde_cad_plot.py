"""An offline, schematic XY overlay of decoded DWG entities. No external resources."""
from collections import Counter
from html import escape
from math import isfinite

from .core import connection
from .model_data import decode_object


def _xy(p):
    if isinstance(p,dict) and all(type(p.get(k)) in (int,float) and isfinite(p[k]) for k in ("x","y")):
        return p["x"],p["y"]


def _shape(item):
    attr=item["properties"]
    kind=item["category"]
    if kind=="LINE":
        points=[attr.get("startPoint"),attr.get("endPoint")]
    elif kind=="LWPOLYLINE":
        points=attr.get("vertices")
        if not isinstance(points,list):
            return
        if not 2<=len(points)<=2000 or any(not isinstance(p,dict) or p.get("bulge") for p in points):
            return
        if type(attr.get("flag"))==int and attr["flag"]&1:
            points=[*points,points[0]]
    elif kind in ("POINT","TEXT","MTEXT"):
        points=[attr.get(dict(POINT="position",TEXT="startPoint",MTEXT="insertionPoint")[kind])]
    else:
        return
    xy=list(map(_xy,points))
    if all(xy):
        return xy


def _bounds(points):
    # A distant origin or stray segment must not shrink the entire main cluster.
    def fences(axis):
        a=sorted(p[axis] for p in points)
        lo,hi=a[len(a)//4],a[3*len(a)//4]
        margin=4*(hi-lo)
        return (lo-margin,hi+margin) if margin else (a[0],a[-1])
    x0,x1=fences(0)
    y0,y1=fences(1)
    return lambda x,y: x0<=x<=x1 and y0<=y<=y1


def render(ws,project,data):
    if data["format"]!="DWG" or data["next_offset"] is not None or any(data[k] for k in ("unmatched_before","unmatched_after")):
        return ""
    if sum(data["counts"].values())>6000:
        return ""
    changes={r["identity"]:r["state"] for r in data["examples"]}
    records=[]
    vertices=0
    with connection(ws.db_path(project),readonly=True) as db:
        for side in ("before","after"):
            for row in db.execute("select payload from model_objects where dataset_id=? and section='elements'",(data[side],)):
                item=decode_object(row[0])
                handle=item["identifiers"]["handle"]
                state=changes.get(handle,"same")
                if side=="before" and state in ("same","changed"):
                    continue
                points=_shape(item)
                if points:
                    vertices+=len(points)
                    if vertices>40000:
                        return ""
                    records.append((state,handle,item["category"],points))
    if not records:
        return ""
    inside=_bounds([p for *_,xy in records for p in xy])
    visible=[r for r in records if all(inside(*p) for p in r[-1])]
    if not visible or not any(r[0]!="same" for r in visible):
        return ""
    xs,ys=zip(*(p for *_,xy in visible for p in xy))
    x0,y0=min(xs),min(ys)
    dx,dy=max(xs)-x0,max(ys)-y0
    scale=max(dx/510,dy/490)
    if not isfinite(scale) or scale<1e-14:
        return ""
    layers=dict(same=[],removed=[],added=[],changed=[])
    shown=Counter()
    for state,handle,category,xy in visible:
        coords=[(280+(x-x0-dx/2)/scale,270-(y-y0-dy/2)/scale) for x,y in xy]
        x,y=coords[0]
        if len(xy)>1:
            points=" ".join(f"{u:.2f},{v:.2f}" for u,v in coords)
            element=f'<polyline points="{points}" fill="none"/>'
        elif category=="POINT":
            element=f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3"/>'
        else:
            element=f'<rect x="{x-3:.2f}" y="{y-3:.2f}" width="6" height="6" fill="none"/>'
        shown[state]+=1
        layers[state].append(f'<g><title>{escape(str(handle))} · {escape(category)}</title>{element}</g>')
    if not shown["changed"]+shown["added"]+shown["removed"]:
        return ""
    names=dict(same="Без изменений",added="Добавлены",removed="Исключены",changed="Изменены")
    colors=dict(same="#86abca",added="#4df5c5",removed="#ff807f",changed="#ffd26b")
    legend="".join(f'<label style="--c:{colors[k]}"><input type="checkbox" checked id="show-{k}">{names[k]} <b>{shown[k]} / {data["counts"][k]}</b></label>' for k in names)
    svg="".join(f'<g class="{k}" stroke="{colors[k]}" fill="{colors[k]}">{"".join(parts)}</g>' for k,parts in layers.items())
    rules="".join(f'.plan:has(#show-{k}:not(:checked)) .{k}{{display:none}}' for k in layers)
    return f"""<style>{rules}
    .plan{{display:grid;grid-template-columns:58% auto;background:radial-gradient(ellipse at 30% 50%,#173b50,#0c192c 82%);color:#eaf6ff;border-radius:16px;overflow:hidden;margin:22px 0;break-inside:avoid;print-color-adjust:exact}}
    .plan svg{{width:100%;height:auto;align-self:center;background:radial-gradient(#91c6ee30 .9px,transparent 1px) center/18px 18px;stroke-width:2}}
    .plan .same{{stroke-width:1;opacity:.65}}.plan svg g g:hover{{stroke:white;stroke-width:4}}
    .plan .changed,.plan .added{{filter:drop-shadow(0 0 3px #73ffdc66)}}
    .plan aside{{padding:30px 26px;align-self:center}}.plan h2{{font-size:26px;margin:6px 0 0;line-height:1.2}}
    .plan small{{color:#bbd1e2;font-size:13px}}.plan label{{display:flex;align-items:center;gap:10px;padding:12px 0;border-bottom:1px solid #ffffff24;cursor:pointer}}
    .plan label b{{margin-left:auto;color:var(--c);font-variant-numeric:tabular-nums}}.plan input{{accent-color:var(--c);width:16px;height:16px}}
    @media(max-width:740px){{.plan{{display:block}}.plan aside{{padding:16px 20px}}}}</style>
    <div class="plan"><svg viewBox="0 0 560 540" role="img" aria-label="Схема изменений в плоскости XY">{svg}</svg>
    <aside><small>DWG　 /　 XY</small><h2>Где изменился чертёж</h2>
    <p>Оставьте нужные слои. Наведите курсор на знак для просмотра Handle.</p>
    <small>На схеме / всего</small>{legend}
    <p>● Точка　 □ Вставка текста</p><small>Показаны прямые отрезки, ломаные и точки основного скопления. Изменённые объекты показаны в новой позиции. Координаты исходные, без совмещения систем отсчёта.</small></aside></div>"""
