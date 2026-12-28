"""Array geometry in the earlier frame, distances in mm. Never fit a second registration."""
from math import atan2, cos, sin, degrees, hypot
import re

from .cde_coordinates import MM


def sub(a,b):
    return [a[0]-b[0],a[1]-b[1]]


def mul(a,n):
    return [x*n for x in a]


def rotate(a,t):
    return [cos(t)*a[0]-sin(t)*a[1],sin(t)*a[0]+cos(t)*a[1]]


def groups(layer,reg,side):
    scale=MM[reg["sources"][side]["unit"]]
    angle=reg["result"]["angle"] if side else 0
    anchors=[mul(s["points"][0],MM[s["unit"]]) for s in reg["sources"]]
    def world(p):
        if not side:
            return mul(p,scale)
        offset=rotate(sub(mul(p,scale),anchors[1]),angle)
        return [v+d for v,d in zip(anchors[0],offset)]
    result={}
    for e in layer["entities"]:
        if not e.get("arrays"):
            continue
        a=e["arrays"][-1]
        name=re.sub(r"\[\d+:\d+\](?!.*\[)","[]",e["id"])
        if name not in result:
            origin,u,v=a["frame"]
            direction=rotate(u,angle)
            result[name]=dict(rows=a["rows"],columns=a["columns"],origin=world(origin),
                column=mul(direction,a["column_spacing"]*scale),
                row=mul(rotate(v,angle),a["row_spacing"]*scale),
                angle=atan2(direction[1],direction[0]),points={})
        result[name]["points"][a["row"],a["column"]]=world(e["points"][0])
    return result


def local(p,grid,r,c):
    return [p[i]-grid["origin"][i]-(r-1)*grid["row"][i]-(c-1)*grid["column"][i] for i in (0,1)]


def compare(layers,reg):
    old,new=[groups(layer,reg,i) for i,layer in enumerate(layers)]
    result=[]
    for name in sorted(set(old)|set(new)):
        a,b=old.get(name),new.get(name)
        left=a.pop("points") if a else {}
        right=b.pop("points") if b else {}
        angle=shift=None
        if a and b:
            t=b["angle"]-a["angle"]
            angle=degrees(atan2(sin(t),cos(t)))
            shift=sub(b["origin"],a["origin"])
        cells=[]
        for r,c in sorted(set(left)|set(right)):
            p,q=left.get((r,c)),right.get((r,c))
            delta=None
            if p and q:
                delta=sub(local(q,b,r,c),rotate(local(p,a,r,c),t))
                state="moved" if hypot(*delta)>1e-6 else "same"
            else:
                state="added" if q else "removed"
            cells.append(dict(row=r,column=c,before=p,after=q,residual=delta,state=state))
        result.append(dict(name=name,before=a,after=b,angle=angle,shift=shift,cells=cells))
    return result
