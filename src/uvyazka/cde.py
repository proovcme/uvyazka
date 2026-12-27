"""Versioned CDE intake and explicit issue workflow."""
from contextlib import contextmanager
import hashlib
import http.client
from pathlib import Path
import os
import threading
from uuid import uuid4

from . import cde_remote as remote
from . import cde_publish as publish
from .core import connection, digest, now
from .ingest import scan
from .lifecycle import _table
from .review_work import text

_LOCK=threading.Lock()


def inventory(workspace, project_id, source_id=None):
    from .cde_packages import listing
    with connection(workspace.db_path(project_id),readonly=True) as db:
        db.execute("begin")
        sources,history=[],[]
        if _table(db,"cde_sources"):
            sources=[dict(x,role=publish.role(db,x["id"])) for x in db.execute("select * from cde_sources order by created_at")]
            sources=[s for s in sources if s["role"]!="blocked"]
            if source_id:
                publish.require(db,source_id,"reader")
                history=[dict(x) for x in db.execute("""select v.*,d.index_status from cde_versions v
                    left join documents d on d.doc_id=v.doc_id where v.source_id=? order by v.version desc""",(source_id,))]
                publish.models(db,history)
        if source_id and not any(s["id"]==source_id for s in sources):
            raise ValueError("Источник отсутствует в проекте")
        from .cde_distribution import annotate
        from .cde_coordinates import records
        keys={source_id} if source_id else {s["id"] for s in sources}
        packages=listing(db,keys)
        annotate(db,packages)
        from .cde_letters import attach
        attach(db,packages)
        from . import cde_batch
        cde_batch.attach(db,packages)
        from .cde_survey import listing as surveys
        from .cde_benchmarks import listing as benchmarks
        from . import cde_baseline
        alignments=records(db,keys)
        if packages and _table(db,"cde_baselines"):
            cde_baseline.attach(db,packages,{k:cde_baseline.context(db,k) for k in {p["source_id"] for p in packages}})
        from .lifecycle_handover import listing as transfers
        return dict(people=cde_batch.roster(db) if source_id and publish.role(db,source_id) in ("owner","publisher") else [],transfers=transfers(db) if not source_id else [],project_id=project_id,sources=sources,versions=history,account=publish.principal(),
                    plans=cde_baseline.plans(db) if source_id else [],packages=packages,alignments=alignments,surveys=surveys(db,alignments),benchmarks=benchmarks(db,keys),
                    **publish.details(db,source_id))


@contextmanager
def open_version(ws,project,source_id,version):
    """Only serve verified bytes of an edition registered in this project."""
    with connection(ws.db_path(project),readonly=True) as db:
        publish.require(db,source_id,"reader")
        row=db.execute("select * from cde_versions where source_id=? and version=?",(source_id,version)).fetchone()
        if not row:
            raise ValueError("Редакция отсутствует в проекте")
        current=not db.execute("select 1 from cde_versions where source_id=? and path=? and version>?",
                               (source_id,row["path"],version)).fetchone()
    base=ws.db_path(project).parent
    path=remote.relative(row["path"])
    sha=row["sha256"]
    if len(sha)!=64 or any(c not in "0123456789abcdef" for c in sha):
        raise ValueError("Повреждена запись о редакции")
    file=(base/"cde"/remote.relative(source_id)/path if current else base/"cde-versions"/sha)
    if file.resolve()!=file.absolute() or not file.is_file():
        raise ValueError("Локальная копия недоступна")
    with file.open("rb") as stream:
        checksum=hashlib.sha256()
        for block in iter(lambda:stream.read(1024*1024),b""):
            checksum.update(block)
        if checksum.hexdigest()!=sha or stream.tell()!=row["size"]:
            raise ValueError("Локальная копия изменена. Проверьте редакцию")
        stream.seek(0)
        yield dict(name=Path(path).name,size=row["size"],blocks=iter(lambda:stream.read(1024*1024),b""))


def _folder(parent,path):
    target=parent/path
    if target.resolve()!=target.absolute():
        raise ValueError("Для хранения копий нужна папка без ссылок")
    target.mkdir(exist_ok=True,parents=True)
    return target


