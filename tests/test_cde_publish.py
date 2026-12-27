from io import BytesIO
from unittest.mock import patch
import pytest

from tools.cde_demo import webdav
from uvyazka import cde_publish as pub
from uvyazka import cde_remote as remote
from uvyazka.cde import access,inventory
from uvyazka.core import Workspace,connection


@pytest.fixture
def project(tmp_path):
    ws=Workspace(tmp_path/"data")
    root=tmp_path/"project"
    root.mkdir()
    ws.create_project("test","Контроль",root)
    return ws,"test"


def stage(ws,p,key,path,version=None,body=b"new bytes"):
    return pub.draft(ws,p,key,path,version,BytesIO(body),len(body))["issue"]


def act(ws,p,key,issue,action):
    return access(ws,p,source_id=key,action=action,issue=issue,reason="Проверено",recipient="ПТО")


def test_issue_webdav(project):
    ws,p=project
    with webdav() as (url,files):
        key=access(ws,p,action="connect",name="ПД",kind="webdav",address=url)["source"]["id"]
        path="01 Проектная документация/Объёмы.txt"
        issue=stage(ws,p,key,path)
        with pytest.raises(ValueError):
            act(ws,p,key,issue,"publish")
        assert path not in files
        act(ws,p,key,issue,"share")
        result=act(ws,p,key,issue,"publish")
        assert result["state"]=="published" and files[path]==b"new bytes", result
        with pytest.raises(ValueError):
            act(ws,p,key,issue,"publish")
        next_id=stage(ws,p,key,path,result["version"],b"revision")
        act(ws,p,key,next_id,"share")
        assert act(ws,p,key,next_id,"publish")["state"]=="published"
        data=inventory(ws,p,key)
        assert files[path]==b"new bytes" and files[data["issues"][0]["destination"]]==b"revision"
        assert data["issues"][0]["recipient"]=="ПТО"
        assert data["issues"][0]["verified_version"]==data["versions"][0]["version"]
        assert [x["state"] for x in data["events"][:4]]==["published","sending","shared","draft"]


def test_conflict_and_reconcile(project):
    ws,p=project
    with webdav() as (url,files):
        source=access(ws,p,action="connect",name="РД",kind="webdav",address=url)["source"]
        key=source["id"]
        path="Расчёт.txt"
        issue=stage(ws,p,key,path)
        act(ws,p,key,issue,"share")
        create=remote.create
        def lost(*a):
            create(*a)
            raise OSError()
        with patch.object(remote,"create",lost):
            assert act(ws,p,key,issue,"publish")["state"]=="uncertain"
        with patch.object(remote,"create",side_effect=AssertionError):
            result=act(ws,p,key,issue,"verify")
            assert result["state"]=="published"
        issue=stage(ws,p,key,path,result["version"],b"v2")
        act(ws,p,key,issue,"share")
        files[path]=b"outside!"
        assert act(ws,p,key,issue,"publish")["state"]=="conflict"
        assert files[path]==b"outside!"
        file,_=pub.issue_file(ws,p,key,issue)
        assert file.read_bytes()==b"v2"
        with file.open("rb") as stream,pytest.raises(remote.Conflict):
            remote.create(source,path,stream)
        assert files[path]==b"outside!"


def test_roles(project):
    ws,p=project
    with webdav() as (url,files):
        key=access(ws,p,action="connect",name="ПД",kind="webdav",address=url)["source"]["id"]
        for role in ["reader","editor","publisher","blocked"]:
            pub.grant(ws,p,key,"engineer",role,"Решение")
            with patch.object(pub,"principal",return_value="engineer"):
                with pytest.raises(ValueError):
                    pub.grant(ws,p,key,"other","publisher","test")
                if role=="blocked":
                    assert not inventory(ws,p)["sources"]
                    with pytest.raises(ValueError):
                        access(ws,p,action="list",source_id=key)
                    with pytest.raises(ValueError):
                        pub.issue_file(ws,p,key,issue)
                if role in ["blocked","reader"]:
                    with pytest.raises(ValueError):
                        stage(ws,p,key,"New.txt")
                if role=="editor":
                    issue=stage(ws,p,key,"New.txt")
                    act(ws,p,key,issue,"share")
                    with pytest.raises(ValueError):
                        act(ws,p,key,issue,"publish")
                if role=="publisher":
                    assert act(ws,p,key,issue,"publish")["state"]=="published"


