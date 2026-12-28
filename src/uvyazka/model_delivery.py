"""Persist the scope and outcome of a field-level check against one frozen model dataset."""
from collections import Counter
from contextlib import nullcontext
import json

from . import cde_publish as pub
from .core import connection,encode,now
from .lifecycle import _table
from .model_data import at,decode_object,validate_path
from .model_readers import SECTIONS
from .review_work import text


def snapshot(db, dataset, level):
    text(dataset, "снимок", 200)
    row = _table(db,"model_datasets") and db.execute(
        "select payload from model_datasets where dataset_id=?", (dataset,)).fetchone()
    if not row:
        raise ValueError("Снимок недоступен")
    m = json.loads(row[0])
    if _table(db,"cde_versions"):
        for r in db.execute("select distinct source_id from cde_versions where doc_id=?", (m["source"].get("doc_id"),)):
            pub.require(db,r[0],level)
    return m


def saved_rule(db, uid):
    row = type(uid) is int and _table(db,"im_model_checks") and db.execute(
        "select dataset,payload from im_model_checks where id=?", (uid,)).fetchone()
    if not row:
        raise ValueError("Правило не найдено")
    snapshot(db,row["dataset"],"reader")
    return row["dataset"],json.loads(row["payload"])


def repeat(ws, project, *, uid, dataset=None, expected=0):
    with connection(ws.db_path(project),readonly=True) as db:
        source, old = saved_rule(db,uid)
    same = dataset is None or dataset == source
    result = _evaluate(ws,project,dataset=source if same else dataset,
        section=old["section"],minimum=old["minimum"],fields=old["fields"],
        basis=old["basis"],constraints=old.get("constraints",{}),expected=expected,
        inherited=uid, replay=same)
    if same:
        result["matches"] = all(result[k]==old[k] for k in
            ("sha256","total","invalid","missing","examples","passed")) and result["mismatch"]==old.get("mismatch",{})
    return result


def check(ws,project,*,dataset,section,minimum,fields,basis,expected=0,constraints=None):
    return _evaluate(ws,project,dataset=dataset,section=section,minimum=minimum,fields=fields,
                     basis=basis,expected=expected,constraints={} if constraints is None else constraints)


def _evaluate(ws,project,*,dataset,section,minimum,fields,basis,expected,constraints,
              inherited=None,replay=False,transaction=None):
    text(dataset,"снимок",200)
    if section not in SECTIONS or type(minimum)!=int or not 1<=minimum<=500000 or type(expected)!=int:
        raise ValueError("Проверьте раздел и минимальное количество записей")
    if not isinstance(fields,list) or not 1<=len(fields)<=32:
        raise ValueError("Выберите от одного до 32 обязательных полей")
    basis=text(basis,"основание",500)
    paths={}
    for name in fields:
        name=text(name,"поле",200).strip()
        path=name.split(".")
        validate_path(path)
        if name in paths or not all(path):
            raise ValueError("Повтор или пустой путь поля")
        paths[name]=path
    if not isinstance(constraints,dict) or not set(constraints)<= {"unit","classifier"}:
        raise ValueError("Проверьте единицы и классификатор")
    limits={}
    for rule in constraints.values():
        if not isinstance(rule,dict) or set(rule)!={"path","values"}:
            raise ValueError("Укажите поле и разрешённые значения")
        name=text(rule["path"],"путь",200).strip()
        values=rule["values"]
        if (not isinstance(values,list) or not 1<=len(values)<=200 or name in limits or
                not all(name.split(".")) or name!=rule["path"]):
            raise ValueError("Проверьте поля и списки значений")
        validate_path(name.split("."))
        limits[name]={text(v,"значение",120).strip() for v in values}
    required=list(paths)
    paths.update({k:k.split(".") for k in limits})
    with (nullcontext(transaction) if transaction is not None else connection(ws.db_path(project),readonly=replay)) as db:
        if transaction is None:
            db.execute("begin" if replay else "begin immediate")
        m=snapshot(db,dataset,"reader" if replay else "editor")
        if inherited is not None:
            saved_rule(db,inherited)
        if not replay:
            db.execute("""create table if not exists im_model_checks(id integer primary key,dataset text,at text,payload text)""")
        if not replay and db.execute("select coalesce(max(id),0) from im_model_checks where dataset=?",(dataset,)).fetchone()[0]!=expected:
            raise ValueError("Проверка уже обновлена. Откройте свежий срез")
        wrong=Counter()
        count=invalid=0
        gaps=Counter()
        examples=[]
        for r in db.execute("select payload from model_objects where dataset_id=? and section=? order by ordinal",(dataset,section)):
            obj=decode_object(r[0])
            count+=1
            absent=[]
            mismatched={}
            for key,path in paths.items():
                try:
                    v=at(obj,path)
                except KeyError:
                    v=None
                if v is None or v==[] or v=={} or (isinstance(v,str) and not v.strip()):
                    absent.append(key)
                elif key in limits and str(v).strip() not in limits[key]:
                    mismatched[key]=str(v)[:120]
                    wrong[key]+=1
            if absent or mismatched:
                invalid+=1
                gaps.update(absent)
                if len(examples)<100:
                    example=dict(native_id=obj["native_id"],missing=absent)
                    if mismatched:
                        example["mismatched"]=mismatched
                    examples.append(example)
        if count!=m["counts"].get(section,0):
            raise ValueError("Состав снимка расходится с описью")
        entry=dict(section=section,minimum=minimum,fields=required,basis=basis,actor=pub.principal(),
                   constraints=constraints,mismatch=dict(wrong),previous=expected,inherited=inherited,
                   total=count,invalid=invalid,missing=dict(gaps),examples=examples,passed=count>=minimum and not invalid,
                   sha256=m["source"]["sha256"])
        if replay:
            return entry
        stamp=now()
        uid=db.execute("insert into im_model_checks(dataset,at,payload) values(?,?,?)",
                       (dataset,stamp,encode(entry))).lastrowid
    return dict(id=uid,at=stamp,**entry)
