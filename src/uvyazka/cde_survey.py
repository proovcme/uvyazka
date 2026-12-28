"""Survey controls in the frame of the earlier drawing. All distances in mm."""
import base64
from collections import Counter
import csv
from datetime import date
import hashlib
from io import StringIO
import json
from math import cos, sin, hypot, isfinite
import re

from . import cde_publish as pub
from . import cde_benchmarks as benchmarks
from .cde_coordinates import MM, records
from .cde_review import _date
from .core import connection, encode, now
from .lifecycle import _table
from .review_work import text


def number(raw, *,optional=False,limit=False):
    if optional and raw in (None,""):
        return None
    s=str(raw).strip().replace(",",".")
    if len(s)>32 or not re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)",s):
        raise ValueError("Нужно десятичное число")
    n=float(s)
    if not isfinite(n) or abs(n)>1e12 or (limit and n<0):
        raise ValueError("Значение вне диапазона")
    return n


def parse(blob):
    try:
        source=blob.decode("utf-8-sig")
    except UnicodeDecodeError:
        source=blob.decode("cp1251")
    if not source.strip() or "\0" in source:
        raise ValueError("Нужна текстовая таблица CSV")
    sep=max((";","\t",","),key=source.splitlines()[0].count)
    reader=csv.reader(StringIO(source),delimiter=sep,strict=True)
    names={"точка":"id","номер":"id","х":"x","у":"y","отметка":"z","h":"z","было":"before",
           "стало":"after","допуск_мм":"tolerance_mm","handle":"after"}
    try:
        header=[names.get(v.strip().casefold(),v.strip().casefold()) for v in next(reader)]
        if len(set(header))!=len(header) or not {"id","x","y"}<=set(header):
            raise ValueError("Нужны уникальные столбцы id, x, y")
        rows=[]
        for values in reader:
            if not values:
                continue
            if len(rows)>=2000:
                raise ValueError("В одной проверке допускается до 2000 строк")
            row=dict(zip(header,[v.strip() for v in values]))
            name=row.get("id","")
            rows.append(dict(line=reader.line_num,id=name,values=row,height_limit=row.get("tolerance_h_mm"),
                handles=[row.get(k,name) for k in ("before","after")],malformed=len(values)!=len(header)))
    except csv.Error as exc:
        raise ValueError("Ошибка CSV в строке "+str(reader.line_num)) from exc
    if not rows:
        raise ValueError("Каталог пуст")
    return rows


def evaluate(rows,reg,layers,unit,axes,default):
    ids=Counter(r["id"].casefold() for r in rows)
    mappings=[Counter(r["handles"][i].casefold() for r in rows) for i in (0,1)]
    points=[{e["id"]:e["points"][0] for e in l["entities"] if e["kind"]=="POINT"} for l in layers]
    grids=[{e["id"]:[{k:v for k,v in a.items() if k!="frame"} for a in e["arrays"]]
            for e in l["entities"] if e.get("arrays")} for l in layers]
    theta=reg["result"]["angle"]
    a,d=[tuple(n*MM[s["unit"]] for n in s["points"][0]) for s in reg["sources"]]
    for r in rows:
        v=r.pop("values")
        invalid=r.pop("malformed")
        r["status"]="invalid"
        if invalid or not r["id"]:
            r["reason"]="Проверьте номер и количество полей"
            continue
        if ids[r["id"].casefold()]>1 or any(h and mappings[i][h.casefold()]>1 for i,h in enumerate(r["handles"])):
            r["reason"]="Повтор номера или Handle"
            continue
        try:
            xy=[number(v.get(k))*MM[unit] for k in axes]
            height=number(v.get("z"),optional=True)
            threshold=number(v.get("tolerance_mm"),optional=True,limit=True)
        except ValueError as exc:
            r["reason"]=str(exc)
            continue
        r.update(target=xy,height=height,limit=threshold if threshold is not None else default)
        readings=[]
        for i,h in enumerate(r["handles"]):
            if h not in points[i]:
                readings.append(None)
                continue
            x,y=[n*MM[reg["sources"][i]["unit"]] for n in points[i][h]]
            if i:
                u,w=x-d[0],y-d[1]
                x,y=a[0]+u*cos(theta)-w*sin(theta),a[1]+u*sin(theta)+w*cos(theta)
            dx,dy=x-xy[0],y-xy[1]
            readings.append(dict(x=x,y=y,dx=dx,dy=dy,distance=hypot(dx,dy)))
        r["readings"]=readings
        r["arrays"]=[grids[i].get(h,[]) for i,h in enumerate(r["handles"])]
        r["anchor"]=any(h in s["handles"][:2] for h,s in zip(r["handles"],reg["sources"]))
        if not all(readings):
            r.update(status="missing",reason="Нет однозначной точки POINT в обеих редакциях")
        elif r["limit"] is None:
            r.update(status="unknown",reason="Допуск не задан")
        else:
            r["status"]="exceeded" if readings[1]["distance"]>r["limit"] else "within"
    return rows


