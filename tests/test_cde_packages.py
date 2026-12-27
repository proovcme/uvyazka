from datetime import date
from io import BytesIO
import json
from unittest.mock import patch
from zipfile import ZipFile
import pytest

from tools.cde_demo import webdav,seed
from uvyazka import cde, cde_packages as packs, cde_publish as pub
from uvyazka.core import Workspace
from uvyazka.cde_models import _fields


@pytest.fixture
def store(tmp_path):
    ws=Workspace(tmp_path/"data")
    root=tmp_path/"project"
    root.mkdir()
    ws.create_project("example","Контроль",root)
    with webdav() as (url,files):
        key=seed(ws,url,files)
        yield (ws,"example",key),files


def lines():
    return [dict(kind="main",code="А",name="Записка",version=1),
            dict(kind="attachment",code="Б",name="Протокол",version=2),
            dict(kind="reference",code="В",name="Правила")]


def save(args,rows,**kw):
    return packs.save(*args,title="Тест",recipient="ПТО",lines=rows,**kw)


def publish(args,issue,recipient="ПТО"):
    return cde.access(*args[:2],source_id=args[2],action="publish",issue=issue,recipient=recipient,reason="Выдача")


def test_complete_and_receipt(store):
    args,files=store
    rows=lines()
    files["Пояснительная записка.txt"]="Учебная насосная. Редакция 1. Два рабочих насоса.".encode()
    rows[1]["version"]=None
    draft=save(args,rows)
    assert cde.inventory(*args)["packages"][0]["missing"]==1
    with pytest.raises(ValueError):
        packs.seal(*args,**draft,reason="test")
    current=save(args,lines(),**draft)
    with pytest.raises(ValueError):
        save(args,lines(),**draft)
    item=packs.seal(*args,**current,reason="Сборка")
    with pytest.raises(ValueError):
        save(args,lines(),**current)
    with pytest.raises(ValueError):
        packs.seal(*args,**current,reason="Повтор")
    with pytest.raises(ValueError):
        publish(args,item["issue"],"Другой")
    received=dict(received_on=date.today().isoformat(),evidence="Письмо № 1")
    with pytest.raises(ValueError):
        packs.receipt(*args,**current,**received)
    assert publish(args,item["issue"])["state"]=="published"
    assert cde.inventory(*args)["packages"][0]["receipt"] is None
    with ZipFile(BytesIO(files[item["destination"]])) as archive:
        assert archive.testzip() is None
        assert len(archive.namelist())==4
        manifest=json.loads(archive.read("manifest.json"))
        assert [x["version"] for x in manifest["lines"]]==[1,2,None]
        assert "Правила" in archive.read("Опись.csv").decode("utf-8-sig")
    packs.receipt(*args,**current,**received)
    with pytest.raises(ValueError):
        packs.receipt(*args,**current,**received)
    assert cde.inventory(*args[:2])["packages"][0]["receipt"]["evidence"]=="Письмо № 1"


def test_replacement_blocks_publication(store):
    args,files=store
    current=save(args,lines())
    item=packs.seal(*args,**current,reason="Сборка")
    cde.access(*args[:2],source_id=args[2],action="pull",paths=["Пояснительная записка.txt"])
    with pytest.raises(ValueError):
        publish(args,item["issue"])
    assert item["destination"] not in files
    assert cde.inventory(*args)["packages"][0]["stale"]==1


def test_remote_replacement_before_upload(store):
    args,files=store
    current=save(args,lines())
    item=packs.seal(*args,**current,reason="Сборка")
    result=publish(args,item["issue"])
    assert result["state"]=="conflict" and "Пояснительная" in result["message"]
    assert item["destination"] not in files


def test_permissions_and_duplicate_lines(store):
    args,_=store
    for changes in [dict(code="а"),dict(version=1),dict(version=999),dict(kind="reference")]:
        rows=lines()
        rows[1].update(changes)
        with pytest.raises(ValueError):
            save(args,rows)
    current=save(args,lines())
    pub.grant(*args,"reader","reader","Проверка")
    with patch.object(pub,"principal",return_value="reader"):
        with pytest.raises(ValueError):
            packs.seal(*args,**current,reason="Сборка")
    with patch.object(pub,"principal",return_value="blocked"):
        assert not cde.inventory(*args[:2])["packages"]


def test_units():
    def fields(a,b,units):
        return list(_fields({"properties":a},{"properties":b},units))
    assert fields({"end":[1000,0]},{"end":[1,0]},["mm","m"])[0]["delta_mm"]==["0","0"]
    assert fields({"radius":1},{"radius":1},["cm","m"])[0]["delta_mm"]==["990"]
    assert fields({"angle":1},{"angle":2},["mm","m"])[0]["delta_mm"] is None
    assert fields({"radius":1},{"radius":2},[None,"m"])[0]["delta_mm"] is None


