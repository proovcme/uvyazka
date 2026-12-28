"""Read-only WebDAV and native Windows SMB. No credential persistence or redirects."""
import base64
import http.client
import os
from pathlib import Path, PureWindowsPath
import re
import stat
from urllib.parse import quote, unquote, urlsplit, urljoin
from xml.etree import ElementTree as ET

MAX_LIST = 8*1024*1024
MAX_FILE = 512*1024*1024
PROPS = b'<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/><d:getcontentlength/><d:getetag/><d:getlastmodified/></d:prop></d:propfind>'


def relative(value, *, root=False):
    if value=="" and root:
        return ""
    if not isinstance(value,str) or not value or len(value)>1024:
        raise ValueError("Укажите относительное имя файла или папки")
    for part in value.split("/"):
        if (not part or part in (".","..") or part.endswith((" ",".")) or
                re.search(r'[<>:"\\|?*\x00-\x1f]',part) or PureWindowsPath(part).is_reserved()):
            raise ValueError("Недопустимый путь к документу")
    return value


def address(kind, value):
    if not isinstance(value,str) or not value.strip() or len(value)>2048:
        raise ValueError("Укажите адрес хранилища")
    value=value.strip()
    if kind=="smb":
        if value.startswith("smb://"):
            value="\\\\"+unquote(value[6:]).replace("/","\\")
        parts=value.rstrip("\\").split("\\")
        if parts[:2]!=["",""] or len(parts)<4 or not re.fullmatch(r"[\w.-]+",parts[2]):
            raise ValueError(r"Укажите сетевую папку \\сервер\ресурс\папка")
        relative("/".join(parts[2:]))
        return "\\".join(parts)
    if kind!="webdav":
        raise ValueError("Выберите WebDAV или SMB")
    u=urlsplit(value)
    if (not u.hostname or u.username is not None or u.query or u.fragment or "\\" in value or
            u.scheme!="https" and not (u.scheme=="http" and u.hostname in ("localhost","127.0.0.1","::1"))):
        raise ValueError("Нужен адрес WebDAV по HTTPS без пароля и параметров")
    path=unquote(u.path,errors="strict").strip("/")
    if any(p in (".","..","") for p in path.split("/")) and path:
        raise ValueError("Проверьте путь WebDAV")
    return u.scheme+"://"+u.netloc+"/"+(quote(path)+"/" if path else "")


def _dav(base, path, method, user, password, etag=None, upload=None):
    u=urlsplit(base)
    headers={"Accept-Encoding":"identity"}
    if user or password:
        if u.scheme!="https" or ":" in user:
            raise ValueError("Пароль поддерживается только по HTTPS. Проверьте имя пользователя")
        headers["Authorization"]="Basic "+base64.b64encode((user+":"+password).encode()).decode()
    if method=="PROPFIND":
        headers.update({"Depth":"1","Content-Type":"application/xml; charset=utf-8"})
    elif method=="PUT":
        headers.update({"Content-Type":"application/octet-stream","If-None-Match":"*",
                        "Content-Length":str(os.fstat(upload.fileno()).st_size)})
    elif etag and not etag.startswith("W/"):
        headers["If-Match"]=etag
    client=(http.client.HTTPSConnection if u.scheme=="https" else http.client.HTTPConnection)(
        u.hostname,u.port,timeout=25)
    try:
        client.request(method,u.path+quote(path),body=PROPS if method=="PROPFIND" else upload,headers=headers)
        result=client.getresponse()
        if method=="PUT" and result.status in (409,412):
            raise Conflict("Имя уже занято или папка изменилась")
        if method=="PUT" and result.status in (401,403,405,423):
            raise Refused("Сервер отклонил запись. Проверьте права и блокировку файла")
        if result.status not in {"PROPFIND":(207,),"GET":(200,),"PUT":(200,201,204)}[method]:
            raise ValueError({401:"Проверьте логин и пароль WebDAV",403:"Нет доступа к папке или файлу",
                              404:"Файл или папка больше не доступны",412:"Редакция изменилась. Обновите список"
                              }.get(result.status,f"WebDAV · ответ {result.status}. Проверьте прямой адрес папки"))
        if result.getheader("Content-Encoding","identity")!="identity":
            raise ValueError("Сервер изменил кодирование документа")
        yield result
    finally:
        client.close()


