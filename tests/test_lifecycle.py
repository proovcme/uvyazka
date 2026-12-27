"""Cross-module lifecycle checks on isolated synthetic project stores."""
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from uvyazka.core import Workspace
from uvyazka.engineering_work import EngineeringWork
from uvyazka.ingest import scan
from uvyazka.lifecycle import Lifecycle, search_lessons
from uvyazka.lifecycle_model import intersections, work_balance
from uvyazka.meeting_work import MeetingWork
from uvyazka.project_registers import ProjectRegisters


@pytest.fixture
def folder():
    with TemporaryDirectory() as root:
        yield Path(root)


@pytest.fixture
def ledger(folder):
    ws = Workspace(folder / "home")
    source = folder / "input"
    source.mkdir()
    (source / "source.txt").write_text("Synthetic pump test", encoding="utf-8")
    ws.create_project("p", "Synthetic", source)
    ws.create_project("other", "Other", source)
    scan(ws, "p")
    service = Lifecycle(ws, "p")
    doc = ws.find_documents("p")["documents"][0]
    anchor = {k: doc[k] for k in ("doc_id", "sha256")}
    for task in ("v", "a"):
        service.work.create(task, task, "One condition", [dict(id="pump", title=task, sources=[anchor])],
                            "start-" + task)
        service.work.conclude(task, "pump", "match", "Test", 1, "end-" + task)
    return service


def card(key, kind, *deps, **kw):
    return dict(id=key, kind=kind, title=key, basis="Synthetic", owner="Engineer", depends=list(deps), **kw)


def sample():
    return [card("req", "requirement", method="spec", criterion="one"),
            card("pump", "equipment", "req"), card("v", "check", "pump", role="verification", task_id="v"),
            card("a", "check", "pump", role="validation", task_id="a")]


def save(service, records, revision=0, **options):
    args = dict(title="Snapshot", stage="Design", point="TPKR", actor="Tester", reason="Synthetic update",
                expected_revision=revision, request_id=f"request-{revision}", records=records)
    return service.save(**(args | options))


def test_history_trace_and_change_propagation(ledger):
    assert save(ledger, sample()) == save(ledger, sample())
    snap = ledger.read(focus="pump")
    assert snap["trace"]["upstream"]["req"] == ["pump", "req"]
    assert snap["report"]["status"] == "ready_for_consideration"
    assert not snap["report"]["accepted"]
    with pytest.raises(ValueError):
        save(ledger, [], request_id="other")
    with pytest.raises(ValueError):
        save(ledger, [])
    save(ledger, [dict(sample()[0], criterion="two")], 1)
    result = ledger.read(compare_to=1)
    assert result["comparison"]["changes"][0]["fields"]["criterion"]["before"] == "one"
    assert result["comparison"]["affected"]["v"] == ["req", "pump", "v"]
    assert result["report"]["stale"]["a"] == ["req", "pump", "a"]
    assert ledger.read(1)["report"]["status"] == "ready_for_consideration"
    assert ledger.read(1)["historical"]
    save(ledger, sample()[1:], 2)
    assert ledger.read()["report"]["status"] == "needs_attention"
    for task in ("v", "a"):
        ledger.work.conclude(task, "pump", "match", "Rechecked", 2, "repeat-" + task)
    save(ledger, sample()[2:], 3)
    assert ledger.read()["report"]["status"] == "ready_for_consideration"


def test_reject_broken_graph_invalid_financial_and_duplicate_tasks(ledger):
    for rows in ([card("a","need","b"),card("b","need","a")], [card("a","need","b")],
                 [card("a","work", quantity="NaN",unit="m")], [card("a","work", actual="0")],
                 [card("a","zone", box=[0]*6,frame="local")], [card("a","work", start="2026-02-29")],
                 [card("a","need"),card("a","work")], sample()+[card("b","check",role="validation",task_id="v")]):
        with pytest.raises(ValueError):
            save(ledger, rows)
    assert ledger.read()["head"] == 0
    save(ledger, sample())
    with pytest.raises(ValueError):
        save(ledger, [], 1, remove=["req"])
    assert ledger.read()["head"] == 1
    other = Lifecycle(ledger.ws, "other")
    with pytest.raises(ValueError):
        save(other, sample())
    assert other.read()["head"] == 0


def test_decision_is_pinned_and_invalidated_by_source_bytes(ledger, folder):
    save(ledger, sample())
    report = ledger.read()["report"]
    args = dict(revision=1, stamp=report["stamp"], request_id="decision", actor="Person", outcome="proceed",
                reason="Test", protocol="Document 1")
    with pytest.raises(ValueError):
        ledger.record_decision(**args)
    args["risks"] = "Risk review 1"
    with pytest.raises(ValueError, match="дополните протокол"):
        ledger.record_decision(**args)
    from uvyazka.project_participants import ProjectParticipants
    person = ProjectParticipants(ledger.ws, "p").save("Project", "person", "Person", "Reviewer")
    doc = ledger.ws.find_documents("p")["documents"][0]
    ref = dict(doc_id=doc["doc_id"],sha256=doc["sha256"],edition="1",locator="Section 1")
    args["details"] = dict(result="Test", model_state="Checked", decided_on="2026-03-01",
                           participant=dict(id=person["id"],revision=1),document=ref,
                           authority=dict(ref,locator="Section 2"),verified_by="Secretary",
                           options=[dict(name="Build",selected=True)])
    assert ledger.record_decision(**args) == ledger.record_decision(**args)
    assert ledger.read()["workflow"]["step"] == "recorded"
    (folder / "input" / "source.txt").write_text("Synthetic pump edit", encoding="utf-8")
    current = ledger.read()
    assert current["decisions"][0]["needs_review"]
    assert current["workflow"]["step"] == "resolve"
    assert current["snapshot"]["assessment"]["status"] == "ready_for_consideration"
    assert current["report"]["status"] == "needs_attention"
    with pytest.raises(ValueError):
        ledger.record_decision(**(args | dict(request_id="again")))


