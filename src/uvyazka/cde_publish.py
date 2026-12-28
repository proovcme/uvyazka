"""Local CDE workflow. Identity is the process account, never an HTTP field."""
from pathlib import Path
import hashlib
import http.client
import os
from uuid import uuid4

from . import cde_remote as remote
from .core import connection, now, digest
from .lifecycle import _table
from .review_work import text

ROLES=("blocked","reader","editor","publisher","owner")
FORMATS={".ifc",".dwg",".dxf",".nwd",".nwc",".rvt"}


def principal():
    if os.name!="nt":
        import pwd
        return pwd.getpwuid(os.geteuid()).pw_name
    import ctypes as c
    buf=c.create_unicode_buffer(1024)
    size=c.c_ulong(len(buf))
    if not c.windll.secur32.GetUserNameExW(2,buf,c.byref(size)):
        raise ValueError("Не удалось определить учётную запись Windows")
    return buf.value.casefold()


def schema(db):
    db.execute("""create table if not exists cde_roles(
        source_id text, account text, role text, primary key(source_id,account))""")
    db.execute("""create table if not exists cde_issues(
        id integer primary key, source_id text, path text, base_version integer, destination text,
        file_id text, sha256 text, size integer, author text, created_at text, state text,
        recipient text, published_at text, verified_version integer, message text)""")
    db.execute("""create table if not exists cde_log(
        id integer primary key, source_id text, issue integer, actor text, state text, reason text, recorded_at text)""")


def log(db,key,issue,state,reason):
    db.execute("insert into cde_log values(null,?,?,?,?,?,?)",(key,issue,principal(),state,reason,now()))


def own(db,key):
    schema(db)
    db.execute("insert into cde_roles values(?,?,'owner')",(key,principal()))
    log(db,key,None,"owner",principal())


def migrate(ws,project,key):
    """Local administrator operation for databases created before CDE roles."""
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        require(db,key,"reader")
        if role(db,key)!="legacy":
            raise ValueError("Владелец этого подключения уже задан")
        own(db,key)
    return dict(source_id=key,owner=principal())


def role(db,key):
    if not _table(db,"cde_roles") or not db.execute("select 1 from cde_roles where source_id=?",(key,)).fetchone():
        return "legacy"
    found=db.execute("select role from cde_roles where source_id=? and account=?",(key,principal())).fetchone()
    return found[0] if found else "blocked"


def require(db,key,level):
    if not _table(db,"cde_sources") or not db.execute("select 1 from cde_sources where id=?",(key,)).fetchone():
        raise ValueError("Хранилище не найдено")
    current=role(db,key)
    if current=="legacy":
        if level=="reader":
            return
        raise ValueError("Назначьте владельца старого подключения в локальной консоли")
    if ROLES.index(current)<ROLES.index(level):
        raise ValueError("Недостаточно прав для этого действия")


def details(db,key):
    result=dict(issues=[],members=[],events=[])
    if not _table(db,"cde_issues"):
        return result
    clause=" where source_id=?" if key else ""
    rows=db.execute("""select id,source_id,path,base_version,destination,sha256,size,author,created_at,
        state,recipient,published_at,verified_version,message from cde_issues"""+clause+" order by id desc",
        (key,) if key else ())
    allowed={r[0] for r in db.execute("select id from cde_sources") if role(db,r[0])!="blocked"}
    result["issues"]=[dict(r) for r in rows if r["source_id"] in allowed]
    parents={x["base_version"] for x in result["issues"] if x["state"]=="published" and x["base_version"]}
    latest={(r[0],r[1]):r[2] for r in db.execute("select source_id,path,max(version) from cde_versions group by source_id,path")}
    for row in result["issues"]:
        if row["state"]=="published":
            row["superseded"]=(row["verified_version"] in parents or
                latest.get((row["source_id"],row["destination"]))!=row["verified_version"])
    if key:
        admin=role(db,key)=="owner"
        if admin:
            result["members"]=[dict(r) for r in db.execute(
                "select account,role from cde_roles where source_id=? order by account",(key,))]
        result["events"]=[dict(r) for r in db.execute("select * from cde_log where source_id=? order by id desc",(key,))
                          if admin or r["issue"] is not None]
    return result


def models(db,history):
    """Only attach a snapshot with the same registered document and content."""
    snapshots={}
    if _table(db,"model_datasets"):
        import json
        for r in db.execute("select payload from model_datasets order by rowid"):
            item=json.loads(r[0])
            origin=item["source"]
            units=item.get("coverage",{}).get("units")
            snapshots[origin.get("doc_id"),origin.get("sha256")]=dict(reader_revision=item["reader"].get("revision"),
                insunits=units.get("INSUNITS") if isinstance(units,dict) else None,
                measures=item.get("coverage",{}).get("measures"),
                dataset_id=item["dataset_id"],counts=item["counts"],object_count=item["object_count"])
    parents={r[0]:r[1] for r in db.execute("select verified_version,base_version from cde_issues where state='published' and base_version is not null")} if _table(db,"cde_issues") else {}
    previous={}
    for row in reversed(history):
        row["previous"]=previous.get(row["path"],parents.get(row["version"]))
        previous[row["path"]]=row["version"]
        ext=Path(row["path"]).suffix.lower()
        if ext in FORMATS:
            row.update(format=ext[1:].upper(),snapshot=snapshots.get((row["doc_id"],row["sha256"])))


