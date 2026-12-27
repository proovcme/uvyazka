"""Ordered document manifests, immutable outgoing ZIPs and separate receipts."""
import csv
from datetime import date, datetime
import hashlib
from io import StringIO
import json
from tempfile import TemporaryFile
from zipfile import ZipFile, ZIP_STORED

from . import cde_publish as pub
from .cde_remote import MAX_FILE, relative
from .core import connection, encode, now
from .lifecycle import _table
from .review_work import text

KINDS={"main":"Основной","attachment":"Прилагаемый","reference":"Ссылочный"}


def _schema(db):
    db.execute("""create table if not exists cde_packages(
        id integer primary key, source_id text not null, issue integer unique, receipt text)""")
    db.execute("""create table if not exists cde_manifests(
        package integer, revision integer, data text, primary key(package,revision))""")


def _lineup(db,key,lines):
    if not isinstance(lines,list) or not 1<=len(lines)<=100:
        raise ValueError("Добавьте от 1 до 100 строк описи")
    codes,paths=set(),set()
    result=[]
    for raw in lines:
        if not isinstance(raw,dict) or raw.get("kind") not in KINDS:
            raise ValueError("Укажите тип документа")
        kind=raw["kind"]
        code=text(raw.get("code"),"обозначение",120).strip()
        name=text(raw.get("name"),"наименование",250).strip()
        if code.casefold() in codes:
            raise ValueError("Повтор обозначения в описи · "+code)
        codes.add(code.casefold())
        version=raw.get("version")
        line=dict(kind=kind,code=code,name=name,version=version)
        if version is not None:
            if kind=="reference" or type(version)!=int:
                raise ValueError("Для ссылочного документа файл не прикладывают")
            row=db.execute("select path,size,sha256,doc_id from cde_versions where source_id=? and version=?",
                           (key,version)).fetchone()
            if not row:
                raise ValueError("Редакция отсутствует в хранилище")
            path=relative(row["path"])
            if path.casefold() in paths:
                raise ValueError("Файл уже включён в опись")
            paths.add(path.casefold())
            line.update({k:row[k] for k in ("path","size","sha256")})
        result.append(line)
    if not any(x["kind"]=="main" for x in result):
        raise ValueError("Добавьте основной документ")
    return result


def _get(db,key,package,revision):
    if type(package)!=int or type(revision)!=int or not _table(db,"cde_packages"):
        raise ValueError("Проверьте номер комплекта и редакцию описи")
    row=db.execute("""select p.*,m.revision,m.data from cde_packages p join cde_manifests m on m.package=p.id
        where p.source_id=? and p.id=? order by revision desc limit 1""",(key,package)).fetchone()
    if not row or row["revision"]!=revision:
        raise ValueError("Опись изменилась или недоступна. Обновите список")
    return row


def save(ws,project,key,*,title,recipient,lines,package=None,revision=None,folder="",reissue=None,series=None,full=None,additional=None):
    from .cde_reissue import prepare
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"editor")
        _schema(db)
        from . import cde_batch
        if package is not None and (additional is not None or (type(package)==int and cde_batch.grouped(db,package))):
            raise ValueError("Описи рассылки зафиксированы. Создайте новый комплект по образцу")
        if package is None:
            package=db.execute("insert into cde_packages(source_id) values(?)",(key,)).lastrowid
            revision=0
        elif _get(db,key,package,revision)["issue"] is not None:
            raise ValueError("Опись зафиксирована. Создайте новый комплект")
        else:
            stored=json.loads(_get(db,key,package,revision)["data"])
            original=stored.get("reissue")
            if stored.get("full") and (not isinstance(full,dict) or full.get("package")!=stored["full"]["package"]):
                raise ValueError("Сохраните основание полного перевыпуска")
            if original and (not isinstance(reissue,dict) or reissue.get("package")!=original["package"]):
                raise ValueError("Сохраните связь с исходной выдачей")
        data=dict(title=text(title,"название",160).strip(),recipient=text(recipient,"получатель",250).strip(),
                  folder=relative(folder,root=True),author=pub.principal(),created_at=now(),lines=_lineup(db,key,lines))
        if series:
            data["series"]=text(series,"шифр",120).strip()
        if full is not None:
            if reissue is not None:
                raise ValueError("Выберите либо полный перевыпуск, либо частичное исправление")
            from .cde_full import prepare as complete
            data["full"]=complete(db,key,data,full,package)
        if reissue is not None:
            data["reissue"]=prepare(db,key,data,reissue,package)
            parent=_get(db,key,data["reissue"]["package"],data["reissue"]["revision"])
            inherited=json.loads(parent["data"]).get("series")
            if inherited:
                data["series"]=inherited
        db.execute("insert into cde_manifests values(?,?,?)",(package,revision+1,encode(data)))
        if additional is not None:
            _ready(db,key,data)
            ids=cde_batch.create(db,key,package,data,additional)
            return dict(package=package,revision=1,batch=ids)
    return dict(package=package,revision=revision+1)