def test_draft_requires_review_and_does_not_close_condition(ledger):
    save(ledger, [card("x","requirement")])
    data = ledger.read()
    draft = data["workflow"]["actions"][0]
    meeting = MeetingWork(ledger.ws, "p")
    args = {k: draft[k] for k in ("task","reason","request_id")}
    assert meeting.propose(**args, origin="human") == meeting.propose(**args, origin="human")
    assert not meeting.view()["tasks"]
    assert ledger.read()["workflow"]["actions"][0]["state"] == "pending"
    args = dict(revision=1, stamp=data["report"]["stamp"], request_id="d", actor="Reviewer", reason="Missing",
                protocol="Doc 1", risks="Incomplete")
    with pytest.raises(ValueError):
        ledger.record_decision(**args, outcome="proceed")
    ledger.record_decision(**args, outcome="return")
    assert ledger.read()["workflow"]["step"] == "returned"


def test_register_revision_and_calculation(ledger):
    reg = ProjectRegisters(ledger.ws, "p")
    fields = [dict(id="finish",label="Finish")]
    reg.save("plan","Plan",fields,[dict(id="01",cells=["2026-12-01"])])
    work = EngineeringWork(ledger.ws, "p")
    args = dict(calculation_id="load", title="Load", method="electrical_current",
                inputs=dict(input_power=dict(value="12",unit="kW"),voltage=dict(value="400",unit="V"),
                            power_factor=dict(value="0.8",unit="1"),phases=3),
                basis="Test",sources=[],assumptions=["Synthetic"])
    work.run(**args,request_id="load1")
    save(ledger,[card("c","calculation",calculation_id="load"),card("d","contract"),
                 card("w","work","c","d",register=dict(register_id="plan",row_id="01"),
                      quantity="2",actual="1.25",rate="10",paid="11",currency="RUB",unit="m")])
    assert ledger.read()["snapshot"]["rows"]["w"]["finish"] == "2026-12-01"
    rep=ledger.read()["report"]
    assert rep["balances"]["w"] == dict(budget="20",earned="12.50",balance="1.50")
    assert rep["external"]["w"]["schedule"]["finish"] == "2026-12-01"
    assert rep["metrics"]["contracts"]["count"] == 1
    work.run(**args,request_id="load2",expected_revision=1,reason="New evidence")
    assert ledger.read()["report"]["stale"]["w"] == ["c","w"]
    reg.save("plan","Plan",fields,[dict(id="01",cells=["2026-12-03"])],expected_revision=1)
    assert ledger.read()["report"]["external"]["w"]["stale"]
    assert work_balance(dict(actual="0",rate="8")) == dict(budget=None,earned="0",balance=None)


def test_time_and_frame_aware_zones():
    items = {"w": card("w","work", start="2026-01-02", box=[0,0,0,1,1,1],frame="local"),
             "z": card("z","zone", finish="2026-01-04", box=[0,0,0,3,2,1],frame="local")}
    assert len(list(intersections(items, "2026-01-03"))) == 1
    assert not list(intersections(items,"2026-01-05"))
    items["z"]["box"][0] = 1
    assert not list(intersections(items))
    items["z"]["frame"]="other"
    assert list(intersections(items))[0][-1] == "Разные системы координат"


def test_spatial_model_supplies_exact_envelope(ledger):
    from uvyazka.construction.planning import Planning
    model = Planning(ledger.ws).save_model("p", "Synthetic", [
        dict(id="pump", bbox_min_m=[1, 1, 1], bbox_max_m=[3, 4, 5], geometry_basis="Teaching example")
    ], "synthetic", assumptions=["Teaching example"])
    row = card("pump", "equipment", frame="site", model_id=model["model_id"], element_id="pump")
    save(ledger, [row, card("boundary", "zone", frame="site", box=[2,2,2,6,6,6])])
    assert "box" not in row
    assert ledger.read()["snapshot"]["rows"]["pump"]["box"] == [1,1,1,3,4,5]
    assert len(ledger.read()["report"]["intersections"]) == 1
    with pytest.raises(ValueError):
        save(ledger, [dict(row, box=[0,0,0,2,2,2])], 1)
    with pytest.raises(ValueError):
        save(Lifecycle(ledger.ws, "other"), [row])


def test_lessons_are_opt_in_and_current(ledger):
    save(ledger,[card("shared","lesson",share=True),card("private","lesson")])
    assert not search_lessons(ledger.ws,["other"],"synthetic")["items"]
    found=search_lessons(ledger.ws,["p","other"],"synthetic")["items"]
    assert len(found)==1 and found[0]["id"]=="shared"
    assert "owner" not in found[0]
    save(ledger,[card("shared","lesson",share=False)],1)
    assert not search_lessons(ledger.ws,["p"],"synthetic")["items"]


def test_process_waits_for_evidence_without_promoting_unknowns(ledger):
    rows = sample() + [
        card("gate1", "step", "v", "a", rule="tests"),
        card("gate2", "step", "gate1", "req", rule="evidence"),
        card("gate3", "step", "gate2", "work", rule="reconcile"),
        card("work", "work", "pump", "contract", finish="2026-03-01"),
        card("contract", "contract"),
    ]
    save(ledger, rows)
    steps = ledger.read()["report"]["steps"]
    assert [s["state"] for s in steps] == ["passed", "blocked", "waiting"]
    assert steps[-1]["waiting_for"] == ["gate2"]
    assert ledger.read()["workflow"]["step"] == "resolve"
