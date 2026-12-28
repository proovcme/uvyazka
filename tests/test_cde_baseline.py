from datetime import date
from unittest.mock import patch

import pytest

from tools.cde_demo import webdav,seed
from tools.lifecycle_demo import assurance_demo,demo_baseline
from uvyazka import cde, cde_baseline as baseline, cde_publish as pub
from uvyazka.lifecycle import Lifecycle


def test_baseline_lifecycle(tmp_path):
    ws=assurance_demo(tmp_path)
    plan=Lifecycle(ws,"example","supply")
    s=plan.read()["snapshot"]
    plan.record_decision(revision=1,stamp=s["assessment"]["stamp"],request_id="ret",actor="ГИП",
                         outcome="return",reason="Уточнение",protocol="П-3")
    with webdav() as (url,files):
        key=seed(ws,url,files)
        args=ws,"example",key
        package,issue,b=demo_baseline(ws,key,files)
        assert b["approved"] and b["status"]=="changed"
        assert {c["kind"] for c in b["changes"]}=={"source","decision"}
        assert plan.read()["deliveries"]==[dict(package=package["package"],source_id=key,revision=1)]
        with patch.object(pub,"role",return_value="blocked"):
            assert not plan.read()["deliveries"]
        def current():
            return cde.inventory(*args)["packages"][0]["baseline"]
        def act(b,action,**kw):
            return cde.access(ws,"example",source_id=key,action="baseline",fields=dict(package=package["package"],
                  expected=b["expected"],stamp=b["current"],reason="Протокол контроля",action=action,**kw))
        with pytest.raises(ValueError):
            act(b,"approve")
        with patch.object(pub,"role",return_value="editor"),pytest.raises(ValueError):
            act(b,"verify")
        with pytest.raises(ValueError):
            act(b,"mitigated",risk="risk1")
        act(b,"monitor",risk="risk1",owner="ПТО",due=date.today().isoformat())
        with pytest.raises(ValueError):
            act(b,"verify")
        act(current(),"mitigated",risk="risk1")
        assert current()["risks"][0]["state"]=="evaluate"
        evaluation=dict(likelihood="medium",impact="low",observed="Отклонение 0,02",effect="partial",acceptable=False)
        with pytest.raises(ValueError):
            act(current(),"evaluate",risk="risk1",evaluation=dict(evaluation,acceptable="false"))
        act(current(),"evaluate",risk="risk1",evaluation=evaluation)
        assert current()["risks"][0]["state"]=="rework"
        with pytest.raises(ValueError):
            act(current(),"evaluate",risk="risk1",evaluation=evaluation)
        act(current(),"monitor",risk="risk1",owner="ПТО",due=date.today().isoformat())
        act(current(),"mitigated",risk="risk1")
        act(current(),"evaluate",risk="risk1",evaluation=dict(evaluation,acceptable=True,effect="effective"))
        assert current()["risks"][0]["state"]=="accepted"
        from datetime import timedelta
        due=(date.today()+timedelta(days=5)).isoformat()
        act(current(),"watch",risk="risk1",due=due,measurement=dict(unit="мм",limit="max",threshold="0,05"))
        with pytest.raises(ValueError):
            act(current(),"observe",risk="risk1",due=due,measurement=dict(value="NaN"))
        for value in ("0","0,05","0.06"):
            act(current(),"observe",risk="risk1",due=due,measurement=dict(value=value))
        risk=current()["risks"][0]
        assert risk["state"]=="breach" and [v["breach"] for v in risk["readings"]]==[False,False,True]
        with pytest.raises(ValueError):
            act(current(),"observe",risk="risk1",due=due,measurement=dict(value="1"))
        act(current(),"verify")
        verified=current()
        assert verified["status"]=="verified"
        plan.save(title="Новые данные",stage=s["stage"],point=s["point"],actor="ГИП",reason="Проверка",
                  expected_revision=1,request_id="next",records=[dict(s["rows"]["min"],minimum="0.62")])
        after=current()
        assert after["status"]=="changed" and after["configuration"]==b["configuration"]
        assert not after["risks"][0]["done"] and after["risks"][0]["state"]=="stale"
        assert not after["risks"][0]["evaluation"]
        assert {"min","test","risk1"}<={r.get("item") for r in after["changes"]}
        with pytest.raises(ValueError):
            act(verified,"revise")
        act(after,"revise")
        assert current()["status"]=="revise"


def test_delta():
    old=[dict(code=k,version=1) for k in "ABC"]
    new=[old[0],dict(code="B",version=2),dict(code="D",version=3)]
    assert [r["state"] for r in baseline.line_delta(old,new)]==["changed","removed","added"]


def test_stage_transfer(tmp_path):
    from uvyazka.lifecycle_handover import record
    ws=assurance_demo(tmp_path)
    src=Lifecycle(ws,"example","supply")
    s=src.read()["snapshot"]
    src.record_decision(revision=1,stamp=s["assessment"]["stamp"],request_id="ret",actor="ГИП",
                        outcome="return",reason="Уточнение",protocol="П-3")
    src.create_plan(plan_id="next",object_id="station",name="Испытания",stage="ПНР",point="TPR",owner="ПТО",
        cycle=dict(phase="Реализация",object_stage="Строительство",model_cycle="Пуск",
                   previous_plan="supply",previous_revision=1))
    dst=Lifecycle(ws,"example","next")
    c=src.read()["handover"]["choices"][0]
    req=dict(action="sent",revision=1,target="next",target_revision=0,decision=c["decision"],item=c["item"],
             owner="ГИП",actor="Снабжение",due="2025-01-02",reason="Основание")
    for bad in (dict(target="main"),dict(item="risk:other"),dict(target_revision=1),dict(decision=0)):
        with pytest.raises(ValueError):
            record(src,**dict(req,**bad))
    first=record(src,**req)
    with pytest.raises(ValueError):
        record(src,**req)
    receipt=dict(revision=0,actor="Начальник участка",reason="Акт")
    with pytest.raises(ValueError):
        record(src,action="accepted",**dict(receipt,revision=1),**first)
    with pytest.raises(ValueError):
        record(dst,action="completed",**receipt,**first)
    record(dst,action="returned",**receipt,**first)
    second=record(src,**req)
    received=record(dst,action="accepted",**receipt,**second)
    with pytest.raises(ValueError):
        record(dst,action="completed",**receipt,**second)
    assert src.read()["handover"]["history"][0]["overdue"]
    record(dst,action="completed",**receipt,**received)
    t=next(t for t in dst.read()["handover"]["history"] if t["id"]==second["transfer"])
    assert t["status"]=="completed" and not t["overdue"] and t["protocol"]=="П-3"
    assert [e["action"] for e in t["events"]]==["sent","accepted","completed"]
    src.save(title="Поправка",stage=s["stage"],point=s["point"],actor="ГИП",reason="Проверка",
             expected_revision=1,request_id="next",records=[dict(s["rows"]["min"],minimum="0.62")])
    assert next(t for t in dst.read()["handover"]["history"] if t["id"]==second["transfer"])["status"]=="stale"