def _dav_list(base, folder, user, password):
    suffix=folder+"/" if folder else ""
    for response in _dav(base,suffix,"PROPFIND",user,password):
        raw=response.read(MAX_LIST+1)
    if len(raw)>MAX_LIST or b"<!DOCTYPE" in raw.upper() or b"\0" in raw:
        raise ValueError("Слишком большой или неподдерживаемый каталог WebDAV")
    try:
        tree=ET.fromstring(raw)
    except ET.ParseError:
        raise ValueError("Сервер не вернул каталог WebDAV") from None
    if tree.tag!="{DAV:}multistatus":
        raise ValueError("Ожидался каталог WebDAV")
    current=base+quote(suffix)
    root=urlsplit(current)
    prefix=unquote(root.path)
    found=False
    for node in tree.findall("{DAV:}response"):
        href=node.findtext("{DAV:}href")
        if not href:
            continue
        target=urlsplit(urljoin(current,href))
        if (target.scheme,target.netloc)!=(root.scheme,root.netloc) or target.query or target.fragment:
            continue
        path=unquote(target.path,errors="strict").rstrip("/")
        own=path==prefix.rstrip("/")
        if not own and (not path.startswith(prefix) or "/" in path[len(prefix):]):
            continue
        props={}
        for ps in node.findall("{DAV:}propstat"):
            if re.search(r"\s200(?:\s|$)",ps.findtext("{DAV:}status","")):
                props.update({el.tag:el for el in ps.findall("{DAV:}prop/*")})
        if not props:
            raise ValueError("Не все элементы каталога доступны для чтения")
        resource=props.get("{DAV:}resourcetype")
        is_dir=resource is not None and resource.find("{DAV:}collection") is not None
        if own:
            found=is_dir
            continue
        def prop(key):
            el=props.get("{DAV:}"+key)
            return el.text if el is not None else None
        size=prop("getcontentlength")
        yield dict(path=relative(suffix+path[len(prefix):]),folder=is_dir,
                   size=int(size) if size and size.isdecimal() and not is_dir else None,
                   modified=prop("getlastmodified"),tag=prop("getetag"))
    if not found:
        raise ValueError("Проверьте адрес коллекции WebDAV")


def _smb(base,path):
    if os.name!="nt":
        raise ValueError("Для доступа по UNC запустите Увязку в Windows")
    node=Path(base)
    for part in path.split("/") if path else []:
        node=node/part
        if getattr(node.lstat(),"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Переход по ссылкам в сетевой папке отключён")
    return node


def _smb_list(base,folder):
    with os.scandir(_smb(base,folder)) as entries:
        for entry in entries:
            info=entry.stat(follow_symlinks=False)
            if entry.is_symlink() or getattr(info,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT:
                continue
            is_dir=entry.is_dir(follow_symlinks=False)
            if not is_dir and not entry.is_file(follow_symlinks=False):
                continue
            yield dict(path=relative((folder+"/" if folder else "")+entry.name),folder=is_dir,
                       size=None if is_dir else info.st_size,modified=str(info.st_mtime_ns),tag=None)


def listing(source,folder,user="",password=""):
    relative(folder,root=True)
    base=address(source["kind"],source["address"])
    rows=list(_smb_list(base,folder) if source["kind"]=="smb" else _dav_list(base,folder,user,password))
    if len({r["path"].casefold() for r in rows})!=len(rows):
        raise ValueError("Есть имена, различающиеся только регистром. Проверьте каталог")
    return sorted(rows,key=lambda r:(not r["folder"],r["path"].casefold()))


def download(source,item,output,user="",password=""):
    base=address(source["kind"],source["address"])
    path=relative(item["path"])
    def copy(stream):
        total=0
        while chunk:=stream.read(1024*1024):
            total+=len(chunk)
            if total>MAX_FILE:
                raise ValueError("Для импорта выберите файл до 512 МиБ")
            output.write(chunk)
        if item["size"] is not None and total!=item["size"]:
            raise ValueError("Размер не совпал. Обновите список файлов")
    if item["folder"] or (item["size"] or 0)>MAX_FILE:
        raise ValueError("Выберите файл до 512 МиБ")
    if source["kind"]=="smb":
        with _smb(base,path).open("rb") as stream:
            copy(stream)
            if str(os.fstat(stream.fileno()).st_mtime_ns)!=item["modified"]:
                raise ValueError("Файл изменился в процессе чтения")
    else:
        for response in _dav(base,path,"GET",user,password,item["tag"]):
            if item["tag"] and response.getheader("ETag",item["tag"])!=item["tag"]:
                raise ValueError("Редакция изменилась при чтении")
            copy(response)
            if response.length:
                raise ValueError("Загрузка прервалась. Повторите получение файла")


class Conflict(ValueError):
    pass


class Refused(ValueError):
    pass


def create(source,path,stream,user="",password=""):
    """Create only. Never truncate or replace an existing remote file."""
    from uuid import uuid4
    import shutil
    base=address(source["kind"],source["address"])
    relative(path)
    if source["kind"]=="webdav":
        for _ in _dav(base,path,"PUT",user,password,upload=stream):
            pass
        return
    directory=_smb(base,path.rpartition("/")[0])
    target=directory/path.split("/")[-1]
    temp=directory/(".uvyazka-"+uuid4().hex+".part")
    with temp.open("xb") as dest:
        try:
            shutil.copyfileobj(stream,dest,1024*1024)
            dest.flush()
            os.fsync(dest.fileno())
        except BaseException:
            dest.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        # Windows rename fails if the destination appeared while staging.
        if os.name=="nt":
            os.rename(temp,target)
        else:
            os.link(temp,target)
    except FileExistsError:
        raise Conflict("Имя занято во время публикации") from None
    finally:
        temp.unlink(missing_ok=True)