def _state(db,key,data):
    missing=stale=files=0
    for line in data["lines"]:
        if line["kind"]=="reference":
            line["status"]="reference"
        elif not line["version"]:
            line["status"]="missing"
            missing+=1
        else:
            files+=1
            old=db.execute("""select 1 from cde_versions where source_id=? and path=? and version>?
                union all select 1 from cde_issues where source_id=? and base_version=? and state='published' limit 1""",
                (key,line["path"],line["version"],key,line["version"])).fetchone()
            line["status"]="stale" if old else "ready"
            stale+=bool(old)
    return dict(files=files,missing=missing,stale=stale)


def listing(db,keys):
    from .cde_review import annotate
    if not keys or not _table(db,"cde_packages"):
        return []
    result=[]
    for r in db.execute("""select p.*,m.revision,m.data,i.state,i.destination,i.published_at
          from cde_packages p join cde_manifests m on p.id=m.package
          left join cde_issues i on i.id=p.issue
          where m.revision=(select max(revision) from cde_manifests where package=p.id) order by p.id desc"""):
        if r["source_id"] not in keys:
            continue
        data=json.loads(r["data"])
        summary=_state(db,r["source_id"],data)
        if _table(db,"cde_verifications"):
            latest=db.execute("select payload from cde_verifications where package=? order by id desc limit 1",
                              (r["id"],)).fetchone()
            if latest:
                proof=json.loads(latest[0])
                summary["verification"]=dict(action=proof["action"],verified=proof["receipt"]["verified"],
                                             source=proof["source"])
        summary["review"]=annotate(db,r["id"],data["lines"],r["state"]=="published",bool(r["receipt"]))
        result.append(dict(id=r["id"],source_id=r["source_id"],revision=r["revision"],issue=r["issue"],
                           state=r["state"] or "planning",destination=r["destination"],published_at=r["published_at"],
                           receipt=json.loads(r["receipt"]) if r["receipt"] else None,**data,**summary))
    from .cde_reissue import annotate as link_reissues
    link_reissues(result)
    return result


def _ready(db,key,data):
    info=_state(db,key,data)
    if info["missing"] or info["stale"]:
        raise ValueError("В описи есть пропуски или заменённые редакции")
    if sum(x.get("size",0) for x in data["lines"])>MAX_FILE:
        raise ValueError("Размер файлов комплекта превышает 512 МиБ")


def check_publish(db,key,issue,recipient):
    if _table(db,"cde_packages"):
        row=db.execute("""select data,p.id from cde_packages p join cde_manifests m on m.package=p.id
            where p.source_id=? and p.issue=? order by revision desc limit 1""",(key,issue)).fetchone()
        if row:
            data=json.loads(row[0])
            if data["recipient"]!=recipient:
                raise ValueError("Получатель должен совпадать с зафиксированной описью")
            _ready(db,key,data)
            from .cde_baseline import guard
            guard(db,key,row[1])
            from .cde_batch import guard as check_list
            check_list(db,row[1])
            if data.get("full"):
                from .cde_full import prepare
                prepare(db,key,data,data["full"],row[1],check=True)
            return [dict(db.execute("select * from cde_versions where source_id=? and version=?",
                         (key,line["version"])).fetchone()) for line in data["lines"] if line["version"]]
    return []


def _csv(lines):
    out=StringIO()
    writer=csv.writer(out,delimiter=";")
    writer.writerow(["№","Вид","Обозначение","Наименование","Файл","Редакция СОД","Байт","SHA-256"])
    def safe(v):
        return "'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v
    for n,r in enumerate(lines,1):
        writer.writerow([n,KINDS[r["kind"]],safe(r["code"]),safe(r["name"]),safe(r.get("path","")),
                         r["version"],r.get("size"),r.get("sha256")])
    return out.getvalue().encode("utf-8-sig")


