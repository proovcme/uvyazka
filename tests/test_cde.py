from pathlib import Path
import pytest

from tools.cde_demo import webdav,seed
from uvyazka.core import Workspace
from uvyazka import cde_remote as remote
from uvyazka.cde import access,inventory,open_version


@pytest.fixture
def ws(tmp_path):
    ws=Workspace(tmp_path/"state")
    for project in ("example","second"):
        root=tmp_path/project
        root.mkdir()
        ws.create_project(project,"СОД",root)
    return ws


def test_webdav_import_revision_search_and_loss(ws):
    with webdav() as (url,files):
        key=seed(ws,url,files)
        def run(action="list",**kw):
            return access(ws,"example",action=action,source_id=key,**kw)
        name="Пояснительная записка.txt"
        listing=run()["items"]
        assert next(x for x in listing if x["path"]==name)["status"]=="changed"
        result=run("pull",paths=[name])["results"][0]
        assert result["changed"] and result["index_status"]=="text_indexed"
        assert not run("pull",paths=[name])["results"][0]["changed"]
        revisions=[x for x in inventory(ws,"example",key)["versions"] if x["path"]==name]
        assert len(revisions)==2 and len({r["doc_id"] for r in revisions})==1
        assert (ws.db_path("example").parent/"cde-versions"/revisions[-1]["sha256"]).is_file()
        with open_version(ws,"example",key,revisions[-1]["version"]) as doc:
            assert "Редакция 1" in b"".join(doc["blocks"]).decode()
        with pytest.raises(ValueError),open_version(ws,"second",key,revisions[-1]["version"]):
            pytest.fail("Редакция другого проекта")
        assert ws.search_project("example","резервный",doc_id=result["doc_id"])["results"]
        path=run(folder="01 Проектная документация")["items"][0]["path"]
        assert run("pull",folder="01 Проектная документация",paths=[path])["results"][0]["changed"]
        with pytest.raises(ValueError):
            access(ws,"second",action="list",source_id=key)
        with pytest.raises(ValueError):
            run("pull",paths=["../file"])
        del files[name]
        assert next(r for r in run()["items"] if r["path"]==name)["status"]=="missing"
        assert ws.source_record("example",result["doc_id"])[1].is_file()


def test_changed_since_selection(ws):
    with webdav() as (url,files):
        source=seed(ws,url,files)
        name="Пояснительная записка.txt"
        row=next(x for x in access(ws,"example",action="list",source_id=source)["items"] if x["path"]==name)
        expected={name:{k:row[k] for k in ("tag","modified","size")}}
        files[name]=b"x"*len(files[name])
        result=access(ws,"example",action="pull",source_id=source,paths=[name],expected=expected)
        assert "после выбора" in result["results"][0]["error"]
        assert len(inventory(ws,"example",source)["versions"])==2


def test_smb_path_native_copy_and_local_conflict(ws,tmp_path,monkeypatch):
    address=r"\\fileserver\share\ПД"
    assert remote.address("smb","smb://fileserver/share/ПД")==address
    root=tmp_path/"mounted"
    root.mkdir()
    def location(base,path):
        assert base==address
        return root/path
    monkeypatch.setattr(remote,"_smb",location)
    name="Насос.txt"
    (root/name).write_bytes(b"abcdef")
    source=access(ws,"example",action="connect",name="SMB",kind="smb",address=address)["source"]
    def pull():
        return access(ws,"example",action="pull",source_id=source["id"],paths=[name])["results"][0]
    doc=pull()
    assert doc["changed"]
    target=ws.source_record("example",doc["doc_id"])[1]
    target.write_bytes(b"local")
    (root/name).write_bytes(b"remote")
    assert "error" in pull()
    assert target.read_bytes()==b"local" and (root/name).read_bytes()==b"remote"
    with pytest.raises(ValueError,match="изменена"),open_version(ws,"example",source["id"],1):
        pytest.fail("Локальная копия изменена")


def test_reject_unsafe_paths():
    for path in ["../bad","/root","..","a//b","a\\b","x:stream","CON","trailing."]:
        with pytest.raises(ValueError):
            remote.relative(path)
    for url in ["http://untrusted.example/","https://user:pass@files/","https://files/path?secret=1"]:
        with pytest.raises(ValueError):
            remote.address("webdav",url)
    for path in [r"\\?\C:\foo",r"\\.\dev",r"\\server\share\..","C:/local"]:
        with pytest.raises(ValueError):
            remote.address("smb",path)