def _current(db,key,registration):
    entries=records(db,{key})
    reg=next((x for x in entries if x["id"]==registration),None)
    if not reg or reg["outdated"] or any(x["id"]>registration and x["version"]==reg["version"]
            and x["previous"]==reg["previous"] for x in entries):
        raise ValueError("Нужна актуальная сохранённая привязка. Обновите сравнение")
    return reg


def ingest(ws,project,key,*,registration,filename,content,unit,axes,basis,default=None,confirmed=False,
           heights=None,choices=None):
    from .cde_heights import control,resolve
    from .cde_alignment import scene
    if type(registration)!=int or unit not in ("m","mm","cm") or axes not in ("xy","yx") or confirmed is not True:
        raise ValueError("Подтвердите систему координат, единицы и порядок осей")
    with connection(ws.db_path(project),readonly=True) as db:
        pub.require(db,key,"editor")
        reg=_current(db,key,registration)
    if not isinstance(content,str) or len(content)>131072:
        raise ValueError("Размер CSV ограничен 96 КиБ")
    try:
        blob=base64.b64decode(content,validate=True)
    except ValueError as exc:
        raise ValueError("Не удалось прочитать файл CSV") from exc
    rows=parse(blob)
    default=number(default,optional=True,limit=True)
    view=scene(ws,project,key,reg["version"],reg["previous"],reg.get("xref",{}))
    requests=resolve(rows,view["layers"],{} if choices is None else choices)
    if requests:
        return dict(candidates=requests)
    evaluate(rows,reg,view["layers"],unit,axes,default)
    vertical=control(rows,reg,view["layers"],unit,heights) if heights is not None else None
    from collections import defaultdict
    impacts=defaultdict(list)
    for side,layer in enumerate(view["layers"]):
        paths={e["id"]:e["dependencies"] for e in layer["entities"] if e.get("dependencies")}
        for row in rows:
            for ref in paths.get(row["handles"][side],[]):
                impacts[ref].append(row["line"])
    payload=dict(xref_lines=dict(impacts),filename=text(filename,"имя файла",240),sha256=hashlib.sha256(blob).hexdigest(),
                 unit=unit,axes=axes,basis=text(basis,"основание",500),default=default,rows=rows,
                 actor=pub.principal(),recorded_at=now(),counts=dict(Counter(r["status"] for r in rows)),
                 vertical=vertical,array_points=sum(any(r.get("arrays",[])) for r in rows),
                 nested=sum(any("/" in h for h in r["handles"]) and r["status"] not in
                                              ("missing","invalid") for r in rows))
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"editor")
        _current(db,key,registration)
        benchmarks.bind(db,key,vertical,heights)
        from .cde_recheck import compare as recheck
        recheck(db,key,reg,heights,payload)
        if "recheck" in payload:
            from .cde_recheck import apply_events
            initial=dict(payload["recheck"])
            apply_events(initial,[])
        db.execute("""create table if not exists cde_surveys(id integer primary key,
                   source_id text,registration integer,payload text,original blob)""")
        sid=db.execute("insert into cde_surveys(source_id,registration,payload,original) values(?,?,?,?)",
                       (key,registration,encode(payload),blob)).lastrowid
    if "recheck" in payload:
        payload["recheck"]=initial
    return dict(id=sid,registration=registration,previous=reg["previous"],version=reg["version"],
                pending=payload["counts"].get("exceeded",0)+(vertical or {}).get("counts",{}).get("exceeded",0),**payload)