def seal(ws,project,key,*,package,revision,reason,plan_id=None,plan_revision=None,references=None):
    from .cde_baseline import capture,freeze
    from .document_tables import fingerprint
    from .cde import open_version
    text(reason,"основание",500)
    database=ws.db_path(project)
    with connection(database,readonly=True) as db:
        pub.require(db,key,"editor")
        row=_get(db,key,package,revision)
        if row["issue"] is not None:
            raise ValueError("Комплект уже собран")
        data=json.loads(row["data"])
        _ready(db,key,data)
        configuration=capture(db,key,data,plan_id,plan_revision,references=references)
    def attach(db,issue):
        current=_get(db,key,package,revision)
        if current["issue"] is not None:
            raise ValueError("Комплект уже собран")
        _ready(db,key,data)
        if data.get("full"):
            from .cde_full import prepare
            prepare(db,key,data,data["full"],package,check=True)
        if data.get("reissue"):
            from .cde_reissue import prepare
            prepare(db,key,data,data["reissue"],package)
        if configuration!=capture(db,key,data,plan_id,plan_revision,references=references):
            raise ValueError("Зависимости изменились при сборке. Обновите комплект")
        freeze(db,key,package,revision,issue,reason,configuration)
        db.execute("update cde_packages set issue=? where id=?",(issue,package))
        db.execute("update cde_issues set state='shared',recipient=? where id=?",(data["recipient"],issue))
        pub.log(db,key,issue,"shared",reason)
    with TemporaryFile(dir=database.parent) as temp:
        with ZipFile(temp,"w",compression=ZIP_STORED) as archive:
            for line in data["lines"]:
                if not line["version"]:
                    continue
                checksum=hashlib.sha256()
                with open_version(ws,project,key,line["version"]) as file,archive.open("files/"+line["path"],"w") as out:
                    for part in file["blocks"]:
                        checksum.update(part)
                        out.write(part)
                if checksum.hexdigest()!=line["sha256"]:
                    raise ValueError("Файл изменился в процессе сборки")
            archive.writestr("Опись.csv",_csv(data["lines"]))
            archive.writestr("manifest.json",encode(dict(package=package,revision=revision,configuration_sha256=fingerprint(configuration),**data)))
        size=temp.tell()
        temp.seek(0)
        dest="/".join(filter(None,[data["folder"],f"Комплект-{package:04d}-{revision}.zip"]))
        return pub.draft(ws,project,key,dest,None,temp,size,attach=attach)


def receipt(ws,project,key,*,package,revision,received_on,evidence,incoming=None):
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"publisher")
        return _save_receipt(db,key,package,revision,received_on,evidence,incoming)


def _save_receipt(db,key,package,revision,received_on,evidence,incoming,reply=None):
    row=_get(db,key,package,revision)
    issue=db.execute("select * from cde_issues where id=? and source_id=?",(row["issue"],key)).fetchone()
    if not issue or issue["state"]!="published" or row["receipt"]:
        raise ValueError("Подтверждение возможно один раз после публикации")
    if not isinstance(received_on,str) or not (datetime.fromisoformat(issue["published_at"]).astimezone().date()
            <=date.fromisoformat(received_on)<=date.today()):
        raise ValueError("Проверьте дату получения")
    item=dict(actor=pub.principal(),received_on=received_on,recorded_at=now(),evidence=text(evidence,"подтверждение",500))
    if incoming:
        item["incoming"]=text(incoming,"входящий номер",120)
    if _table(db,"cde_letters"):
        letter=db.execute("select id,dispatch,payload from cde_letters where package=? order by id desc limit 1",(package,)).fetchone()
        if letter and json.loads(letter["payload"]).get("retry"):
            if not letter["dispatch"]:
                raise ValueError("Сначала подтвердите повторную отправку")
            item["letter"]=letter["id"]
        if letter and letter["dispatch"]:
            event=json.loads(letter["dispatch"])
            if received_on<event["sent_on"]:
                raise ValueError("Получение раньше отправки")
            if event.get("outlook"):
                item["incoming"]=text(incoming,"входящий номер",120)
                item["letter"]=letter["id"]
    if reply:
        item["reply"]=reply
    db.execute("update cde_packages set receipt=? where id=?",(encode(item),package))
    pub.log(db,key,row["issue"],"received",received_on+" · "+evidence)
    return item
