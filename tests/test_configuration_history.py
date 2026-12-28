"""Synthetic-only tests for archives, delivery criteria and element lineage."""
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile
import pytest

from tools.lifecycle_demo import assurance_demo
from tools.cde_demo import webdav, seed, engineering_demo, demo_snapshots
from uvyazka import cde_archive as arc, cde_packages as packs, cde_publish as pub
from uvyazka import model_lineage as links, model_delivery as checks
from uvyazka.project_time import read


@pytest.fixture
def project(tmp_path):
    pytest.importorskip("ezdxf")
    ws=assurance_demo(tmp_path)
    with webdav() as (url,files):
        k=seed(ws,url,files)
        engineering_demo(ws,k,files)
        demo_snapshots(ws,k,files)
        yield ws,"example",k


def test_bundle_rejects_replaced_original_and_manifest(project):
    models=read(*project[:2])
    version=models["files"][0]["version"]
    packet=packs.save(*project,title="План",recipient="ПТО",lines=[
        dict(kind="main",code="А",name="План",version=version),
        dict(kind="reference",code="Б",name="Письмо")])
    packs.seal(*project,**packet,reason="Проверка",references={"Б":2})
    args=(*project,packet["package"])
    with arc.export(*args) as (f,n):
        result=arc.verify(*args,f,n)
        assert result["count"]==2 and not result["gaps"]
        f.seek(0)
        with pytest.raises(ValueError):
            arc.verify(*args,BytesIO(f.read()+b"junk"),n+4)
        with ZipFile(f) as z:
            members={name:z.read(name) for name in z.namelist()}
    def altered(changes):
        buf=BytesIO()
        with ZipFile(buf,"w") as z:
            for name,data in {**members,**changes}.items():
                if data is not None:
                    z.writestr(name,data)
        return arc.verify(*args,BytesIO(buf.getvalue()),buf.tell())
    original=next(n for n in members if n.startswith("files/"))
    for changes in [{original:b"x"*len(members[original])},{"manifest.json":b"{}"},
                    {"extra":b"x"},{original:None}]:
        with pytest.raises(ValueError):
            altered(changes)
    with patch.object(pub,"role",return_value="blocked"),pytest.raises(ValueError):
        arc.catalogue(*args)


def test_rules_replay_and_transfer(project):
    args=project[:2]
    first,second=[m["dataset"] for m in read(*args)["models"][:2]]
    params=dict(dataset=first,section="elements",fields=["layer"],basis="ТЗ",minimum=1)
    rules=dict(unit=dict(path="properties.unit",values=["мм"]),classifier=dict(path="category",values=["ARC"]))
    a=checks.check(*args,**params,constraints=rules)
    assert a["invalid"]==1 and a["mismatch"]["category"]==1 and a["missing"]["properties.unit"]==1
    b=checks.check(*args,**params,expected=a["id"],constraints=dict(classifier=dict(path="category",values=["LINE"])))
    assert b["passed"] and checks.repeat(*args,uid=a["id"])["matches"]
    assert read(*args)["models"][0]["check"]["id"]==b["id"]
    assert len(read(*args,at=a["at"])["models"][0]["history"])==1
    c=checks.repeat(*args,uid=b["id"],dataset=second)
    assert c["passed"] and c["inherited"]==b["id"]
    with pytest.raises(ValueError):
        checks.repeat(*args,uid=b["id"],dataset=second)
    with patch.object(pub,"role",return_value="blocked"),pytest.raises(ValueError):
        checks.repeat(*args,uid=b["id"])


