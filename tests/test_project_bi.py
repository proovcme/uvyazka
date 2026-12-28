"""One synthetic project, a versioned inbox, and saved plan analytics."""
from copy import deepcopy
import json

import pytest

from tools.lifecycle_demo import records_demo, scan
from uvyazka.core import connection
from uvyazka.lifecycle import Lifecycle
from uvyazka.lifecycle_bi import project_bi, _facts
from uvyazka.lifecycle_model import analyse, validate
from uvyazka.lifecycle_records import mail_files


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    ws = records_demo(tmp_path_factory.mktemp("records"))
    return ws, Lifecycle(ws,"example","responses").read()


@pytest.fixture
def rows(demo):
    return deepcopy(demo[1]["snapshot"]["rows"])


def report(rows):
    for row in rows.values():
        validate(row)
    pins = {k:dict(revision=1,links={x:1 for x in r.get("depends",[])}) for k,r in rows.items()}
    return analyse(rows,pins,{})


def test_metrics_paging_scope_and_snapshot(demo):
    ws, data = demo
    result = project_bi(ws,"example",limit=None)
    assert len(result["plans"]) == len({p["id"] for p in result["plans"]})
    assert sum(sum(p["counts"].values()) for p in result["plans"]) == len(result["items"]) == result["total"]
    assert {i["revision"] for i in result["items"] if i["plan_id"]=="responses"} == {2}
    assert project_bi(ws,"example",limit=1)["next_offset"] == 1
    assert project_bi(ws,"example",offset=1,limit=1)["items"] == result["items"][1:2]
    selected = project_bi(ws,"example",plan_id="volumes",metric="volume")
    assert len(selected["items"]) == 1
    row = selected["items"][0]
    assert (row["design"],row["contract"],row["actual"],row["claimed"]) == ("12","10","8","10")
    by_lines = project_bi(ws,"example",plan_id="periods",metric="volume")["items"][0]
    assert by_lines["actual"] is not None and by_lines["claimed"] is not None
    with pytest.raises(ValueError):
        project_bi(ws,"example",metric="other")
    with pytest.raises(ValueError):
        project_bi(ws,"example",plan_id="foreign")


def test_only_overdue_and_missing_evidence(demo):
    snap = demo[1]["snapshot"]
    def overdue(day):
        return {r["key"] for r in _facts(snap,None,day) if r["metric"]=="deadline"}
    assert "resolve" not in overdue("2026-03-12")
    assert "resolve" in overdue("2026-03-13")
    assert "letter" not in overdue("2026-03-13")


def test_attachment_outcomes(demo, rows):
    ws, data = demo
    checks = data["report"]["supply"]["aftercare"]["attachments"]
    assert checks["spec-file"]["status"] == "match"
    assert checks["missing-file"]["status"] == "missing"
    row = rows["spec-file"]
    with connection(ws.db_path("example")) as db:
        db.execute("begin")
        def status():
            return mail_files(ws,"example",db,rows,row)["status"]
        row["document"] = rows["resolve"]["document"]
        assert status()=="different"
        del row["document"]
        assert status()=="unverified"
        cond = " where register_id='correspondence' and row_id='letter'"
        refs = json.loads(db.execute("select sources from project_register_rows"+cond).fetchone()[0])
        def saved(items):
            db.execute("update project_register_rows set sources=?"+cond,(json.dumps(items),))
        saved([*refs, refs[-1]])
        assert status()=="duplicate"
        saved([refs[0],dict(refs[-1],outlook_reference="another")])
        assert status()=="missing"
        saved(refs)
        db.execute("update documents set index_status='unsupported' where relative_path='spec.txt'")
        assert status()=="unread"
        db.rollback()


def test_control_is_separate_from_completion(rows):
    def control():
        return report(rows)["supply"]["aftercare"]["instructions"]["resolve"]
    assert control()["status"]=="controlled" and control()["completed"] is None
    rows["done"] = dict(rows["control"], id="done",instruction_step="fulfil",event_on="2026-03-14")
    assert control()["status"] == "done"
    assert any("позже срока" in i["message"] and i["id"]=="resolve" for i in report(rows)["issues"])
    del rows["done"]["document"]
    assert control()["status"]=="recheck"
    rows["done"]["event_on"]="2026-03-08"
    with pytest.raises(ValueError,match="раньше"):
        report(rows)


def test_filing_does_not_close_or_survive_reopening(rows):
    rows["file"] = dict(id="file",kind="filing",title="В дело",basis="Учебная отметка",owner="Архивариус",
                        file_index="01-12",file_year="2026",position_title="Делопроизводитель",
                        event_on="2026-03-14",depends=["letter","decline"],document=rows["control"]["document"])
    with pytest.raises(ValueError,match="закрытии"):
        report(rows)
    previous = "decline"
    for idx, step in enumerate(["reply_sent","accept","implement","close_case","reopen_case"],10):
        key="event"+str(idx)
        event=dict(rows["reply_sent"], id=key,response_step=step,depends=["letter",previous],event_on=f"2026-03-{idx}")
        if step!="reply_sent":
            event.pop("reply_to_on")
            event.pop("reply_to_no")
        rows[key] = event
        previous = key
    rows["event14"]["next_step"]="Новая проверка"
    rows["file"]["depends"]=["letter","event13"]
    def current():
        return report(rows)["supply"]["aftercare"]["filings"]["file"]["current"]
    assert not current()
    del rows["event14"]
    assert current()
    del rows["file"]["document"]
    assert not current()
    rows["file"]["file_year"]="26"
    with pytest.raises(ValueError,match="год"):
        report(rows)


def test_changed_attachment_vs_saved_bi(tmp_path):
    ws = records_demo(tmp_path)
    saved = project_bi(ws,"example",plan_id="responses")
    (tmp_path/"sources"/"spec.txt").write_text("Другая редакция",encoding="utf-8")
    scan(ws,"example")
    live = Lifecycle(ws,"example","responses").read()["report"]
    assert "spec-file" in live["stale"]
    assert live["supply"]["aftercare"]["attachments"]["spec-file"]["status"] == "changed"
    assert project_bi(ws,"example",plan_id="responses")["items"] == saved["items"]


def test_filing_conflict_keeps_both_locations(rows):
    assert report(rows)["supply"]["aftercare"]["filings"]["file-passport"]["current"]
    rows["second"] = dict(rows["file-passport"], id="second", file_index="01-13")
    locations = report(rows)["supply"]["aftercare"]["filings"]
    assert set(locations) == {"file-passport","second"}
    assert not any(item["current"] for item in locations.values())