def read_model(ws,project,key,version):
    from .model_data import ModelData
    with connection(ws.db_path(project),readonly=True) as db:
        require(db,key,"reader")
        base=_base(db,key,version)
        if not base or Path(base["path"]).suffix.lower() not in FORMATS:
            raise ValueError("Выберите поддерживаемую модель")
    _,file=ws.source_record(project,base["doc_id"])
    if digest(file)!=base["sha256"]:
        raise ValueError("Локальная копия изменилась. Получите редакцию заново")
    result=ModelData(ws).read(project,uuid4().hex,doc_id=base["doc_id"])
    if result["source"]["sha256"]!=base["sha256"]:
        raise ValueError("Снимок относится к другой редакции")
    return result


def grant(ws,project,key,account,level,reason):
    account=text(account,"учётная запись",256).strip()
    if os.name=="nt":
        account=account.casefold()
    if level not in ROLES[:-1] or account==principal():
        raise ValueError("Нельзя изменить владельца или назначить такую роль")
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        require(db,key,"owner")
        db.execute("insert or replace into cde_roles values(?,?,?)",(key,account,level))
        log(db,key,None,level,account+" · "+text(reason,"основание",500))
    return dict(account=account,role=level)


def _base(db,key,version):
    if version is None:
        return None
    if type(version)!=int:
        raise ValueError("Проверьте редакцию")
    row=db.execute("select * from cde_versions where source_id=? and version=?",(key,version)).fetchone()
    if not row or db.execute("select 1 from cde_versions where source_id=? and path=? and version>?",
                              (key,row["path"],version)).fetchone():
        raise remote.Conflict("Базовая редакция устарела. Получите актуальную копию")
    return row


def draft(ws,project,key,path,version,stream,length,*,attach=None):
    from .cde import _folder
    path=remote.relative(path)
    if type(length)!=int or not 1<=length<=remote.MAX_FILE:
        raise ValueError("Нужен непустой файл до 512 МиБ")
    database=ws.db_path(project)
    with connection(database,readonly=True) as db:
        require(db,key,"editor")
    file_id=uuid4().hex
    target=_folder(database.parent,"cde-outbox")/file_id
    try:
        with target.open("xb") as dest:
            remaining=length
            while remaining:
                chunk=stream.read(min(remaining,1024*1024))
                if not chunk:
                    raise ValueError("Получен неполный файл")
                dest.write(chunk)
                remaining-=len(chunk)
        sha=digest(target)
        with connection(database) as db:
            db.execute("begin immediate")
            require(db,key,"editor")
            base=_base(db,key,version)
            if base and (path!=base["path"] or sha==base["sha256"]):
                raise ValueError("Выберите изменённый файл для указанной редакции")
            if not base and db.execute("select 1 from cde_versions where source_id=? and path=?",(key,path)).fetchone():
                raise ValueError("Выберите «Новая редакция» в истории этого документа")
            i=db.execute("""insert into cde_issues(source_id,path,base_version,file_id,sha256,size,author,created_at,state)
                          values(?,?,?,?,?,?,?,?,'draft')""",(key,path,version,file_id,sha,length,principal(),now())).lastrowid
            dest=path
            if base:
                from pathlib import PurePosixPath
                import re
                p=PurePosixPath(path)
                stem=re.sub(r"\.uv-\d+$","",p.stem)
                dest=remote.relative(str(p.with_name(f"{stem}.uv-{i:04d}{p.suffix}")))
                if dest.casefold()==path.casefold():
                    raise ValueError("Имя совпало с базовым. Выберите новое имя")
            db.execute("update cde_issues set destination=? where id=?",(dest,i))
            log(db,key,i,"draft",dest)
            if attach:
                attach(db,i)
        return dict(issue=i,destination=dest)
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def issue_file(ws,project,key,issue):
    with connection(ws.db_path(project),readonly=True) as db:
        require(db,key,"reader")
        row=db.execute("select * from cde_issues where id=? and source_id=?",(issue,key)).fetchone()
        if not row:
            raise ValueError("Выпуск не найден")
        file=ws.db_path(project).parent/"cde-outbox"/remote.relative(row["file_id"])
        if file.resolve()!=file.absolute() or not file.is_file() or digest(file)!=row["sha256"]:
            raise ValueError("Рабочий файл изменён или отсутствует")
        return file,dict(row)


