from datetime import datetime,timedelta
from unittest.mock import patch
import pytest

from tools.lifecycle_demo import assurance_demo
from tools.cde_demo import webdav,seed
from uvyazka import cde, cde_batch, cde_publish, cde_packages, lifecycle_handover as hand
from uvyazka.lifecycle import Lifecycle
from uvyazka.project_time import read,instant
from uvyazka.project_participants import ProjectParticipants


def test_time_and_successor(tmp_path):
    ws=assurance_demo(tmp_path)
    plan=Lifecycle(ws,"example","supply")
    s=plan.read()["snapshot"]
    def protocol(rev):
        plan.record_decision(revision=rev,stamp=plan.read()["report"]["stamp"],request_id="ret"+str(rev),actor="ГИП",
                             outcome="return",reason="Уточнение",protocol="П-"+str(rev))
    def next_plan(name,rev):
        plan.create_plan(plan_id=name,object_id="station",name="Испытания",stage="ПНР",point="TPR",owner="ПТО",
            cycle=dict(phase="Реализация",object_stage="Строительство",model_cycle="Пуск",
                       previous_plan="supply",previous_revision=rev))
    protocol(1)
    next_plan("next",1)
    send=dict(target_revision=0,owner="ГИП",actor="ПТО",due="2027-01-02",reason="Акт")
    items=plan.read()["handover"]["choices"]
    def post(c):
        return hand.record(plan,action="sent",revision=1,target="next",decision=c["decision"],item=c["item"],**send)
    first,second=map(post,items[:2])
    old=read(ws,"example",plan="supply")
    plan.save(title="Поправка",stage=s["stage"],point=s["point"],actor="ГИП",reason="Уточнение",
              expected_revision=1,request_id="next",records=[dict(s["rows"]["min"],minimum="0.62")])
    protocol(2)
    next_plan("another",2)
    c=plan.read()["handover"]["choices"][0]
    new=hand.record(plan,action="replace",revision=2,target="another",decision=c["decision"],item=c["item"],**first,**send)
    with pytest.raises(ValueError):
        hand.record(plan,action="retired",revision=2,actor="ПТО",reason="Отмена",**first)
    hand.record(plan,action="retired",revision=2,actor="ПТО",reason="Отмена",**second)
    d=read(ws,"example",plan="supply",compare=old["at"])
    assert d["base_revision"]==1 and d["revision"]==2
    assert {t["action"] for t in d["transfers"]}=={"sent","retired","replaced"}
    assert next(t for t in d["transfers"] if t["id"]==new["transfer"])["previous"]==first["transfer"]
    assert {"min","risk1","test"}<=set(d["affected"])
    assert d["trace"] and d["rules"]
    frozen=read(ws,"example",plan="supply",at=old["at"])
    assert all(frozen[k]==old[k] for k in ("nodes","plans","transfers","trace","packages"))
    assert read(ws,"example",plan="supply",other="volumes")["origin"]=="volumes"
    with pytest.raises(ValueError):
        read(ws,"example",plan="supply",other="main")
    assert not read(ws,"example",at="2000-01-01")["plans"]
    with pytest.raises(ValueError):
        instant("2026-04-03T10:00:00")


def test_recipient_change_and_time(tmp_path):
    ws=assurance_demo(tmp_path)
    users=ProjectParticipants(ws,"example")
    def save(name,**kw):
        return users.save("Выдача","organization",name,"Получатель",**kw)
    save("ПТО")
    save("Заказчик")
    with webdav() as (url,files):
        k=seed(ws,url,files)
        args=ws,"example",k
        pid=cde_packages.save(*args,title="Тест",recipient="ПТО",additional=["Заказчик"],
            lines=[dict(kind="main",code="А",name="Протокол",version=2)])["package"]
        def audit():
            return cde.inventory(*args)["packages"][0]["batch"]["audit"]
        a=audit()
        req=dict(batch=pid,expected=0,stamp=a["stamp"],bindings={i["name"]:i["current"]["id"] for i in a["items"]},reason="Реестр")
        with pytest.raises(ValueError):
            cde_batch.check_recipients(*args,**dict(req,bindings={}))
        cde_batch.check_recipients(*args,**req)
        assert audit()["state"]=="approved"
        issue=cde_packages.seal(*args,package=pid,revision=1,reason="Тест")["issue"]
        before=read(ws,"example")
        participant=a["items"][0]["current"]
        save("Новое имя",id=participant["id"],revision=participant["revision"])
        assert audit()["state"]=="changed"
        def publish():
            return cde.access(ws,"example",source_id=k,action="publish",issue=issue,recipient="ПТО",reason="Тест")
        with pytest.raises(ValueError,match="Реестр"):
            publish()
        a=audit()
        cde_batch.check_recipients(*args,**dict(req,stamp=a["stamp"],expected=a["expected"]))
        assert publish()["state"]=="published"
        assert read(ws,"example",at=before["at"])["packages"]==before["packages"]
        with patch.object(cde_publish,"role",return_value="blocked"):
            hidden=read(ws,"example")
            assert not hidden["files"] and not hidden["packages"]


def test_model_delivery(tmp_path):
    pytest.importorskip("ezdxf")
    from tools.cde_demo import engineering_demo,demo_snapshots
    from uvyazka.model_delivery import check
    ws=assurance_demo(tmp_path)
    with webdav() as (url,files):
        k=seed(ws,url,files)
        engineering_demo(ws,k,files)
        demo_snapshots(ws,k,files)
        d=read(ws,"example")
        model=d["models"][0]
        req=dict(dataset=model["dataset"],section="elements",minimum=1,fields=["native_id"],basis="Тест")
        with patch.object(cde_publish,"role",return_value="reader"),pytest.raises(ValueError):
            check(ws,"example",**req)
        one=check(ws,"example",**req)
        assert one["passed"] and one["total"]==model["counts"]["elements"]
        assert read(ws,"example",at=d["at"])["models"][0]["check"] is None
        with pytest.raises(ValueError):
            check(ws,"example",**req)
        two=check(ws,"example",**dict(req,expected=one["id"],fields=["properties.no_such_property"]))
        assert not two["passed"] and two["invalid"]==one["total"]
        assert read(ws,"example")["models"][0]["check"]["id"]==two["id"]
        assert read(ws,"example",at=one["at"])["models"][0]["check"]["passed"]

def test_trace_excludes_retired_links():
    from uvyazka.project_time import matrix
    req=dict(title="Требование",kind="requirement")
    work=dict(title="Работа",kind="work")
    before=dict(rows=dict(r=req,w=dict(**work,depends=["r"])))
    after=dict(rows=dict(r=req,w=work),assessment=dict(
        coverage={"r":{"checks":[],"implementations":[]}},stale={}))
    result=matrix(after,before)
    assert result["trace"][0]["chain"]==["r"]
    assert next(n for n in result["nodes"] if n["id"]=="w")["parents"]==["r"]
    assert result["affected"]==["w"]


def test_cut_boundaries(tmp_path):
    ws=assurance_demo(tmp_path)
    d=read(ws,"example")
    t=d["ticks"][0]["at"]
    first=read(ws,"example",at=t,compare=t)
    assert first["index"]==0 and first["changes"]==[]
    assert first["last_event"] and all(e["at"]==t for e in first["log"])
    assert read(ws,"example",at="2000-01-01")["index"]==-1
    with pytest.raises(ValueError,match="позже"):
        read(ws,"example",at="2000-01-01",compare=t)