def _connect(ws,project,kind,address,name,user,password):
    text(name,"название",120)
    source=dict(address=remote.address(kind,address),kind=kind)
    with connection(ws.db_path(project),readonly=True) as db:
        if _table(db,"cde_sources"):
            existing=db.execute("select id from cde_sources where kind=? and address=?",(kind,source["address"])).fetchone()
            if existing:
                publish.require(db,existing["id"],"reader")
    rows=remote.listing(source,"",user,password)
    with _LOCK:
        sources=inventory(ws,project)["sources"]
        existing=next((x for x in sources if x["address"]==source["address"] and x["kind"]==kind),None)
        if existing:
            return dict(source=existing,items=_annotate(ws,project,existing,"",rows))
        if any(s["name"].casefold()==name.strip().casefold() for s in sources):
            raise ValueError("Такое название уже занято")
        alias="cde-"+uuid4().hex[:12]
        root=_folder(ws.db_path(project).parent,"cde/"+alias)
        ws.link_source_folder(project,alias,str(root),_managed_cde=True)
        source.update(id=alias,name=name.strip(),created_at=now())
        with connection(ws.db_path(project)) as db:
            db.execute("begin immediate")
            db.execute("""create table if not exists cde_sources(id text primary key,name text not null,
                kind text not null,address text not null,created_at text not null,unique(kind,address))""")
            db.execute("""create table if not exists cde_versions(version integer primary key,source_id text not null,
                path text not null,doc_id text not null,sha256 text not null,size integer not null,
                modified text,tag text,received_at text not null)""")
            db.execute("insert into cde_sources values(:id,:name,:kind,:address,:created_at)",source)
            publish.own(db,alias)
            source["role"]="owner"
        return dict(source=source,items=_annotate(ws,project,source,"",rows))


def _annotate(ws,project,source,folder,rows):
    previous={}
    for v in inventory(ws,project,source["id"])["versions"]:
        if v["path"].rpartition("/")[0]==folder:
            previous.setdefault(v["path"],v)
    for row in rows:
        last=previous.pop(row["path"],None)
        row["status"]="folder" if row["folder"] else "new"
        if last and not row["folder"]:
            row["local"]=last
            row["status"]="changed" if any(last[k]!=row[k] for k in ("tag","modified","size")) else "cached"
    for path,last in previous.items():
        rows.append(dict(path=path,status="missing",folder=False,local=last,size=last["size"]))
    return rows


def _pull(ws,project,source,item,user,password,expected_sha=None):
    alias=source["id"]
    path=remote.relative(item["path"])
    base=ws.db_path(project).parent
    temp=_folder(base,"cde-staging")/(uuid4().hex+".part")
    try:
        with temp.open("xb") as stream:
            remote.download(source,item,stream,user,password)
        sha=digest(temp)
        if expected_sha and sha!=expected_sha:
            raise remote.Conflict("Содержимое на сервере отличается от выпуска")
        with _LOCK:
            root=_folder(base,"cde/"+alias)
            if ws.source_roots(project).get(alias)!=root:
                raise ValueError("Нарушена привязка рабочей копии к проекту")
            target=_folder(root,Path(path).parent)/Path(path).name
            if target.is_symlink() or target.resolve()!=target.absolute():
                raise ValueError("Недопустимый путь рабочей копии")
            with connection(ws.db_path(project),readonly=True) as db:
                last=db.execute("""select * from cde_versions where source_id=? and path=?
                                order by version desc limit 1""",(alias,path)).fetchone()
            current=digest(target) if target.exists() else None
            if current and current!=sha and (not last or last["sha256"]!=current):
                raise ValueError("Локальная копия изменена. Сохраните правки отдельно до обновления")
            if current!=sha:
                if current:
                    archive=_folder(base,"cde-versions")/current
                    if archive.is_symlink() or archive.resolve()!=archive.absolute():
                        raise ValueError("Недопустимый путь архива")
                    if not archive.exists():
                        import shutil
                        with target.open("rb") as src, archive.open("xb") as dest:
                            shutil.copyfileobj(src,dest)
                    if digest(archive)!=current:
                        raise ValueError("Не удалось сохранить прежнюю редакцию")
                if (digest(target) if target.exists() else None)!=current:
                    raise ValueError("Локальная копия изменилась во время получения")
                os.replace(temp,target)
            scan(ws,project,source_alias=alias,relative_prefix=path)
            with connection(ws.db_path(project)) as db:
                doc=db.execute("select doc_id,index_status from documents where relative_path=?",(alias+"/"+path,)).fetchone()
                changed=not last or last["sha256"]!=sha
                if changed:
                    db.execute("""insert into cde_versions(source_id,path,doc_id,sha256,size,modified,tag,received_at)
                               values(?,?,?,?,?,?,?,?)""",(alias,path,doc["doc_id"],sha,target.stat().st_size,
                                                           item["modified"],item["tag"],now()))
                else:
                    db.execute("update cde_versions set modified=?,tag=? where version=?",
                               (item["modified"],item["tag"],last["version"]))
                version=db.execute("select max(version) from cde_versions where source_id=? and path=?",(alias,path)).fetchone()[0]
                return dict(path=path,changed=changed,doc_id=doc["doc_id"],index_status=doc["index_status"],version=version)
    finally:
        temp.unlink(missing_ok=True)