def test_link_revision_isolation_and_permissions(project):
    args=project[:2]
    before=read(*args)
    def ref(model):
        dataset=model["dataset"]
        item=links.choices(*args,dataset=dataset,query="axes")["items"][0]
        return dict(dataset=dataset,object=item["object"])
    right,left=map(ref,before["models"][:2])
    entry=dict(left=left,right=right,title="Ось",reason="Уточнение",standard="СТО",clause="7")
    versions=[v["version"] for v in before["editions"] if v["name"].endswith(".dxf")]
    a=links.register(*args,**entry,version=versions[-1],edition="01")
    update=dict(entry,version=versions[0],edition="02",expected=1,link=a["link"])
    b=links.register(*args,**update)
    assert not read(*args,at=before["at"])["links"]
    old=read(*args,at=a["at"])["links"][0]
    assert old["reasons"] and len(old["history"])==1 and old["edition"]=="01"
    new=read(*args,compare=a["at"])
    assert new["links"][0]["revision"]==2 and not new["links"][0]["reasons"]
    assert new["indicators"]["before"]["links"]["attention"]==1
    assert new["indicators"]["after"]["links"]["attention"]==0
    assert new["models"][0]["version"]==versions[0]
    assert b["preview"][0]["field"]=="end"
    assert "1200" in b["preview"][0]["before"] and "1350" in b["preview"][0]["after"]
    assert b["changed"] and any(x["kind"]=="link" for x in new["changes"])
    with pytest.raises(ValueError):
        links.register(*args,**update)
    with pytest.raises(ValueError):
        links.register(*args,**dict(update,expected=2,left=right))
    with patch.object(pub,"role",return_value="reader"),pytest.raises(ValueError):
        links.register(*args,**dict(update,expected=2))
    with patch.object(pub,"role",return_value="blocked"):
        hidden=read(*args)
        assert not hidden["links"] and not hidden["editions"]
        with pytest.raises(ValueError):
            links.choices(*args,dataset=left["dataset"])