def test_ifc_reexport_tag_and_ambiguous_values(store):
    from uvyazka.core import connection,encode
    from uvyazka.model_data import SQL
    from uvyazka.cde_models import compare
    args,files=store
    ws,project,key=args
    versions=[]
    for pass_no in (1,2):
        path=f"Экспорт {pass_no}.ifc"
        files[path]=f"test fixture {pass_no}".encode()
        doc=cde.access(ws,project,action="pull",source_id=key,paths=[path])["results"][0]
        versions.append(doc["version"])
        dataset=f"sample-{pass_no}"
        with connection(ws.db_path(project)) as db:
            for statement in SQL:
                db.execute(statement)
            sha=db.execute("select sha256 from cde_versions where version=?",(doc["version"],)).fetchone()[0]
            meta=dict(source=dict(doc_id=doc["doc_id"],sha256=sha),dataset_id=dataset,reader=dict(revision=1),
                      object_count=4,counts=dict(elements=4))
            db.execute("insert into model_datasets values(?,?)",(dataset,encode(meta)))
            for n,tag in enumerate(["Н-1","ДУБЛЬ","ДУБЛЬ",None]):
                oid=str(n)
                item=dict(object_id=oid,native_id=oid,identifiers=dict(global_id=dataset+oid,tag=tag),
                          properties=dict(attributes=dict(id=n+pass_no,Mark=pass_no)))
                db.execute("insert into model_objects values(?,?,?,?,?)",(dataset,oid,n,"elements",encode(item)))
    assert compare(*args,versions[1],previous=versions[0])["counts"]["added"]==4
    diff=compare(*args,versions[1],previous=versions[0],match="tag")
    assert diff["counts"]["changed"]==1 and diff["unmatched_before"]==diff["unmatched_after"]==3
    assert diff["examples"][0]["identity"]=="Н-1"
    assert diff["examples"][0]["fields"][0]["path"][-1]=="Mark"


def test_pinned_reference_is_private(store):
    from zipfile import ZipFile
    from uvyazka.cde_publish import issue_file
    args,files=store
    rows=lines()
    draft=save(args,[rows[0],rows[2]])
    for references in ({"В":9999},{"А":2},{"В":True}):
        with pytest.raises(ValueError):
            packs.seal(*args,**draft,reason="Проверка",references=references)
    issue=packs.seal(*args,**draft,reason="Ссылка",references={"В":2})["issue"]
    b=cde.inventory(*args)["packages"][0]["baseline"]
    assert b["status"]=="frozen" and b["configuration"]["references"]=={"В":2}
    ref=next(r for r in b["configuration"]["sources"] if not r["in_package"])
    with ZipFile(issue_file(*args,issue)[0]) as z:
        assert "files/"+ref["path"] not in z.namelist()
        assert ref["sha256"].encode() not in z.read("manifest.json")
    files[ref["path"]]=b"New reference"
    cde.access(*args[:2],source_id=args[2],action="pull",paths=[ref["path"]])
    assert cde.inventory(*args)["packages"][0]["baseline"]["status"]=="changed"
    with pytest.raises(ValueError,match="Зависимости"):
        publish(args,issue)


def test_addressed_batch(store):
    from uvyazka import cde_letters
    args,files=store
    files["Пояснительная записка.txt"]="Учебная насосная. Редакция 1. Два рабочих насоса.".encode()
    for extra in (["Пто "],["ГИП"," гип "],["ПТО2",None],[],[""]):
        with pytest.raises(ValueError):
            save(args,lines(),additional=extra)
    assert not cde.inventory(*args)["packages"]
    result=save(args,lines(),additional=["Адресат два","Адресат три"])
    ids=result["batch"]
    assert len(ids)==3
    with pytest.raises(ValueError):
        save(args,lines()[:1],package=ids[1],revision=1)
    names=["ПТО","Адресат два","Адресат три"]
    today=date.today().isoformat()
    def state():
        return cde.inventory(*args)["packages"][0]["batch"]
    for pid,name in zip(ids,names):
        draft=dict(package=pid,revision=1)
        issue=packs.seal(*args,**draft,reason="Рассылка")["issue"]
        assert publish(args,issue,name)["state"]=="published"
        with ZipFile(pub.issue_file(*args,issue)[0]) as z:
            manifest=z.read("manifest.json").decode()
            assert json.loads(manifest)["recipient"]==name
            assert not any(n in manifest for n in names if n!=name)
        lid=cde_letters.record(*args,**draft,expected=0,number="1",issued_on=today,sender="ГИП",
                               signer="ГИП",message="Направляем")["letter"]
        cde_letters.record(*args,**draft,expected=lid,sent_on=today,evidence="Реестр")
    from uvyazka.cde_batch import render
    with patch.object(pub,"role",return_value="blocked"),pytest.raises(ValueError):
        render(*args,ids[0])
    with pytest.raises(ValueError):
        render(*args,ids[1])
    for i,pid in enumerate(ids,1):
        packs.receipt(*args,package=pid,revision=1,received_on=today,evidence="Акт <1>")
        report=render(*args,ids[0])
        assert "Акт &lt;1&gt;" in report and f"получение {i} из 3" in report
        b=state()
        assert b["received"]==i and b["status"]==("received" if i==3 else "partial")
        assert sum(r["received"] for r in b["rows"])==i
        with pytest.raises(ValueError,match="уже подтвердил"):
            cde_letters.record(*args,package=pid,revision=1,expected=0)
