"""Report editions, comparable weekly counts and cross-plan evidence."""
from copy import deepcopy
from datetime import date, timedelta

import pytest

from tools.lifecycle_demo import reporting_demo
from uvyazka.lifecycle import Lifecycle
from uvyazka.lifecycle_bi import project_bi
from uvyazka.lifecycle_trends import compare, repeats
from uvyazka.project_reports import reports, save_report


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return reporting_demo(tmp_path_factory.mktemp("history"))


def test_weekly_fixed_scope_and_gaps(demo):
    def series(**kw):
        return project_bi(demo,"example",view="weekly",**kw)
    result = series()
    points = result["items"]
    assert points[0]["counts"] is None and points[0]["coverage"]==0
    assert points[1]["coverage"]==11 and points[-1]["coverage"]==12
    assert points[4]["counts"]==points[3]["counts"]
    assert not next(p for p in result["plans"] if p["id"]=="start-up")["included"]
    assert series(limit=1,offset=1)["items"]==points[1:2]
    single=series(plan_id="start-up")["items"]
    assert single[3]["counts"] is None and single[4]["counts"]["decision"]==1
    for weeks in (0,1,27,True):
        with pytest.raises(ValueError):
            series(weeks=weeks)


def test_comparison_rule_keeps_updated_numbers():
    snap=dict(revision=1,rows={"a":{"kind":"work"}},assessment={"issues":[]})
    a=dict(key="a",metric="review",rule="volume.claimed_actual",reason="Превышение 5")
    b=dict(a,reason="Отклонение 3")
    result=list(compare(snap,snap,[a],[b]))
    assert len(result)==1 and result[0]["change"]=="kept"


def test_external_measure_and_assessment(demo):
    record=project_bi(demo,"example",view="repeats")["items"][0]
    assert len(record["links"])==2 and not record["problem"]
    external=next(x for x in record["links"] if x["explicit"])
    assert external["after_review"] and external["decision"]["document"]["locator"]=="Строка 1"
    assert external["action_plan"]=="claims" and external["plan_id"]=="responses"
    plans={k:Lifecycle(demo,"example",k).read()["snapshot"] for k in ("responses","claims")}
    assert next(repeats({"responses":plans["responses"]}))["problem"]
    invalid=deepcopy(plans)
    invalid["responses"]["rows"]["fault"]["cause_code"]="another"
    assert next(repeats(invalid))["problem"]
    invalid=deepcopy(plans)
    invalid["claims"]["assessment"]["stale"]["prevent"]=["back"]
    assert next(repeats(invalid))["problem"]


def test_frozen_edition_and_retry(tmp_path):
    ws=reporting_demo(tmp_path)
    frozen=reports(ws,"example",1)
    plans={p["id"]:p for p in frozen["data"]["plans"]}
    assert plans["periods"]["works"][0]["earned"]=="4000"
    assert plans["volumes"]["works"][0]["delta"]["paid"]=="1000"
    assert plans["volumes"]["works"][0]["delta"]["actual"]=="0"
    assert frozen["data"]["project_name"]=="Учебная насосная"
    assert plans["supply"]["risks"]
    assert plans["responses"]["decision"]["protocol"]=="Учебный протокол № 17"
    ledger=Lifecycle(ws,"example","volumes")
    snap=ledger.read()["snapshot"]
    ledger.save(title="Другой акт",stage="Монтаж",point="TPR",actor="ПТО",reason="Тест",
                expected_revision=snap["revision"],request_id="later",records=[dict(snap["rows"]["pipe"],paid="0")])
    assert reports(ws,"example",1)==frozen
    params=dict(author="ПТО",title="На дату",recipient="Заказчик",distribution="Тест",request_id="edition-2",
                as_of=date.today().isoformat(),compare_to=(date.today()-timedelta(days=7)).isoformat(),plan_id="volumes")
    saved=save_report(ws,"example",**params)
    assert save_report(ws,"example",**params)==saved
    assert reports(ws,"example",2)["data"]["plans"][0]["works"][0]["paid"]=="0"
    assert reports(ws,"example",limit=1)["next_offset"]==1
    with pytest.raises(ValueError):
        save_report(ws,"example",**dict(params,title="Другая редакция"))
    with pytest.raises(ValueError):
        reports(ws,"example",3)
    with pytest.raises(ValueError):
        save_report(ws,"example",**dict(params,request_id="3",plan_id="foreign"))