def test_detached_manifest_no_workspace(project,tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    from uvyazka import verify_configuration
    packet=packs.save(*project,title="Исходные данные",recipient="ПТО",lines=[
        dict(kind="main",code="А",name="Письмо",version=2)])
    packs.seal(*project,**packet,reason="Проверка")
    args=(*project,packet["package"])
    external=tmp_path/"isolated"
    external.mkdir()
    checker=external/"check.py"
    checker.write_bytes(Path(verify_configuration.__file__).read_bytes())
    original=arc.manifest_bytes(arc.catalogue(*args))
    (external/"trusted.json").write_bytes(original)
    with arc.export(*args) as (f,_):
        (external/"bundle.zip").write_bytes(f.read())
    def verify(*options):
        return subprocess.run([sys.executable,"-I","-S",*options,"check.py","bundle.zip","trusted.json"],
                              cwd=external,capture_output=True,timeout=20)
    direct = verify()
    assert direct.returncode == 0, direct.stderr
    # Simulate a redirected Windows stream on a machine without Cyrillic support.
    legacy = ("-c", "import runpy,sys; sys.argv.pop(0); "
              "sys.stdout.reconfigure(encoding='cp1252'); sys.stderr.reconfigure(encoding='cp1252'); "
              "runpy.run_path(sys.argv[0], run_name='__main__')")
    valid = verify(*legacy)
    assert valid.returncode == 0, valid.stderr
    assert "Состав и содержимое совпадают" in valid.stdout.decode("utf-8")
    (external/"trusted.json").write_bytes(b"{}")
    invalid = verify(*legacy)
    assert invalid.returncode == 1
    assert "Проверка не пройдена" in invalid.stderr.decode("utf-8")
    (external/"trusted.json").write_bytes(original)
    with ZipFile(external/"bundle.zip","w") as archive:
        archive.writestr("manifest.json",original)
        archive.writestr("files/2.txt",b"unknown")
    assert verify().returncode == 1


def test_profile_revision_and_run(project):
    from uvyazka import delivery_profiles as profiles
    args=project[:2]
    before=read(*args)
    left,right=[m["dataset"] for m in before["models"][:2]]
    params=dict(dataset=left,section="elements",fields=["layer"],basis="ТЗ",minimum=1)
    a=checks.check(*args,**params)
    b=checks.check(*args,**dict(params,minimum=2,expected=a["id"]))
    spec=dict(discipline="ГП",stage="РД",reason="Требования",rules=[a["id"],b["id"]])
    p=profiles.publish(*args,**spec)
    with pytest.raises(ValueError):
        profiles.publish(*args,**dict(spec,discipline=" гп "))
    with pytest.raises(ValueError):
        profiles.publish(*args,**dict(spec,rules=[a["id"],a["id"]],expected=p["id"]))
    first=profiles.apply(*args,uid=p["id"],dataset=right)
    assert not first["passed"] and [r["passed"] for r in first["checks"]]==[True,False]
    q=profiles.publish(*args,**dict(spec,rules=[a["id"]],expected=p["id"]))
    assert q["profile"]==p["profile"] and q["revision"]==2
    with pytest.raises(ValueError):
        profiles.apply(*args,uid=p["id"],dataset=left)
    with pytest.raises(ValueError):
        profiles.apply(*args,uid=q["id"],dataset=right)
    second=profiles.apply(*args,uid=q["id"],dataset=right,expected=first["id"])
    assert second["passed"]
    assert not read(*args,at=before["at"])["profiles"]
    early=read(*args,at=first["at"])["profiles"][0]
    assert len(early["history"])==1 and not early["runs"][0]["stale"]
    state=read(*args,compare=q["at"])
    assert state["indicators"]["before"]["profiles"]["stale"]==1
    assert state["indicators"]["after"]["profiles"]["attention"]==0
    assert len(state["profiles"][0]["journal"])==2 and any(c["kind"]=="run" for c in state["changes"])
    with patch.object(pub,"role",return_value="reader"),pytest.raises(ValueError):
        profiles.apply(*args,uid=q["id"],dataset=left)
    with patch.object(pub,"role",return_value="blocked"):
        hidden=read(*args)
        assert not hidden["profiles"] and not hidden["indicators"]["after"]["profiles"]["total"]


def test_suggestions_require_review(project):
    args=project[:2]
    d=read(*args)
    first,second=[m["dataset"] for m in d["models"][:2]]
    obj=links.choices(*args,dataset=first)["items"][0]
    ref=dict(dataset=first,object=obj["object"])
    result=links.suggest(*args,left=ref,dataset=second)
    assert result["total"]==1 and result["tied"]==1 and result["items"][0]["score"]==65
    assert not read(*args)["links"]
    with pytest.raises(ValueError):
        links.suggest(*args,left=ref,dataset=first)
    with patch.object(pub,"role",return_value="blocked"),pytest.raises(ValueError):
        links.suggest(*args,left=ref,dataset=second)
    right=dict(dataset=second,object=result["items"][0]["object"])
    rec=links.register(*args,version=2,left=ref,right=right,title="Сопоставление",
                       standard="СТО",edition="01",clause="7",reason="Проверено",suggested=True)
    assert rec["selection"]["score"]==65 and read(*args)["links"][0]["selection"]==rec["selection"]


def test_candidate_evidence_and_tie():
    src=dict(category="LINE",native_id="15",layer="AXES")
    assert not links.rank(dict(native_id="15"),dict(native_id="15"),False)
    assert links.rank(src,src,False)["weak"]
    x=dict(src,identifiers=dict(global_id="A"))
    y=dict(src,identifiers=dict(global_id="a"))
    assert links.rank(x,y,True)["conflicts"]==["IFC GlobalId"]
    assert links.rank(x,x,False)["score"]>links.rank(src,src,True)["score"]
    target=dict(source=dict(doc_id="b"),counts=dict(elements=12))
    records=[dict(object_id=str(i),ordinal=i,payload=None) for i in range(12)]
    from unittest.mock import Mock
    db=Mock()
    db.execute.return_value=records
    with patch.object(links,"snapshot",return_value=target),patch.object(links,"endpoint",
            return_value=(dict(dataset="initial",doc_id="a"),src)),patch.object(links,"decode_object",return_value=src):
        found=links.shortlist(db,{},"revised")
    assert found["tied"]==found["matched"]==12
    assert [v["object"] for v in found["items"]]==list(map(str,range(8)))


def test_external_verification_and_review(project):
    from uvyazka.delivery_control import evidence
    from uvyazka.verify_configuration import make_receipt
    from uvyazka import cde
    ws,p,key=project
    packet=packs.save(*project,title="Исходные данные",recipient="ПТО",lines=[
        dict(kind="main",code="А",name="Письмо",version=2)])
    packs.seal(*project,**packet,reason="Проверка")
    pid=packet["package"]
    data=make_receipt(arc.manifest_bytes(arc.catalogue(*project,pid)),False)
    params=dict(key=key,package=pid,reason="Учебный журнал",expected=0,action="import")
    with pytest.raises(ValueError):
        evidence(ws,p,**params,receipt=dict(data,manifest_sha256="a"*64))
    before=read(ws,p)
    a=evidence(ws,p,**params,receipt=data)
    with pytest.raises(ValueError):
        evidence(ws,p,**dict(params,expected=a["id"]),receipt=data)
    request=dict(params,expected=a["id"],action="confirm",reason="Проверено")
    with patch.object(pub,"role",return_value="editor"),pytest.raises(ValueError):
        evidence(ws,p,**request)
    evidence(ws,p,**request)
    assert not read(ws,p,at=before["at"])["packages"][0]["verifications"]
    assert read(ws,p,at=a["at"])["packages"][0]["verifications"][0]["action"]=="import"
    current=read(ws,p)
    assert current["indicators"]["after"]["verification"]["attention"]==1
    assert "receipt" not in current["packages"][0]
    assert cde.inventory(*project)["packages"][0]["verification"]["action"]=="confirm"
    with patch.object(pub,"role",return_value="blocked"):
        assert not read(ws,p)["indicators"]["after"]["verification"]["total"]


def test_planned_deadlines_and_rechecks(project):
    from uvyazka import delivery_profiles as profiles
    from uvyazka.delivery_control import plan
    args=project[:2]
    dataset=read(*args)["models"][0]["dataset"]
    rule=checks.check(*args,dataset=dataset,section="elements",fields=["layer"],basis="ТЗ",minimum=2)
    spec=dict(discipline="ГП",stage="РД",reason="Учебное задание",rules=[rule["id"]])
    prof=profiles.publish(*args,**spec)
    task=plan(*args,uid=prof["id"],title="Схема",owner="ПТО",reason="График",due="2020-01-01")
    run=profiles.apply(*args,uid=prof["id"],dataset=dataset)
    bound=dict(item=task["item"],expected=task["id"],reason="Протокол",uid=prof["id"],run=run["id"])
    plan(*args,**bound)
    with pytest.raises(ValueError):
        plan(*args,**bound)
    before=read(*args,at=task["at"])
    assert before["expected"][0]["status"]=="overdue"
    current=read(*args)
    assert current["expected"][0]["late"] and not current["expected"][0]["overdue"]
    assert current["expected"][0]["status"]=="failed"
    profiles.publish(*args,**spec,expected=prof["id"])
    assert read(*args)["expected"][0]["status"]=="stale"
    with patch.object(pub,"role",return_value="blocked"):
        assert not read(*args)["expected"]


def test_group_review_does_not_change_other_links(project):
    from uvyazka import cde
    ws,p,key=project
    before=read(ws,p)
    current,old=before["models"][:2]
    def pick(m):
        ds=m["dataset"]
        return dict(dataset=ds,object=links.choices(ws,p,dataset=ds)["items"][0]["object"])
    # The reference belongs to a different document.
    with cde.open_version(*project,current["version"]) as fixture:
        raw=b"".join(fixture["blocks"])
    with webdav() as (url,files):
        files["Reference.dxf"]=raw
        source=cde.access(ws,p,action="connect",name="Reference",kind="webdav",address=url)["source"]["id"]
        version=cde.access(ws,p,action="pull",source_id=source,paths=["Reference.dxf"])["results"][0]["version"]
        pub.read_model(ws,p,source,version)
        ref=pick(read(ws,p)["models"][0])
        entry=dict(left=ref,right=pick(old),version=current["version"],standard="СТО",edition="1",clause="7",reason="Проверка")
        for i in range(2):
            links.register(ws,p,title=f"Линия {i}",**entry)
        targets=read(ws,p)["links"]
        assert all(t["replacements"][0]["dataset"]==current["dataset"] for t in targets)
        options=links.suggest_group(ws,p,sources=[t["right"] for t in targets],dataset=current["dataset"])["options"]
        assert len(options)==2
        args=dict(expected=1,side="right",dataset=current["dataset"],version=current["version"],
                  object=options[0]["items"][0]["object"],reason="Новое основание")
        saved=links.review_change(ws,p,link=targets[0]["link"],decision="accept",**args)
        links.review_change(ws,p,link=targets[1]["link"],decision="defer",**args)
        with pytest.raises(ValueError):
            links.review_change(ws,p,link=targets[0]["link"],decision="accept",**args)
        assert sum(bool(t["replacements"]) for t in read(ws,p)["links"])==1
        past=read(ws,p,at=saved["at"])["links"]
        assert sum(t["revision"]==1 for t in past)==1
