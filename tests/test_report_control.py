from datetime import date,timedelta
from unittest.mock import patch
from datetime import datetime,timezone

import pytest

from tools.lifecycle_demo import control_demo
from uvyazka.project_reports import reports,save_report
from uvyazka.report_control import report_control,record_action,dates


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return control_demo(tmp_path_factory.mktemp("board"))


def day(n):
    return (date.today()+timedelta(days=n)).isoformat()


def act(ws,token,action,**fields):
    return record_action(ws,"example",actor="Тест",request_id=token,action=action,fields=fields)


def test_calendar_and_delivery(demo):
    assert list(dates(date(2024,1,31),"monthly",date(2024,3,31)))==["2024-01-31","2024-02-29","2024-03-31"]
    data=report_control(demo,"example")
    assert {"prepared","overdue","delivered","upcoming"}<={r["status"] for r in data["calendar"]}
    with pytest.raises(ValueError):
        act(demo,"wrong","attach",schedule=1,due=day(7),edition=3)
    with pytest.raises(ValueError):
        act(demo,"wrong","attach",schedule=7,due=day(-2),edition=3)
    fields=dict(schedule=1,due=day(0),sent_on=day(0),evidence="Акт № 5")
    entry=act(demo,"confirmed","delivered",**fields)
    assert act(demo,"confirmed","delivered",**fields)==entry
    with pytest.raises(ValueError):
        act(demo,"repeat","delivered",**fields)
    assert next(x for x in report_control(demo,"example")["calendar"] if x["due"]==day(0))["delivery"]["evidence"]=="Акт № 5"


def test_resolution_pins_protocol_and_edition(demo):
    data=report_control(demo,"example")
    request=data["requests"][0]
    with pytest.raises(ValueError):
        act(demo,"bad","request",title="Вопрос",owner="ПТО",edition=3,line=1000000,due=day(1))
    with pytest.raises(ValueError):
        act(demo,"bad","resolve",request=request["id"],decision=next(p["id"] for p in data["protocols"]
            if p["plan_id"]!="responses"),note="Нет")
    protocol=next(p for p in data["protocols"] if p["plan_id"]=="responses")
    act(demo,"linked","resolve",request=request["id"],decision=protocol["id"],note="На доработку")
    after=report_control(demo,"example")["requests"][0]
    assert after["resolution"]["protocol"]["outcome"]=="return"
    assert after["source"]==request["source"]
    assert reports(demo,"example",3)["data"]["items"][request["line"]-1]["key"]==after["source"]["key"]


def test_forecast_missing_and_changed_basis(demo):
    points=report_control(demo,"example")["forecasts"]
    assert points[0]["status"]=="pending" and points[1]["delta"]==11
    def issue(n,recipient,assumptions,target=None):
        with patch("uvyazka.project_reports.now",return_value=(datetime.now(timezone.utc)+timedelta(days=n)).isoformat()):
            return save_report(demo,"example",request_id="test"+recipient+str(n),author="Олег",recipient=recipient,
                               title="Срез",as_of=day(n),compare_to=day(n-1),distribution="Тест",
                               assumptions=assumptions,target=target)
    goal=dict(metric="deadline",date=day(-1),value=0)
    issue(-2,"Б","А",goal)
    issue(-2,"В","А",goal)
    issue(-1,"Б","Б")
    with pytest.raises(ValueError):
        issue(0,"Г","А",goal)
    cases=report_control(demo,"example")["forecasts"][:2]
    assert {c["status"] for c in cases}=={"missing","basis"} and all(c["delta"] is None for c in cases)