def test_smb_no_replace(project,tmp_path,monkeypatch):
    ws,p=project
    root=tmp_path/"network"
    root.mkdir()
    monkeypatch.setattr(remote,"_smb",lambda base,path:root/path)
    src=access(ws,p,action="connect",name="ПД",kind="smb",address=r"\\files\docs")["source"]
    key=src["id"]
    path="Насос.txt"
    issue=stage(ws,p,key,path)
    act(ws,p,key,issue,"share")
    assert act(ws,p,key,issue,"publish")["state"]=="published"
    local,_=pub.issue_file(ws,p,key,issue)
    (root/path).write_bytes(b"other")
    with local.open("rb") as stream,pytest.raises(remote.Conflict):
        remote.create(src,path,stream)
    assert (root/path).read_bytes()==b"other" and list(root.iterdir())==[root/path]


def test_denied_and_legacy(project):
    ws,p=project
    with webdav() as (url,files):
        key=access(ws,p,action="connect",name="ПД",kind="webdav",address=url)["source"]["id"]
        with connection(ws.db_path(p)) as db:
            db.execute("drop table cde_roles")
        with pytest.raises(ValueError):
            stage(ws,p,key,"Новый.txt")
        pub.migrate(ws,p,key)
        with pytest.raises(ValueError):
            pub.migrate(ws,p,key)
        files["Только чтение/info.txt"]=b"info"
        i=stage(ws,p,key,"Только чтение/Новый.txt")
        act(ws,p,key,i,"share")
        denied=act(ws,p,key,i,"publish")
        assert denied["state"]=="shared" and "права" in denied["message"]
        assert "Только чтение/Новый.txt" not in files
        assert act(ws,p,key,i,"withdraw")["state"]=="withdrawn"


def test_model_revision(project):
    pytest.importorskip("ezdxf")
    from tools.cde_demo import engineering_demo
    ws,_=project
    root=ws.home.parent/"example"
    root.mkdir()
    p="example"
    ws.create_project(p,"Модель",root)
    with webdav() as (url,files):
        from tools.cde_demo import seed
        key=seed(ws,url,files)
        engineering_demo(ws,key,files)
        def latest():
            return next(x for x in inventory(ws,p,key)["versions"] if x.get("format")=="DXF")
        first=latest()
        data=pub.read_model(ws,p,key,first["version"])
        assert data["counts"]["elements"]==1 and latest()["snapshot"]["dataset_id"]==data["dataset_id"]
        path=first["path"]
        files[path]=files[path].replace(b"1200",b"1300")
        access(ws,p,source_id=key,action="pull",paths=[path])
        assert not latest()["snapshot"]
        with pytest.raises(remote.Conflict):
            pub.read_model(ws,p,key,first["version"])
        from uvyazka.cde_models import compare
        pub.read_model(ws,p,key,latest()["version"])
        changes=compare(ws,p,key,latest()["version"])
        assert changes["counts"]==dict(changed=1,added=0,removed=0,same=0)
        assert changes["previous"]==first["version"] and changes["examples"][0]["identity"]
        field=changes["examples"][0]["fields"][0]
        assert "1200" in field["before"] and "1300" in field["after"]
        assert field["delta_mm"]==["100","0","0"]
        from uvyazka.cde_comparison_report import render
        assert "Различия · 1 из 1" in render(ws,p,key,latest()["version"])
