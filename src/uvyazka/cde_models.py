"""Compare decoded element metadata only within a documented CDE revision chain."""
from .core import connection, encode
from .model_data import decode_object, fingerprint
from .cde import inventory
from .units import convert_value, number_text

KEYS={"IFC":"global_id","RVT":"unique_id","DWG":"handle","DXF":"handle",
      "NWC":"native_guid","NWD":"native_guid"}


def _ifc_values(props):
    # STEP record numbers are local to one export. Do not flag renumbering.
    def clean(value):
        if isinstance(value,list):
            return [clean(x) for x in value]
        if isinstance(value,dict):
            return {k:clean(v) for k,v in value.items() if k!="step_id"}
        return value
    attrs={k:v for k,v in props.get("attributes",{}).items() if k not in ("id","OwnerHistory")}
    psets={k:{field:v for field,v in values.items() if field!="id"} if isinstance(values,dict) else values
           for k,values in props.get("property_sets",{}).items()}
    measures=props.get("measures",{})
    for group,fields in measures.items():
        for field in fields:
            psets.get(group,{}).pop(field,None)
    return clean({"attributes":attrs,"property_sets":psets,"measures":measures})


def _values(item,fmt):
    props=item["properties"]
    return {"category":item.get("category"),"name":item.get("name"),"layer":item.get("layer"),
            "properties":_ifc_values(props) if fmt=="IFC" else props}


def _dimension(path):
    return (len(path) in (2,3) and path[0]=="properties" and
            path[1] in ("start","end","startPoint","endPoint","position","insert","center","radius","diameter") and
            (len(path)==2 or path[2] in ("x","y","z")))


def _delta(old,new,units):
    if not all(units):
        return None
    a,b=[x if isinstance(x,list) else [x] for x in (old,new)]
    if len(a)!=len(b) or not 1<=len(a)<=3 or not all(type(v) in (int,float) for v in a+b):
        return None
    return [number_text(convert_value(str(y),units[1],"mm")-convert_value(str(x),units[0],"mm"))
            for x,y in zip(a,b)]


def _fields(old,new,units,path=()):
    if len(path)==4 and path[:2]==("properties","measures"):
        from .ifc_measures import difference
        if old!=new:
            yield dict(path=list(path),before=encode(old["raw"]),after=encode(new["raw"]),
                       measurement=difference(old,new))
        return
    if isinstance(old,dict) and isinstance(new,dict):
        for key in sorted(old.keys()|new.keys()):
            if key in old and key in new:
                yield from _fields(old[key],new[key],units,(*path,key))
            else:
                yield dict(path=[*path,key],before=encode(old[key])[:180] if key in old else None,
                           after=encode(new[key])[:180] if key in new else None)
    elif encode(old)!=encode(new) or (_dimension(path) and units[0]!=units[1]):
        yield dict(path=list(path),before=encode(old)[:180],after=encode(new)[:180],
                   delta_mm=_delta(old,new,units) if _dimension(path) else None)


def _elements(db,snapshot,fmt,identifier,unit):
    seen={}
    duplicate=set()
    missing=0
    for row in db.execute("select payload from model_objects where dataset_id=? and section='elements'",
                          (snapshot["dataset_id"],)):
        item=decode_object(row[0])
        key=(item.get("identifiers") or {}).get(identifier)
        if not isinstance(key,str) or not key.strip() or key in ("0","00000000-0000-0000-0000-000000000000"):
            missing+=1
            continue
        if key in seen:
            if key not in duplicate:
                missing+=1
            duplicate.add(key)
            missing+=1
            continue
        label=item.get("name") or item.get("category") or key
        values=_values(item,fmt)
        if unit and any(_dimension(("properties",k)) for k in values["properties"]):
            values["coordinate_unit"]=unit
        seen[key]=(fingerprint(values),label[:150],item["native_id"],item["object_id"])
    return seen,duplicate,missing


def compare(ws,project,source_id,version,previous=None,match="native",offset=0,*,limit=30):
    if type(offset)!=int or offset<0:
        raise ValueError("Проверьте смещение списка различий")
    data=inventory(ws,project,source_id)
    current=next((v for v in data["versions"] if v["version"]==version),None)
    if not current or not current.get("snapshot"):
        raise ValueError("Для этой редакции нужен снимок")
    if previous is None:
        previous=current.get("previous")
    before=next((v for v in data["versions"] if v["version"]==previous and previous!=version),None)
    if not before or not before.get("snapshot") or before["format"]!=current["format"]:
        raise ValueError("Нет снимка предыдущей редакции того же формата")
    fmt=current["format"]
    if match!="native" and not (match=="tag" and fmt=="IFC"):
        raise ValueError("Недоступный способ сопоставления")
    identifier=KEYS[fmt] if match=="native" else "tag"
    a,b=before["snapshot"],current["snapshot"]
    units=[{4:"mm",5:"cm",6:"m",7:"km"}.get(s.get("insunits")) if fmt in ("DXF","DWG") else None for s in (a,b)]
    if not a["counts"].get("elements") or not b["counts"].get("elements"):
        raise ValueError("В одном из снимков нет прочитанных элементов")
    if a.get("reader_revision")!=b.get("reader_revision"):
        raise ValueError("Версии читателя различаются. Сравнение недоступно")
    with connection(ws.db_path(project),readonly=True) as db:
        left,ld,lm=_elements(db,a,fmt,identifier,units[0])
        right,rd,rm=_elements(db,b,fmt,identifier,units[1])
    ambiguous=ld|rd
    totals=dict(added=0,removed=0,changed=0,same=0)
    samples=[]
    keys=(left.keys()|right.keys())-ambiguous
    for k in sorted(keys,key=lambda k:(k not in left or k not in right,k)):
        old,new=left.get(k),right.get(k)
        state="added" if not old else "removed" if not new else "changed" if old[0]!=new[0] else "same"
        totals[state]+=1
        if state!="same" and offset<totals["changed"]+totals["added"]+totals["removed"] and len(samples)<limit:
            samples.append(dict(identity=k,label=(new or old)[1],state=state,
                                before_object=old[3] if old else None,after_object=new[3] if new else None,
                                before=old[2] if old else None,after=new[2] if new else None))
    from itertools import islice
    with connection(ws.db_path(project),readonly=True) as db:
        def values(dataset,oid):
            payload=db.execute("select payload from model_objects where dataset_id=? and object_id=?",
                               (dataset,oid)).fetchone()[0]
            return _values(decode_object(payload),fmt)
        for sample in samples:
            if sample["state"]!="changed":
                continue
            k=sample["identity"]
            pairs=_fields(values(a["dataset_id"],left[k][3]),values(b["dataset_id"],right[k][3]),units)
            sample["fields"]=list(islice(pairs,5))
            sample["more"]=next(pairs,None) is not None
    n=totals["added"]+totals["removed"]+totals["changed"]
    return dict(format=fmt,identifier=identifier,previous=before["version"],version=version,
                sources=[{k:x[k] for k in ("path","version","sha256")} for x in (before,current)],
                units=units,offset=offset,next_offset=offset+limit if offset+limit<n else None,
                before=a["dataset_id"],after=b["dataset_id"],counts=totals,examples=samples,
                unmatched_before=lm+len(rd&left.keys()-ld),unmatched_after=rm+len(ld&right.keys()-rd),
                coverage="decoded_element_metadata_only")