def _check_base(source,base,rows,user,password):
    if not base:
        return
    entry=next((x for x in rows if x["path"]==base["path"] and not x["folder"]),None)
    if not entry or any(base[k] is not None and base[k]!=entry[k] for k in ("tag","modified","size")):
        raise remote.Conflict("Исходная редакция изменилась. Получите её заново")
    checksum=hashlib.sha256()
    class Sink:
        write=staticmethod(checksum.update)
    remote.download(source,entry,Sink(),user,password)
    if checksum.hexdigest()!=base["sha256"]:
        raise remote.Conflict("Содержимое исходной редакции изменилось")


def transition(ws,project,source,issue,action,reason,recipient,user,password):
    from .cde import _pull
    key=source["id"]
    database=ws.db_path(project)
    text(reason,"основание",500)
    allowed={"share":("draft",),"publish":("shared",),"verify":("uncertain","sending"),
             "withdraw":("draft","shared","conflict")}
    if action not in allowed or type(issue)!=int:
        raise ValueError("Проверьте действие и номер выпуска")
    with connection(database) as db:
        db.execute("begin immediate")
        require(db,key,"editor" if action=="share" else "publisher")
        row=db.execute("select * from cde_issues where id=? and source_id=?",(issue,key)).fetchone()
        if not row or row["state"] not in allowed[action]:
            raise ValueError("Статус изменился. Обновите список выпусков")
        if action in ("share","withdraw"):
            state="shared" if action=="share" else "withdrawn"
            db.execute("update cde_issues set state=? where id=?",(state,issue))
            log(db,key,issue,state,reason)
            return dict(state=state)
        if action=="publish":
            recipient=text(recipient,"получатель",250).strip()
            from .cde_packages import check_publish
            members=check_publish(db,key,issue,recipient)
            db.execute("update cde_issues set state='sending',recipient=? where id=?",(recipient,issue))
            log(db,key,issue,"sending",reason+" · "+recipient)
    state="uncertain"
    message="Проверьте результат на сервере"
    verified=None
    sent=False
    written=False
    try:
        file,item=issue_file(ws,project,key,issue)
        dest=item["destination"]
        folder=dest.rpartition("/")[0]
        if action=="publish":
            with connection(database,readonly=True) as db:
                base=_base(db,key,item["base_version"])
                if base and db.execute("""select 1 from cde_issues where source_id=? and base_version=?
                      and id<>? and state in ('published','sending','uncertain')""",(key,base["version"],issue)).fetchone():
                    raise remote.Conflict("По этой редакции уже есть выдача. Проверьте историю")
            rows=remote.listing(source,folder,user,password)
            if any(r["path"].casefold()==dest.casefold() for r in rows):
                raise remote.Conflict("Имя на сервере занято. Исходный файл сохранён")
            _check_base(source,base,rows,user,password)
            folders={folder:rows}
            for member in members:
                parent=member["path"].rpartition("/")[0]
                if parent not in folders:
                    folders[parent]=remote.listing(source,parent,user,password)
                try:
                    _check_base(source,member,folders[parent],user,password)
                except remote.Conflict as exc:
                    raise remote.Conflict(member["path"]+" · "+str(exc)) from None
            with connection(database,readonly=True) as db:
                require(db,key,"publisher")
                _base(db,key,item["base_version"])
                check_publish(db,key,issue,recipient)
            with file.open("rb") as stream:
                sent=True
                remote.create(source,dest,stream,user,password)
                written=True
        rows=remote.listing(source,folder,user,password)
        entry=next((r for r in rows if r["path"]==dest and not r["folder"]),None)
        if not entry:
            raise ValueError("Файл не найден. Проверьте запись на сервере")
        result=_pull(ws,project,source,entry,user,password,expected_sha=item["sha256"])
        if item["base_version"] is not None:
            with connection(database,readonly=True) as db:
                base=_base(db,key,item["base_version"])
            try:
                _check_base(source,base,rows,user,password)
            except remote.Conflict:
                raise remote.Conflict("Новый файл записан, но исходная редакция изменилась. Сверьте обе копии") from None
        state="published"
        verified=result["version"]
        message="Содержимое сверено с сервером"
    except remote.Refused as exc:
        state="shared" if action=="publish" else "uncertain"
        message=str(exc)
    except remote.Conflict as exc:
        state="conflict"
        message=str(exc)
    except (OSError,http.client.HTTPException,ValueError) as exc:
        if action=="publish" and (not sent or isinstance(exc,PermissionError) and source["kind"]=="smb" and not written):
            state="shared"
        if isinstance(exc,ValueError):
            message=str(exc)
        elif isinstance(exc,PermissionError):
            message="Нет доступа к сетевой папке. Проверьте права Windows"
        else:
            message="Нет ответа от хранилища. Проверьте подключение"
    with connection(database) as db:
        db.execute("begin immediate")
        if db.execute("""update cde_issues set state=?,message=?,verified_version=?,published_at=?
                    where id=? and state in ('sending','uncertain')""",
                    (state,message,verified,now() if verified else None,issue)).rowcount!=1:
            raise ValueError("Выпуск уже проверен. Обновите список")
        log(db,key,issue,state,message if action=="publish" else reason+" · "+message)
    return dict(state=state,message=message,version=verified)
