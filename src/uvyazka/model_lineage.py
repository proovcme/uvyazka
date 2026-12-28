"""Reviewed links across immutable model objects, document editions and standards."""
import json
from heapq import heappush, heapreplace
from .core import connection, encode, now
from . import cde_publish as pub
from .model_delivery import snapshot
from .model_data import decode_object
from .review_work import text
from .lifecycle import _table


def identity(obj):
    return {k:str(obj[k] if obj.get(k) is not None else "")[:300] for k in ("native_id","category","name","layer")}


def choices(ws,project,*,dataset,query="",offset=0):
    if offset<0 or len(query)>200:
        raise ValueError("Проверьте параметры поиска")
    with connection(ws.db_path(project),readonly=True) as db:
        db.execute("begin")
        snapshot(db,dataset,"reader")
        items=[]
        for r in db.execute("""select object_id,ordinal,payload from model_objects
            where dataset_id=? and section='elements' and ordinal>=? order by ordinal""",(dataset,offset)):
            item=identity(decode_object(r["payload"]))
            if query.strip().casefold() not in " ".join(item.values()).casefold():
                continue
            if len(items)==40:
                return dict(items=items,more=r["ordinal"])
            items.append(dict(item,object=r["object_id"]))
    return dict(items=items,more=None)


def endpoint(db,ref,level):
    if not isinstance(ref,dict):
        raise ValueError("Выберите элемент модели")
    dataset=text(ref.get("dataset"),"снимок",200)
    obj=text(ref.get("object"),"элемент",200)
    m=snapshot(db,dataset,level)
    row=db.execute("""select payload from model_objects where dataset_id=?
        and object_id=? and section='elements'""",(dataset,obj)).fetchone()
    if not row:
        raise ValueError("Элемент отсутствует в этом снимке")
    data=decode_object(row[0])
    src=m["source"]
    return dict(identity(data),dataset=dataset,object=obj,doc_id=src.get("doc_id"),sha256=src["sha256"],
                model=src.get("relative_path") or src.get("model_id") or "Модель"),data


def rank(source, other, same_document):
    """Weights describe matching evidence, not probability or geometric equivalence."""
    def norm(v):
        return " ".join(str(v).casefold().split()) if v is not None else ""
    first, second = source.get("identifiers") or {}, other.get("identifiers") or {}
    reasons = []
    conflicts = []
    score = 0
    for code, label in (("global_id", "IFC GlobalId"), ("unique_id", "Revit UniqueId")):
        if first.get(code) and second.get(code):
            if first[code] == second[code]:
                score += 100
                reasons.append(label)
            else:
                conflicts.append(label)
    if same_document and norm(source.get("native_id")) and source["native_id"] == other.get("native_id"):
        score += 45
        reasons.append("ID внутри документа")
    if norm(first.get("tag")) and norm(first.get("tag")) == norm(second.get("tag")):
        score += 35
        reasons.append("Марка")
    for key, label, points in (("name","Название",25),("category","Категория",12),("layer","Слой",8)):
        value = norm(source.get(key))
        candidate = norm(other.get(key))
        if value and candidate and value == candidate:
            score += points
            reasons.append(label)
        elif key == "category" and value and candidate:
            conflicts.append(label)
    if score < 20:
        return None
    return dict(score=score, reasons=reasons, conflicts=conflicts, weak=score<35 or bool(conflicts))


def shortlist_many(db, sources, dataset):
    target = snapshot(db,dataset,"reader")
    jobs=[]
    for left in sources:
        ref, source = endpoint(db,left,"reader")
        if ref["dataset"] == dataset:
            raise ValueError("Выберите другой снимок для поиска")
        same = bool(ref["doc_id"] and ref["doc_id"] == target["source"].get("doc_id"))
        jobs.append((source,same,dict(best=[],matched=0,tied=0,highest=-1)))
    count=0
    for row in db.execute("""select ordinal,object_id,payload from model_objects
        where dataset_id=? and section='elements' order by ordinal""",(dataset,)):
        count+=1
        obj=decode_object(row["payload"])
        for source,same,state in jobs:
            hit=rank(source,obj,same)
            if not hit:
                continue
            state["matched"]+=1
            if hit["score"]>state["highest"]:
                state.update(highest=hit["score"],tied=1)
            elif hit["score"]==state["highest"]:
                state["tied"]+=1
            best=state["best"]
            priority=(hit["score"],-row["ordinal"])
            if len(best)<8 or priority>best[0][:2]:
                entry=(*priority,dict(identity(obj),object=row["object_id"],**hit))
                (heappush if len(best)<8 else heapreplace)(best,entry)
    if count!=target["counts"].get("elements",0):
        raise ValueError("Число элементов расходится с описью снимка")
    return [dict(total=count,matched=s["matched"],tied=s["tied"],
                 items=[v[2] for v in sorted(s["best"],reverse=True)]) for _,_,s in jobs]


def shortlist(db,left,dataset):
    return shortlist_many(db,[left],dataset)[0]


def suggest_group(ws,project,*,sources,dataset):
    if not isinstance(sources,list) or not 1<=len(sources)<=20:
        raise ValueError("За один раз выберите от одной до двадцати связей")
    with connection(ws.db_path(project),readonly=True) as db:
        db.execute("begin")
        return dict(options=shortlist_many(db,sources,dataset))


def suggest(ws,project,*,left,dataset):
    with connection(ws.db_path(project),readonly=True) as db:
        db.execute("begin")
        return shortlist(db,left,dataset)


