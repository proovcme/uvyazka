"""Fictitious warehouse, partial nonconformities and repeat inspection."""
from copy import deepcopy

import pytest

from tools.lifecycle_demo import incoming_demo, scan
from uvyazka.lifecycle import Lifecycle, recent_plans
from uvyazka.lifecycle_holds import stock_at
from uvyazka.lifecycle_model import analyse, validate


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    ws = incoming_demo(tmp_path_factory.mktemp("receiving"))
    return ws, Lifecycle(ws,"example","incoming").read()["snapshot"]["rows"]


@pytest.fixture
def rows(demo):
    return deepcopy(demo[1])


def run(rows):
    for row in rows.values():
        validate(row)
    pins = {k:dict(revision=1,links={x:1 for x in r.get("depends",[])}) for k,r in rows.items()}
    return analyse(rows,pins,{})


def extra(rows, key, measure, depends=(), **kw):
    rows[key] = dict(rows["prohibit"],id=key,measure=measure,depends=["hold",*depends],
                     event_on="2026-04-12",sequence=str(len(rows)),**kw)


def batch(rows):
    return run(rows)["supply"]["batches"]["b21"]


def test_separated_and_returned_never_counted_twice(rows):
    s = run(rows)["supply"]
    assert s["specs"]["spec"]["received"] == "20"
    assert s["specs"]["spec"]["retained"] == "19"
    assert s["specs"]["spec"]["remaining_after_returns"] == "5"
    assert s["purchases"]["lot3"]["remaining_after_returns"] == "5"
    b = s["batches"]["b21"]
    assert (b["isolated"],b["balances"],b["issued"]) == ("2",{"Склад № 1":"6"},"0")
    assert b["cases"]["hold"]["state"] == "verified"
    back = s["batches"]["b23"]
    assert (back["sent_back"],back["balances"],back["isolated"]) == ("1",{"Склад № 1":"3"},"0")
    assert len(back["cases"]["back"]["missing"]) == 4


def test_balance_at_close_of_day(demo):
    latest = recent_plans(demo[0],"example")["items"]
    assert len(latest) == 3 and latest[0]["plan_id"] == "incoming"
    assert latest[0]["tab"] == "supply" and latest[0]["issues"] == 4
    def at(day):
        return stock_at(demo[0],"example","incoming",1,day)["batches"]
    assert not at("2026-04-03")["b21"]["arrived"]
    assert at("2026-04-03")["b21"]["balances"] is None
    assert at("2026-04-07")["b21"]["isolated"] == "0"
    assert at("2026-04-08")["b21"]["isolated"] == "2"
    assert at("2026-04-08")["b24"]["issued"] == "2"
    with pytest.raises(ValueError):
        at("2026-02-31")


@pytest.mark.parametrize("change",["no_proof","no_decider","wrong_conclusion","no_link","unverified_fix"])
def test_failed_release_keeps_quantity_isolated(rows,change):
    extra(rows,"ok","restore",["prohibit","retest"])
    if change == "no_proof":
        del rows["ok"]["document"]
    if change == "no_decider":
        del rows["ok"]["reviewer"]
    if change == "wrong_conclusion":
        rows["retest"]["finding"] = "nonconforming"
    if change == "no_link":
        rows["ok"]["depends"].remove("retest")
    if change == "unverified_fix":
        del rows["correction"]["document"]
    assert batch(rows)["isolated"] == "2"


def test_repair_restarts_verification_and_cannot_reuse_old_report(rows):
    extra(rows,"fix2","correction")
    extra(rows,"ok","restore",["prohibit","retest"])
    b = batch(rows)
    assert b["isolated"] == "2"
    assert b["cases"]["hold"]["state"] == "corrected"


def test_return_supplier_and_double_count(rows):
    extra(rows,"ship","supplier_return")
    b = batch(rows)
    assert (b["isolated"],b["sent_back"],b["balances"]["Склад № 1"]) == ("0","2","6")
    extra(rows,"again","supplier_return")
    with pytest.raises(ValueError,match="уже возвращено"):
        run(rows)


def test_overdraw_reaches_work(rows):
    rows["issue"].update(depends=["b21","release21"],quantity="7",sequence="2",event_on="2026-04-12")
    rows["work"] = dict(id="work",title="Монтаж",kind="work",basis="Пример",depends=["issue"])
    report = run(rows)
    assert report["supply"]["batches"]["b21"]["balances"]["Склад № 1"] == "-1"
    assert any("Недостаточный" in i["message"] and i["id"]=="issue" for i in report["issues"])
    assert any("выдачу" in i["message"] and i["id"]=="work" for i in report["issues"])


def test_unknown_is_not_zero(rows):
    rows["hold"]["unit"] = "кг"
    b = batch(rows)
    assert b["balances"] is None and b["isolated"] is None
    assert run(rows)["supply"]["specs"]["spec"]["retained"] is None


def test_foreign_case_and_reordered_action(rows):
    rows["retest"]["depends"] = ["back","correction"]
    with pytest.raises(ValueError,match="другому несоответствию"):
        run(rows)
    rows["retest"].update(depends=["hold","correction"],event_on="2026-04-09")
    with pytest.raises(ValueError,match="следовать"):
        run(rows)


def test_preventive_actions_are_independent(rows):
    extra(rows,"why","cause")
    extra(rows,"plan","prevention",["why"])
    extra(rows,"ok","restore",["prohibit","retest"])
    assert batch(rows)["cases"]["hold"]["recheck"]
    extra(rows,"effect","effectiveness",["plan"])
    assert not batch(rows)["cases"]["hold"]["recheck"]


def test_frozen_views_and_changed_record(tmp_path):
    ws = incoming_demo(tmp_path)
    ledger = Lifecycle(ws,"example","incoming")
    rows = ledger.read()["snapshot"]["rows"]
    extra(rows,"ok","restore",["prohibit","retest"])
    ledger.save(title="Решение",stage="Комплектация",point="TPR",actor="ГИП",reason="Решение о возврате",
                expected_revision=1,request_id="allow",records=[rows["ok"]])
    def at(v,d):
        return stock_at(ws,"example","incoming",v,d)["batches"]["b21"]
    assert at(1,"2026-04-13")["isolated"] == "2"
    assert at(2,"2026-04-11")["isolated"] == "2"
    assert at(2,"2026-04-12")["balances"] == {"Склад № 1":"8"}
    (tmp_path/"sources"/"retest.txt").write_text("New inspection",encoding="utf-8")
    scan(ws,"example")
    b = at(2,"2026-04-13")
    assert b["isolated"] == "2" and "ok" in b["stale"]
