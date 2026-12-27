"""Expand only POINT instances reachable from model space through 3D INSERTs."""
from collections import Counter, defaultdict
from math import cos, sin, radians, isfinite


def xyz(value):
    if isinstance(value,dict):
        value=[value.get(k) for k in "xyz"]
    if not isinstance(value,(list,tuple)) or len(value)<2:
        return
    def valid(n):
        return type(n) in (float,int) and isfinite(n) and abs(n)<1e15
    if all(valid(n) for n in value[:2]):
        return (*value[:2],value[2] if len(value)>2 and valid(value[2]) else None)


def grid(insert,dxf):
    sizes=[]
    steps=[]
    for axis in ("row","column"):
        size=insert.get(axis+("_count" if dxf else "Count"),1)
        if type(size)!=int or size<0 or (dxf and not size):
            return
        step=insert.get(axis+("_spacing" if dxf else "Spacing"),0)
        if size>1 and (type(step) not in (int,float) or not isfinite(step) or step==0):
            return
        sizes.append(size or 1)
        steps.append(step if size>1 else 0)
    if sizes[0]*sizes[1]>30000:
        raise ValueError("В массиве больше 30 000 вставок")
    return (*sizes,*steps)


def axes(normal):
    """AutoCAD arbitrary axis algorithm. All coordinates here are in the parent frame."""
    from math import hypot
    if not normal or normal[2] is None or not hypot(*normal):
        return
    x,y,z=n=tuple(a/hypot(*normal) for a in normal)
    v=(z,0,-x) if abs(x)<1/64 and abs(y)<1/64 else (-y,x,0)
    a,b,c=u=tuple(t/hypot(*v) for t in v)
    return u,(y*c-z*b,z*a-x*c,x*b-y*a),n


def placement(block,insert,dxf,offset=(0,0)):
    if external(block):
        return
    frame=axes(xyz(insert.get("extrusion" if dxf else "extrusionDirection",[0,0,1])))
    base=xyz(block.get("basePoint"))
    at=xyz(insert.get("insert" if dxf else "insertionPoint"))
    scales=[insert.get(i+("scale" if dxf else "Scale"),1) for i in "xyz"]
    angle=insert.get("rotation",0)
    if not frame or not base or not at or not all(type(v) in (int,float) and isfinite(v) for v in [angle,*scales]) or not all(scales):
        return
    angle=radians(angle) if dxf else angle
    c,s=cos(angle),sin(angle)
    u,v,n=frame
    def world(x,y,z):
        if z is None and (n[0] or n[1]):
            return
        return xyz(tuple(x*u[i]+y*v[i]+(z or 0)*n[i] if z is not None or i!=2 else None for i in range(3)))
    def apply(point):
        x,y=[(point[i]-base[i])*scales[i]+offset[i] for i in (0,1)]
        z=None if None in (point[2],base[2],at[2]) else at[2]+(point[2]-base[2])*scales[2]
        return world(at[0]+c*x-s*y,at[1]+s*x+c*y,z)
    def vector(pair):
        x,y,z=[pair[i]*scales[i] for i in range(3)]
        return world(c*x-s*y,s*x+c*y,z)
    apply.origin=world(*at)
    apply.u,apply.v=world(c,s,0),world(-s,c,0)
    apply.tilt=n!=(0,0,1)
    apply.vector=vector
    return apply


def external(block):
    return bool(block.get("flags",0)&(4|8|16) or block.get("xrefPath"))


def expand(blocks,items,fmt,links=None):
    dxf=fmt=="DXF"
    definitions=defaultdict(list)
    by_id={}
    for block in blocks:
        name=str(block["properties"].get("name") or "").casefold()
        definitions[name].append(block["properties"])
        by_id[block["identifiers"]["handle"]]=name
    groups=defaultdict(list)
    counts=Counter()
    def owner(row):
        if dxf:
            return (row.get("evidence") or {}).get("block","").casefold()
        return by_id.get(str(row["properties"].get("ownerBlockRecordSoftId")),"")
    root="*model_space"
    direct=[]
    for item in items:
        name=owner(item)
        if name==root:
            direct.append(item)
        elif item["category"]=="POINT":
            counts["definitions"]+=1
        if item["category"] in ("INSERT","MINSERT","POINT"):
            groups[name].append(item)
    for target,link in (links or {}).items():
        if len(definitions[target])!=1 or not external(definitions[target][0]):
            raise ValueError("Неоднозначная внешняя ссылка")
        block=definitions[target][0]
        definitions[target]=[dict(basePoint=link["base"] or block.get("basePoint"))]
        groups[target]=[dict(category="POINT",xref=target,
            dependencies=[link["key"],*e.get("dependencies",[])],children=e.get("blocks",[]),tilted=e.get("tilted",False),identifiers={"handle":e["id"]},
            properties={"location" if dxf else "position":[*e["points"][0],e["z"]]}) for e in link["points"]]
    nested=[]
    visits=0
    cells=0
    def visit(name,path,chain,transforms,arrays):
        nonlocal visits,cells
        for item in groups[name]:
            visits+=1
            if visits>100000 or len(nested)>30000:
                raise ValueError("Слишком много вложенных вставок для просмотра")
            a=item["properties"]
            handle=item["identifiers"]["handle"]
            key=path+[handle]
            if item["category"] in ("INSERT","MINSERT"):
                target=str(a.get("name") or "").casefold()
                counts["inserts"]+=1
                if target in chain or len(chain)>16 or not target or len(definitions[target])!=1:
                    counts["skipped"]+=1
                    continue
                layout=grid(a,dxf)
                block=definitions[target][0]
                move0=placement(block,a,dxf)
                if not layout or move0 is None:
                    counts["skipped"]+=1
                    continue
                if move0.tilt:
                    counts["tilted"]+=1
                rows,cols,dy,dx=layout
                cells+=rows*cols
                if cells>100000:
                    raise ValueError("Слишком много экземпляров вставок")
                if rows*cols>1:
                    counts["arrays"]+=1
                    origin,u,v=move0.origin,move0.u,move0.v
                    for transform in transforms:
                        if origin:
                            origin=transform(origin)
                        if u and v:
                            u,v=transform.vector(u),transform.vector(v)
                    if not origin or not u or not v or not all(isfinite(n) for n in (*u,*v)):
                        counts["skipped"]+=1
                        continue
                    frame=[origin[:2],u[:2],v[:2]]
                for r in range(rows):
                    for c in range(cols):
                        move=move0 if not (c or r) else placement(block,a,dxf,(c*dx,r*dy))
                        suffix=f"[{r+1}:{c+1}]" if rows*cols>1 else ""
                        meta=arrays
                        if suffix:
                            meta=[*arrays,dict(handle=handle,row=r+1,column=c+1,rows=rows,columns=cols,
                                               row_spacing=dy,column_spacing=dx,frame=frame)]
                        visit(target,path+[handle+suffix],chain+[target],[move,*transforms],meta)
            elif path:
                p=xyz(a.get("location" if dxf else "position"))
                for move in transforms:
                    if p:
                        p=move(p)
                if p:
                    nested.append(dict(id="/".join(key),kind="POINT",points=[p[:2]],z=p[2],
                                  blocks=chain[1:]+item.get("children",[]),dependencies=item.get("dependencies",[]),
                                  xref=item.get("xref"),tilted=item.get("tilted",False) or any(t.tilt for t in transforms),arrays=arrays,radius=None,arcs=0,raw=False))
                else:
                    counts["skipped"]+=1
    visit(root,[],[root],[],[])
    counts["nested"]=len(nested)
    return direct,nested,dict(counts)