def access(workspace, project_id, *, action, source_id=None, folder="", paths=None, expected=None,
           kind=None, address=None, name=None, user="", password="",issue=None,reason=None,
           account=None,level=None,recipient=None,version=None,fields=None):
    workspace.db_path(project_id)
    if not isinstance(user,str) or not isinstance(password,str):
        raise ValueError("Проверьте данные доступа")
    try:
        if action=="connect":
            return _connect(workspace,project_id,kind,address,name,user,password)
        if action=="model":
            return publish.read_model(workspace,project_id,source_id,version)
        if action in ("manifest","seal","receipt","review","copy_event","alignment","survey","deviation","letter","benchmark","outlook_check","reply","pair","baseline","recipients"):
            from .cde_batch import check_recipients
            from .cde_baseline import record as baseline
            from .cde_recheck import decide as pair
            from .cde_replies import review as reply
            from .cde_benchmarks import save as benchmark
            from .cde_outlook import check
            from .cde_letters import record as letter
            from .cde_survey import ingest,decide
            from .cde_distribution import record
            from .cde_coordinates import save
            from . import cde_packages as packs
            from .cde_review import respond
            if not isinstance(fields,dict):
                raise ValueError("Укажите состав операции")
            try:
                return {"manifest":packs.save,"seal":packs.seal,"receipt":packs.receipt,"review":respond,"benchmark":benchmark,
                        "copy_event":record,"alignment":save,"survey":ingest,"deviation":decide,"letter":letter,
                        "outlook_check":check,"reply":reply,"pair":pair,"baseline":baseline,"recipients":check_recipients}[action](
                    workspace,project_id,source_id,**fields)
            except TypeError as exc:
                raise ValueError("Проверьте поля комплекта") from exc
        if not source_id or action not in ("list","pull","grant","publish","share","withdraw","verify"):
            raise ValueError("Выберите подключение и действие")
        data=inventory(workspace,project_id,source_id)
        source=next(s for s in data["sources"] if s["id"]==source_id)
        if action=="grant":
            return publish.grant(workspace,project_id,source_id,account,level,reason)
        if action not in ("list","pull"):
            return publish.transition(workspace,project_id,source,issue,action,reason,recipient,user,password)
        if action=="pull":
            with connection(workspace.db_path(project_id),readonly=True) as db:
                publish.require(db,source_id,"editor")
        rows=remote.listing(source,folder,user,password)
        results=[]
        if action=="pull":
            allowed={r["path"]:r for r in rows if not r["folder"]}
            if not isinstance(paths,list) or not 1<=len(paths)<=50 or not all(
                    isinstance(p,str) and p in allowed for p in paths):
                raise ValueError("Выберите до 50 доступных файлов из текущей папки")
            if expected is not None and (not isinstance(expected,dict) or set(expected)!=set(paths)):
                raise ValueError("Обновите список и выберите файлы заново")
            for path in dict.fromkeys(paths):
                try:
                    if expected is not None and expected[path]!={
                            key:allowed[path][key] for key in ("tag","modified","size")}:
                        raise ValueError("Файл изменился после выбора. Проверьте новую редакцию")
                    results.append(_pull(workspace,project_id,source,allowed[path],user,password))
                except (OSError,http.client.HTTPException,ValueError) as exc:
                    results.append(dict(path=path,error=str(exc) if isinstance(exc,ValueError) else "Ошибка чтения файла"))
        return dict(source=source,items=_annotate(workspace,project_id,source,folder,rows),results=results)
    except (OSError,http.client.HTTPException) as exc:
        raise ValueError("Не удалось прочитать хранилище. Проверьте адрес, доступ и соединение") from exc
