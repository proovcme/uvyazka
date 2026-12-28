"""Bind only selected project snapshots. Do not follow any path stored in a CAD file."""
from .model_data import decode_object
from .cde_points import expand,external,xyz


def read(db,dataset):
    items={}
    duplicates=set()
    total=0
    for row in db.execute("select payload from model_objects where dataset_id=? and section='elements'",(dataset,)):
        total+=1
        if total>30000:
            raise ValueError("Слишком большой чертёж для интерактивного совмещения")
        item=decode_object(row[0])
        handle=(item.get("identifiers") or {}).get("handle")
        if not isinstance(handle,str) or not handle.strip() or handle=="0":
            continue
        if handle in items:
            duplicates.add(handle)
        items[handle]=item
    blocks=[decode_object(r[0]) for r in db.execute(
        "select payload from model_objects where dataset_id=? and section='blocks'",(dataset,))]
    return blocks,[v for k,v in items.items() if k not in duplicates],total


def options(history,host):
    return [dict(version=v,path=r["path"],dataset=r["snapshot"]["dataset_id"],format=r["format"],
                 unit={4:"mm",5:"cm",6:"m",7:"km"}.get(r["snapshot"]["insunits"]),
                 sha256=r["sha256"]) for v,r in history.items() if v not in host and r.get("snapshot")
            and r["format"] in ("DXF","DWG") and r["path"] not in {history[h]["path"] for h in host}]


def bind(db,blocks,side,selected,choices,cache,*,parent=None,ancestors=(),unit=None):
    """Expand a bounded tree of explicit pins, never infer paths from file names."""
    from .cde_alignment import primitive
    links={}
    refs=[]
    for block in blocks:
        props=block["properties"]
        flags=props.get("flags",0)
        if not external(props) or not props.get("name") or (flags&16 and not flags&12):
            continue
        name=props["name"]
        prefix=f'{parent}@{ancestors[-1]["version"]}/' if parent else f'{side}:'
        key=prefix+block["identifiers"]["handle"]
        ref=dict(key=key,name=name,parent=parent,depth=len(ancestors),parent_unit=unit,
                 excluded=[a["version"] for a in ancestors],placed=0,direct=0)
        refs.append(ref)
        if parent and flags&8:
            ref["stop"]="Вложение типа Overlay не передаётся дальше"
        if len(ancestors)>=6:
            ref["stop"]="Предел вложенности · 6 уровней"
        if key not in selected:
            continue
        if ref.get("stop"):
            raise ValueError(ref["stop"])
        pin=selected[key]
        source=next((x for x in choices if isinstance(pin,dict) and type(pin.get("version"))==int
                     and pin["version"]==x["version"] and pin.get("dataset")==x["dataset"]),None)
        if not source:
            raise ValueError("Снимок Xref недоступен. Выберите редакцию из этого хранилища")
        if any(source["dataset"]==a["dataset"] or source["path"]==a["path"] for a in ancestors):
            raise ValueError("Цикл Xref. Выберите другой файл или пропустите ссылку")
        if source["dataset"] not in cache:
            if len(cache)>=8:
                raise ValueError("Допустимо до восьми внешних снимков")
            cache[source["dataset"]]=read(db,source["dataset"])
        children,items,_=cache[source["dataset"]]
        subrefs,sublinks=bind(db,children,side,selected,choices,cache,parent=key,
                              ancestors=(*ancestors,source),unit=source["unit"])
        refs.extend(subrefs)
        direct,points,stats=expand(children,items,source["format"],sublinks)
        for item in direct:
            if item["category"]=="POINT" and (point:=primitive(item,source["format"])):
                points.append(point)
        base=next((xyz(b["properties"].get("insBase")) for b in children
                   if (b["properties"].get("name") or "").casefold()=="*model_space"),None)
        links[name.casefold()]=dict(points=points,base=base,key=key)
        ref.update(source=source,points=len(points),skipped=stats.get("skipped",0),
                   tilted=sum(bool(e.get("tilted")) for e in points),
                   unit_warning=not unit or not source["unit"] or unit!=source["unit"],
                   base="INSBASE" if base else "BLOCK")
    return refs,links


def contribution(refs,entities):
    index={r["key"]:r for r in refs}
    for e in entities:
        path=e.get("dependencies")
        if path:
            for k in path:
                index[k]["placed"]+=1
            index[path[-1]]["direct"]+=1
