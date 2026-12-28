"""Event records for external evidence and planned model deliveries."""
from datetime import date, datetime
import hashlib
import json

from . import cde_publish as pub
from .cde_archive import catalogue, manifest_bytes
from .core import connection, encode, now
from .lifecycle import _table
from .model_delivery import snapshot
from .review_work import text


def evidence(ws,project,*,key,package,expected,action,reason,receipt=None):
    if type(package)!=int or type(expected)!=int or action not in ("import","confirm","reject"):
        raise ValueError("Проверьте комплект и действие")
    reason=text(reason,"основание",500)
    doc=catalogue(ws,project,key,package)
    digest=hashlib.sha256(manifest_bytes(doc)).hexdigest()
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"editor" if action=="import" else "publisher")
        db.execute("""create table if not exists cde_verifications(
            id integer primary key,package integer,at text,payload text)""")
        row=db.execute("select * from cde_verifications where package=? order by id desc limit 1",
                       (package,)).fetchone()
        if (row["id"] if row else 0)!=expected:
            raise ValueError("Состояние квитанции изменилось")
        if action=="import":
            if (not isinstance(receipt,dict) or set(receipt)!={"schema","package","revision","manifest_sha256",
                    "verified","checked_at"} or receipt["schema"]!="uvyazka/verification/1"
                    or type(receipt["package"])!=int or receipt["package"]!=package
                    or type(receipt["revision"])!=int or receipt["revision"]!=doc["revision"]
                    or type(receipt["verified"])!=bool or receipt["manifest_sha256"]!=digest):
                raise ValueError("Квитанция не соответствует описи этого комплекта")
            when=datetime.fromisoformat(text(receipt["checked_at"],"момент проверки",60))
            if not when.tzinfo:
                raise ValueError("Нужен часовой пояс проверки")
            if any(json.loads(r[0])["receipt"]==receipt for r in db.execute(
                    "select payload from cde_verifications where package=?",(package,))):
                raise ValueError("Эта квитанция уже зарегистрирована")
            source=reason
        else:
            old=json.loads(row["payload"]) if row else None
            if not old or old["action"]!="import" or old["receipt"]["manifest_sha256"]!=digest:
                raise ValueError("Нужна новая квитанция для рассмотрения")
            receipt,source=old["receipt"],old["source"]
        stamp=now()
        event=dict(action=action,source=source,reason=reason,actor=pub.principal(),receipt=receipt,previous=expected)
        uid=db.execute("insert into cde_verifications(package,at,payload) values(?,?,?)",
                       (package,stamp,encode(event))).lastrowid
    return dict(id=uid,at=stamp,**event)


def plan(ws,project,*,uid,reason,item=None,expected=0,title=None,owner=None,due=None,run=None):
    if (type(uid)!=int or type(expected)!=int or (item is not None and type(item)!=int)
            or (run is not None and type(run)!=int)):
        raise ValueError("Проверьте назначение поставки")
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        row=_table(db,"delivery_profiles") and db.execute("""select * from delivery_profiles where id=?
            and id=(select max(id) from delivery_profiles where scope=(select scope from delivery_profiles where id=?))""",
            (uid,uid)).fetchone()
        if not row:
            raise ValueError("Выберите действующую редакцию профиля")
        spec=json.loads(row["payload"])
        for rule in spec["rules"]:
            snapshot(db,rule["dataset"],"editor")
        db.execute("""create table if not exists delivery_expectations(
            id integer primary key,item integer,at text,payload text)""")
        old=db.execute("select * from delivery_expectations where item=? order by id desc limit 1",(item,)).fetchone()
        if (old["id"] if old else 0)!=expected or (item is not None and not old):
            raise ValueError("План поставки изменился")
        prior=json.loads(old["payload"]) if old else {}
        if old and prior["profile"]!=spec["profile"]:
            raise ValueError("Профиль поставки не совпадает")
        if old:
            for rule in prior["rules"]:
                snapshot(db,rule["dataset"],"editor")
            if prior["dataset"]:
                snapshot(db,prior["dataset"],"editor")
        if item is None:
            item=db.execute("select coalesce(max(item),0)+1 from delivery_expectations").fetchone()[0]
        if run is not None:
            found=old and _table(db,"delivery_runs") and db.execute(
                "select * from delivery_runs where id=? and profile=?",(run,spec["profile"])).fetchone()
            if not found or json.loads(found["payload"])["uid"]!=uid:
                raise ValueError("Выберите проверку по действующей редакции профиля")
            dataset=found["dataset"]
            snapshot(db,dataset,"editor")
            if db.execute("select max(id) from delivery_runs where profile=? and dataset=?",
                          (spec["profile"],dataset)).fetchone()[0]!=run:
                raise ValueError("Есть более свежий протокол")
            title,owner,due=prior["title"],prior["owner"],prior["due"]
        else:
            dataset=prior.get("dataset")
            run=prior.get("run")
        stamp=now()
        data=dict(profile=spec["profile"],uid=uid,rules=spec["rules"],title=text(title,"модель",250),
                  owner=text(owner,"ответственный",160),due=date.fromisoformat(text(due,"срок",10)).isoformat(),
                  actor=pub.principal(),reason=text(reason,"основание",500),previous=expected,
                  dataset=dataset,run=run,presented=stamp if run!=prior.get("run") else prior.get("presented"))
        rid=db.execute("insert into delivery_expectations(item,at,payload) values(?,?,?)",
                       (item,stamp,encode(data))).lastrowid
    return dict(id=rid,item=item,at=stamp,**data)