def listing(db,registrations,*,detail=False):
    if not registrations or not _table(db,"cde_surveys"):
        return []
    by_id={r["id"]:r for r in registrations}
    marks=benchmarks.listing(db,{r["source_id"] for r in registrations})
    latest={}
    for reg in registrations:
        latest.setdefault((reg["previous"],reg["version"]),reg["id"])
    decisions={}
    for axis,table in (("xy","cde_deviation_decisions"),("h","cde_height_decisions")):
        if _table(db,table):
            for r in db.execute("select * from "+table):
                decisions[r["survey"],r["line"],axis]=json.loads(r["payload"])
    from .cde_recheck import apply_events,events
    history=events(db)
    result=[]
    for r in db.execute("select id,registration,payload from cde_surveys order by id desc"):
        reg=by_id.get(r["registration"])
        if not reg:
            continue
        data=json.loads(r["payload"])
        if "recheck" in data:
            apply_events(data["recheck"],history.get(r["id"],[]),detail)
        if data.get("vertical"):
            data["vertical"]["outdated"]=benchmarks.problem(
                [p for p in marks if p["source_id"]==reg["source_id"]],data["vertical"])
        pending=0
        for line in data["rows"]:
            for axis,reading in (("xy",line),("h",line.get("vertical"))):
                if reading:
                    decision=decisions.get((r["id"],line["line"],axis))
                    if decision:
                        reading["decision"]=decision
                    elif reading["status"]=="exceeded" and (axis=="xy" or not data["vertical"]["outdated"]):
                        pending+=1
        if not detail:
            data.pop("rows")
            if "recheck" in data:
                data["recheck"].pop("rows")
        stale=reg["outdated"] or ("Привязка изменена" if latest[reg["previous"],reg["version"]]!=reg["id"] else None)
        result.append(dict(id=r["id"],registration=reg["id"],source_id=reg["source_id"],previous=reg["previous"],
                           version=reg["version"],outdated=stale,pending=pending,**data))
    return result


def report(ws,project,key,survey,offset=0,limit=50):
    if type(survey)!=int or type(offset)!=int or type(limit)!=int or offset<0 or not 1<=limit<=100:
        raise ValueError("Укажите номер каталога, смещение и от 1 до 100 строк")
    with connection(ws.db_path(project),readonly=True) as db:
        pub.require(db,key,"reader")
        entries=records(db,{key})
        for item in listing(db,entries,detail=True):
            if item["id"]==survey:
                reg=next(x for x in entries if x["id"]==item["registration"])
                rows=item.pop("rows")
                return dict(**item,frame=reg["sources"][0],offset=offset,total=len(rows),
                            rows=rows[offset:offset+limit])
    raise ValueError("Каталог недоступен")


def decide(ws,project,key,*,survey,line,document,number,issued_on,signer,axis="xy"):
    if axis not in ("xy","h"):
        raise ValueError("Выберите XY или высоту")
    table="cde_height_decisions" if axis=="h" else "cde_deviation_decisions"
    if type(survey)!=int or type(line)!=int:
        raise ValueError("Проверьте каталог и строку")
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"publisher")
        if not _table(db,"cde_surveys"):
            raise ValueError("Каталог недоступен")
        row=db.execute("select registration,payload from cde_surveys where source_id=? and id=?",(key,survey)).fetchone()
        if not row:
            raise ValueError("Каталог недоступен")
        _current(db,key,row["registration"])
        if axis=="h" and benchmarks.problem(benchmarks.listing(db,{key}),json.loads(row["payload"]).get("vertical")):
            raise ValueError("Перепроверьте высоты по действующему паспорту репера")
        if not any(r["line"]==line and (r.get("vertical",{}) if axis=="h" else r).get("status")=="exceeded"
                   for r in json.loads(row["payload"])["rows"]):
            raise ValueError("Выберите строку с превышением")
        if _date(issued_on)>date.today():
            raise ValueError("Проверьте дату документа")
        payload=dict(document=text(document,"документ",250),number=text(number,"номер",100),
                     issued_on=issued_on,signer=text(signer,"согласовал",200),actor=pub.principal(),recorded_at=now())
        db.execute(f"""create table if not exists {table}(
                  survey integer,line integer,payload text,primary key(survey,line))""")
        if db.execute(f"select 1 from {table} where survey=? and line=?",(survey,line)).fetchone():
            raise ValueError("Согласование уже зарегистрировано")
        db.execute(f"insert into {table} values(?,?,?)",(survey,line,encode(payload)))
    return payload
