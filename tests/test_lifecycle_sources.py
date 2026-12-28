"""Synthetic IM cycles, defect assessments and conversations. No network or user mailboxes."""
from io import BytesIO

import pytest

from tools.lifecycle_demo import discussions
from uvyazka.lifecycle import Lifecycle
from uvyazka.lifecycle_sources import search_sources
from uvyazka.meeting_materials import MeetingMaterials
from uvyazka.meeting_work import MeetingWork, MeetingConflict
from uvyazka.project_registers import ProjectRegisters
from uvyazka.readers import iter_blocks


@pytest.fixture
def plan(tmp_path):
    return Lifecycle(discussions(tmp_path), "example", "recheck")


def save(plan, records):
    return plan.save(title="Test", stage=plan.plan["stage"], point="TPR", actor="Author",
                     reason="New evidence", expected_revision=1, request_id="second", records=records)


def test_separate_cycles_pin_the_previous_plan(plan):
    cycle = plan.read()["snapshot"]["cycle"]
    assert cycle["previous_plan"] == "reserve" and cycle["previous_revision"] == 2
    params = dict(plan_id="later", object_id="station", name="Supply", stage="Tests", point="TPKR", owner="QA")
    for bad in [dict(previous_plan="recheck",previous_revision=9), dict(previous_plan="main",previous_revision=1),
                dict(previous_plan="later",previous_revision=1), dict(previous_revision=1)]:
        with pytest.raises(ValueError):
            plan.create_plan(**params,cycle=dict(phase="Build", object_stage="Test",model_cycle="Repeat",**bad))
    data = dict(phase="Build",object_stage="Test",model_cycle="Repeat",previous_plan="recheck",previous_revision=1)
    first = plan.create_plan(**params, cycle=data)
    assert first == plan.create_plan(**params, cycle=data)
    save(plan, [])
    child = Lifecycle(plan.ws, plan.project, "later")
    assert child.read()["head"] == 0 and child.plan["cycle"] == data
    assert plan.read(1)["historical"]


def test_confirmed_defects_do_not_infer_group_severity(plan):
    snap = plan.read()["snapshot"]
    impact = snap["rows"]["impact"]
    defect = snap["rows"]["reserve"]
    for row in [dict(defect,confirmed=False),dict(defect,assessment=""),
                dict(impact, depends=["reserve"]),dict(impact,depends=["reserve","evidence"])]:
        with pytest.raises(ValueError):
            save(plan, [row])
    newer = impact.copy()
    newer.pop("severity")
    save(plan,[newer])
    data = plan.read()
    assert "severity" not in data["snapshot"]["rows"]["impact"]
    assert data["snapshot"]["pins"]["impact"]["assessed_by"] == "Author"
    assert data["report"]["status"] == "needs_attention" and not data["decisions"]


def test_register_anchors_are_verified_and_stale_sources_preserve_history(plan, tmp_path):
    ready = plan.read()
    items = ready["report"]["external"]["evidence"]["communications"]
    assert {s["channel"] for s in items} == {"Телемост","Teams","Outlook"}
    assert search_sources(plan.ws,"example","НАСОС","telemost")["items"][0]["start"] == "00:03:15,000"
    assert search_sources(plan.ws,"example","Координатор","teams")["items"][0]["speaker"] == "Координатор"
    assert search_sources(plan.ws,"example",limit=1)["next_offset"] == 1
    assert len(search_sources(plan.ws,"example",offset=1)["items"]) == 2
    card = ready["snapshot"]["rows"]["evidence"]
    for patch in [dict(block=0),dict(channel="fake"),dict(sha256="fake"),dict(row_id="different"),dict(offset=-1)]:
        with pytest.raises(ValueError):
            save(plan,[dict(card,communications=[dict(items[0]["anchor"],**patch)])])
    (tmp_path/"sources"/"teams.vtt").write_text("revised", encoding="utf-8")
    live = plan.read()["report"]
    assert {"evidence","reserve","impact"} <= live["stale"].keys()
    quotes = live["external"]["evidence"]["communications"]
    assert [s["channel"] for s in quotes if s.get("stale")] == ["Teams"]
    assert next(s for s in quotes if s.get("stale"))["excerpt"].startswith("Координатор")
    with pytest.raises(ValueError):
        save(plan, [card])
    save(plan, [])
    assert plan.read(1)["report"] == ready["report"]


def test_proposals_keep_quotes_and_verify_again_before_acceptance(plan,tmp_path):
    view = plan.read()
    meeting = MeetingWork(plan.ws,plan.project)
    actions = {i["id"]:a for i,a in zip(view["report"]["issues"],view["workflow"]["actions"])}
    for key in ("approval","reserve"):
        args = {k:actions[key][k] for k in ("task","reason","request_id","source")}
        assert meeting.propose(**args) == meeting.propose(**args)
    assert not meeting.view()["tasks"]
    meeting.decide(actions["approval"]["request_id"], "accepted")
    task = meeting.view()["tasks"][0]
    assert "Outlook" in task["sources"][0]["note"]
    record = ProjectRegisters(plan.ws,plan.project).record("meeting-actions",task["id"])
    assert record["related"][0]["register_id"] == "correspondence"
    (tmp_path/"sources"/"teams.vtt").write_text("changed",encoding="utf-8")
    with pytest.raises(MeetingConflict):
        meeting.decide(actions["reserve"]["request_id"],"accepted")
    assert len(meeting.view()["tasks"]) == 1


def test_teams_upload_and_quote_offsets(plan):
    materials = MeetingMaterials(plan.ws)
    raw = ("WEBVTT\n\nNOTE skip this\n\ncue-2\n00:01.100 --> 00:01.990 align:start\n"
           "<v Test>" + "x"*1300 + " Second phrase</v>\n").encode()
    ticket = materials.receive("example","captions.vtt",len(raw),BytesIO(raw),"Example",kind="Teams")
    assert ticket["index_status"] == "text_indexed"
    item, = search_sources(plan.ws,"example","second phrase","teams")["items"]
    assert item["start"]=="00:01.100" and item["anchor"]["offset"]>0
    save(plan,[dict(id="note",kind="communication",title="Supply",basis="Test",communications=[item["anchor"]])])
    assert plan.read()["report"]["external"]["note"]["communications"] == [item]
    for malformed in (b"WEBVTT",b"WEBVTT\n\nbad",b"WEBVTT\n\n00:02.000 --> 00:01.000\nTest"):
        with pytest.raises(ValueError):
            list(iter_blocks(BytesIO(malformed),".vtt"))


def test_telemost_archive_is_project_scoped(plan,tmp_path):
    meeting_id = "20260415-130000-000123"
    folder = tmp_path / "sources" / "telemost-mcp" / "Архив" / meeting_id
    folder.mkdir(parents=True)
    path = folder / "Субтитры.srt"
    path.write_text("1\n00:04:59,500 --> 00:05:01,000\nRepeat requested\n",encoding="utf-8")
    materials = MeetingMaterials(plan.ws)
    first = materials.telemost("example", meeting_id)
    assert materials.telemost("example", meeting_id)["reused"]
    found, = search_sources(plan.ws,"example","Repeat","telemost")["items"]
    assert found["anchor"]["doc_id"] == first["doc_id"] and found["start"] == "00:04:59,500"
    assert meeting_id in found["path"] and not found["date"]
    for bad in ("../"+meeting_id,"20260415-000000-999999"):
        with pytest.raises(ValueError):
            materials.telemost("example", bad)