def register(ws,project,*,left,right,version,standard,edition,clause,reason,title,expected=0,link=None,
             suggested=False,replacement=None):
    if type(version)!=int or type(expected)!=int or (link is not None and type(link)!=int):
        raise ValueError("Проверьте версию связи и документа")
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        db.execute("""create table if not exists im_element_links(
            id integer primary key,link integer not null,revision integer not null,
            at text not null,payload text not null,unique(link,revision))""")
        row=None
        if link is not None:
            row=db.execute("select * from im_element_links where link=? order by revision desc limit 1",(link,)).fetchone()
            if not row or expected!=row["revision"]:
                raise ValueError("Связь уже обновлена. Откройте свежий срез")
            old=json.loads(row["payload"])
            pub.require(db,old["document"]["source"],"editor")
            for side in ("left","right"):
                snapshot(db,old[side]["dataset"],"editor")
        elif expected!=0:
            raise ValueError("Выберите связь")
        else:
            link=db.execute("select coalesce(max(link),0)+1 from im_element_links").fetchone()[0]
        review=None
        if replacement is not None:
            if (not row or not isinstance(replacement,dict) or replacement.get("side") not in ("left","right")
                    or replacement.get("decision") not in ("accept","defer")):
                raise ValueError("Проверьте решение по связи")
            side=replacement["side"]
            original=old[side]
            target=text(replacement.get("dataset"),"новый снимок",200)
            src=snapshot(db,target,"editor")["source"]
            doc_id=original["doc_id"]
            if not doc_id or src.get("doc_id")!=doc_id or src["sha256"]==original["sha256"]:
                raise ValueError("Выберите новую редакцию того же документа")
            current=db.execute("select sha256 from cde_versions where doc_id=? order by version desc limit 1",
                               (doc_id,)).fetchone()
            if not current and _table(db,"document_versions"):
                current=db.execute("select sha256 from document_versions where doc_id=? order by rowid desc limit 1",
                                   (doc_id,)).fetchone()
            if not current or current[0]!=src["sha256"]:
                raise ValueError("Снимок уже заменён. Обновите группу")
            left,right=old["left"],old["right"]
            title,standard,edition,clause=(old[k] for k in ("title","standard","edition","clause"))
            review=dict(side=side,dataset=target,decision=replacement["decision"],previous=expected)
            suggested=review["decision"]=="accept"
            if suggested:
                chosen=dict(dataset=target,object=replacement.get("object"))
                if side=="left":
                    left=chosen
                else:
                    right=chosen
            else:
                version=old["document"]["version"]
        a,x=endpoint(db,left,"editor")
        b,y=endpoint(db,right,"editor")
        if a["dataset"]==b["dataset"]:
            raise ValueError("Нужны два разных снимка модели")
        row=_table(db,"cde_versions") and db.execute("select * from cde_versions where version=?",(version,)).fetchone()
        if not row:
            raise ValueError("Выберите редакцию документа СОД")
        pub.require(db,row["source_id"],"editor")
        document=dict(source=row["source_id"],version=version,name=row["path"],sha256=row["sha256"])
        def props(item):
            values=item.get("properties")
            return values if isinstance(values,dict) else {}
        first,last=props(x),props(y)
        delta=[k for k in sorted(first.keys()|last.keys()) if k not in first or k not in last or first[k]!=last[k]]
        def preview(values,k):
            if k not in values:
                return "Нет поля"
            v=values[k]
            if v is None:
                return "Нет значения"
            if isinstance(v,list):
                if len(v)>8 or any(isinstance(item,(dict,list)) for item in v):
                    return f"Список · {len(v)}"
                v=" · ".join(str(item) for item in v)
            elif isinstance(v,dict):
                return f"Группа · {len(v)}"
            elif isinstance(v,bool):
                return "Да" if v else "Нет"
            return str(v)[:160] if str(v).strip() else "Пусто"
        preview_rows=[dict(field=k,before=preview(first,k),after=preview(last,k)) for k in delta[:10]]
        data=dict(left=a,right=b,document=document,standard=text(standard,"документ",200),
            edition=text(edition,"редакция",120),clause=text(clause,"пункт",150),
            title=text(title,"название",200),reason=text(reason,"основание",500),
            actor=pub.principal(),changed=len(delta),fields=delta[:60],preview=preview_rows)
        if type(suggested) is not bool:
            raise ValueError("Проверьте способ выбора")
        if suggested:
            options=shortlist(db,original,target) if review else shortlist(db,left,b["dataset"])
            wanted=chosen["object"] if review else b["object"]
            match=next((v for v in options["items"] if v["object"]==wanted),None)
            if not match:
                raise ValueError("Выбранного элемента нет среди предложенных")
            data["selection"]=dict(score=match["score"],reasons=match["reasons"],conflicts=match["conflicts"],
                                   weak=match["weak"],tied=options["tied"],matched=options["matched"],
                                   total=options["total"])
        if review:
            data["review"]=review
        stamp=now()
        db.execute("insert into im_element_links(link,revision,at,payload) values(?,?,?,?)",
                   (link,expected+1,stamp,encode(data)))
    return dict(link=link,revision=expected+1,at=stamp,**data)


def review_change(ws,project,*,link,expected,side,dataset,decision,reason,version,object=None):
    if type(link)!=int:
        raise ValueError("Выберите связь")
    return register(ws,project,link=link,expected=expected,reason=reason,version=version,
                    title=None,left=None,right=None,standard=None,edition=None,clause=None,
                    replacement=dict(side=side,dataset=dataset,decision=decision,object=object))
