"""Synthetic comparisons by version date, explicit recurrence and inventory checks."""
from copy import deepcopy
from datetime import date, timedelta

import pytest

from tools.lifecycle_demo import bi_demo
from uvyazka.lifecycle import Lifecycle
from uvyazka.lifecycle_bi import project_bi
from uvyazka.lifecycle_model import validate
from uvyazka.lifecycle_records import inventory
from uvyazka.lifecycle_trends import compare, repeats


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return bi_demo(tmp_path_factory.mktemp("period"))


def ago(days):
    return (date.today()-timedelta(days=days)).isoformat()


def test_version_and_protocol_cutoffs(demo):
    def read(**kw):
        return project_bi(demo,"example",plan_id="responses",limit=None,**kw)
    before = read(as_of=ago(1))
    assert before["plans"][0]["revision"] == 2 and before["plans"][0]["protocol"] is None
    diff = read(compare_to=ago(7))
    plan = diff["plans"][0]
    assert plan["revision"]==3 and plan["previous_revision"]==2
    assert plan["previous_counts"]==before["plans"][0]["counts"]
    assert plan["protocol"]=="Учебный протокол № 17" and plan["previous_protocol"] is None
    assert plan["decision"]["outcome"]=="return" and plan["previous_decision"] is None
    assert sum(plan["changes"].values()) == len(diff["items"])
    assert any(i["key"]=="spec-file" and i["change"]=="gone" and i["revision"]==2 for i in diff["items"])
    assert any(i["key"]=="passport-file" and i["change"]=="added" for i in diff["items"])
    assert read(compare_to=ago(7),metric="decision")["items"][0]["previous"]["reason"]=="В плане нет протокола"
    assert {i["change"] for i in read(compare_to=ago(8))["items"]}=={"unknown"}
    assert not read(as_of=ago(8))["plans"]
    for kw in [dict(as_of=ago(-1)),dict(compare_to=ago(1),as_of=ago(2)),dict(compare_to=ago(0)),
               dict(view="repeats",metric="review"),dict(as_of="nodate")]:
        with pytest.raises(ValueError):
            read(**kw)


def test_lost_evidence_and_duplicate_messages():
    old = dict(revision=1,rows={"a":{"kind":"work"}},assessment={"issues":[]})
    new = deepcopy(old)
    new["revision"]=2
    row=dict(metric="review",key="a",reason="Проверка")
    result=list(compare(old,new,[row,row],[row]))
    assert [r["change"] for r in result]==["kept","gone"]
    volume=dict(metric="volume",key="a",differences=[dict(pair="actual_contract")])
    assert next(compare(old,new,[volume],[]))["change"]=="unknown"
    del new["rows"]["a"]
    assert next(compare(old,new,[row],[]))["change"]=="unknown"


def test_recurrence_has_two_links_but_one_case(demo):
    items = project_bi(demo,"example",view="repeats")["items"]
    assert len(items)==1 and items[0]["problem"] is None
    assert {x["plan_id"] for x in items[0]["links"]}=={"claims","responses"}
    snaps={k:Lifecycle(demo,"example",k).read()["snapshot"] for k in ("claims","responses")}
    row=snaps["claims"]["rows"]["fault"]
    row["event_on"]="2026-04-15"
    assert next(repeats(snaps))["problem"]
    del row["incident_ref"]
    assert len(list(repeats(snaps)))==2
    assert sum(bool(x["problem"]) for x in repeats(snaps))==1


def test_inventory_profiles_and_validation(demo):
    snap = Lifecycle(demo,"example","responses").read(revision=2)["snapshot"]
    row = snap["rows"]["spec-file"]
    def states(**fields):
        return [i["status"] for i in inventory(dict(row,**fields))]
    assert states()==["match","different","match"]
    assert states(mark_type="in_text")==["na","different","match"]
    assert states(mark_type="bound_copy")==["match","na","match"]
    assert states(mark_type="nested_total")==["match","different","na"]
    assert states(mark_type="no_mark")==["na"]*3
    assert states(inventory_copies=None)==["match","different","missing"]
    for sheets in ("0","-1","1.5"):
        with pytest.raises(ValueError,match="целое"):
            validate(dict(row,mark_sheets=sheets))
