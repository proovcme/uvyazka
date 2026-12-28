"""Plan isolation, upgrades and selective equipment evidence on synthetic project files."""
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf
import pytest

from tools.lifecycle_demo import example
from uvyazka.core import connection
from uvyazka.equipment_kit import EquipmentKit
from uvyazka.ingest import scan
from uvyazka.lifecycle import Lifecycle, search_lessons
from uvyazka.project_registers import ProjectRegisters


@pytest.fixture
def project():
    with TemporaryDirectory() as folder:
        yield example(Path(folder)), Path(folder) / "sources"


def save(plan, head, records, **kwargs):
    return plan.save(title="Plan", stage="Design", point="TPR", actor="A", reason="Test",
                     request_id="save-" + str(head), expected_revision=head, records=records, **kwargs)


def test_separate_plan_histories(project):
    ws, _ = project
    main = Lifecycle(ws, "example")
    fields = [dict(id="object", label="Object")]
    ProjectRegisters(ws, "example").save("objects", "Objects", fields,
        [dict(id=k, cells=[k]) for k in ("station", "factory")], expected_revision=1)
    args = dict(name="Reserve", stage="Design", point="TPR", owner="Engineer")
    with pytest.raises(ValueError):
        main.create_plan(**args, plan_id="absent", object_id="unknown")
    plans = []
    for key in ("station", "factory"):
        plan = main.create_plan(**args, plan_id=key, object_id=key)
        assert main.create_plan(**args, plan_id=key, object_id=key) == plan
        ledger = Lifecycle(ws, "example", key)
        assert ledger.read()["snapshot"]["stage"] == "Design"
        records = [dict(id="req", kind="requirement", title="Pump", basis="Design"),
                   dict(id="lesson", kind="lesson", title="Reserve", basis="Design", share=True)]
        assert save(ledger, 0, records) == save(ledger, 0, records)
        plans.append(ledger)
    a, b = plans
    assert {i["plan_id"] for i in search_lessons(ws, ["example"], "reserve")["items"]} == {"station", "factory"}
    assert [p["plan_id"] for p in main.plans("factory")["items"]] == ["factory"]
    assert main.plans("factory")["items"][0]["object_name"] == "factory"
    with pytest.raises(ValueError):
        main.create_plan(**args, plan_id="factory", object_id="station")
    first, second = a.read(), b.read()
    assert first["report"]["stamp"] != second["report"]["stamp"]
    assert first["workflow"]["actions"][0]["request_id"] != second["workflow"]["actions"][0]["request_id"]
    protocol = dict(revision=1, stamp=first["report"]["stamp"], request_id="record",
                    actor="A", outcome="return", reason="Test", protocol="1")
    a.record_decision(**protocol)
    with pytest.raises(ValueError):
        b.record_decision(**protocol)
    with pytest.raises(ValueError, match="объект"):
        save(b, 1, [dict(id="check", kind="check", title="Wrong", basis="Test", role="validation",
                         task_id="reserve", depends=["req"])])
    with pytest.raises(ValueError, match="этапа"):
        save(Lifecycle(ws, "example", "reserve"), 2, [])
    save(b, 1, [], remove=["lesson"])
    assert b.read()["decisions"] == [] and b.read(1)["decisions"] == []
    assert b.read(1)["snapshot"]["rows"] == second["snapshot"]["rows"]
    assert a.read()["head"] == 1 and not a.read()["decisions"][0]["needs_review"]
    assert main.read()["head"] == 2


def test_pre_plan_database_migrates_once(project):
    ws, _ = project
    ledger = Lifecycle(ws, "example")
    ledger.record_decision(revision=2, stamp=ledger.read()["report"]["stamp"], request_id="record",
                           actor="A", outcome="return", reason="Test", protocol="1", risks="Test")
    before = ledger.read()
    # Recreate the legacy layout in the disposable fixture, including payloads without plan_id.
    with connection(ws.db_path("example")) as db:
        db.executescript("""
            create table lifecycle_revisions as select revision,created_at,title,actor,reason,request_id,
                signature,json_remove(payload,'$.plan_id') payload from lifecycle_plan_versions where plan_id='main';
            create table lifecycle_decisions as select decision_id,revision,request_id,signature,
                json_remove(payload,'$.plan_id') payload from lifecycle_plan_decisions where plan_id='main';
            drop table lifecycle_cycles;
            drop table lifecycle_plan_decisions;
            drop table lifecycle_plan_versions;
            drop table lifecycle_plans;
        """)
    for _ in range(2):
        restored = Lifecycle(ws, "example").read()
        assert restored["versions"] == before["versions"]
        assert restored["snapshot"]["plan_id"] == restored["decisions"][0]["plan_id"] == "main"
        assert restored["snapshot"]["rows"] == before["snapshot"]["rows"]
        assert restored["report"]["stamp"] == before["report"]["stamp"]
        assert len(restored["decisions"]) == 1 and not restored["decisions"][0]["needs_review"]


def test_kit_conditions_are_independent_and_repeatable(project):
    ws, source = project
    ledger = Lifecycle(ws, "example", "reserve")
    before = ledger.read()
    ids = {r["kit_item"]: k for k,r in before["snapshot"]["rows"].items() if "kit_item" in r}
    quantity, reserve, working = (ids[k] for k in ("pd.rd.quantity", "rd.tz.reserve", "rd.tz.working"))
    evidence = before["report"]["external"]
    assert evidence[quantity]["matched"]
    assert evidence[working]["kit"]["values"]["rd"] == [] and not evidence[working]["matched"]
    values = evidence[reserve]["kit"]["values"]
    assert values["rd"][0]["value"] == 0 and values["tz"][0]["value"] == 1
    assert values["tz"][0]["qualifier"] == "min" and values["rd"][0]["page"] == 1
    assert not evidence[reserve]["matched"] and not before["report"]["accepted"]
    kit = EquipmentKit(ws, "example")
    original = kit.get("station")["latest"]["run_id"]

    def transfer(run, conditions):
        return ledger.save(title="Kit", stage=ledger.plan["stage"], point="TPR", actor="A", reason="Test",
                           request_id="kit", expected_revision=2, records=[], kit_selection=dict(
                               run_id=run, requirement_id="req", conditions=conditions))

    assert transfer(original, list(ids))["unchanged"]
    for conditions in ([], ["fake"], ["rd.tz.reserve"] * 2):
        with pytest.raises(ValueError):
            transfer(original, conditions)
    pdf = source / "pd.pdf"
    pdf.write_bytes(pdf.read_bytes() + b"\n% new edition")
    live = ledger.read()["report"]
    assert quantity in live["stale"] and reserve not in live["stale"] and working not in live["stale"]
    with pytest.raises(ValueError, match="Перепроверить"):
        transfer(original, ["pd.tz.reserve"])
    assert ledger.read()["head"] == 2
    scan(ws, "example")
    sources = {d["name"][:-4]: dict(doc_id=d["doc_id"], sha256=d["sha256"], pages=[1])
               for d in kit.get("station")["documents"] if d["name"].endswith(".pdf")}
    current = kit.run("station", "pumps", sources)["run_id"]
    assert current != original and transfer(current, ["pd.rd.quantity"])["revision"] == 3
    after = ledger.read()
    assert after["snapshot"]["rows"].keys() == before["snapshot"]["rows"].keys()
    assert after["snapshot"]["rows"][quantity]["kit_run"] == current
    assert after["snapshot"]["rows"][reserve]["kit_run"] == original
    assert not after["report"]["stale"].get(quantity)
    assert ledger.read(2)["report"] == before["report"]


def test_missing_reserve_never_becomes_zero_or_approval(project):
    ws, source = project
    plan = Lifecycle(ws, "example", "reserve")
    old = plan.read()
    key = next(k for k,r in old["snapshot"]["rows"].items() if r.get("kit_item") == "rd.tz.reserve")
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 50), "Synthetic revision without reserve data")
        pdf.save(source / "rd.pdf")
    scan(ws, "example")
    kit = EquipmentKit(ws, "example")
    sources = {d["name"][:-4]: dict(doc_id=d["doc_id"], sha256=d["sha256"], pages=[1])
               for d in kit.get("station")["documents"] if d["name"].endswith(".pdf")}
    run = kit.run("station", "pumps", sources)
    plan.save(title="Missing", stage=plan.plan["stage"], point="TPR", actor="A", reason="New RD",
              request_id="no-reserve", expected_revision=2, records=[], kit_selection=dict(
                  run_id=run["run_id"], requirement_id="req", conditions=["rd.tz.reserve"]))
    live = plan.read()["report"]
    current = live["external"][key]["kit"]
    assert current["status"] == "missing" and current["values"]["rd"] == []
    assert plan.read(2)["report"]["external"][key]["kit"]["values"]["rd"][0]["value"] == 0
    with pytest.raises(ValueError, match="замечания"):
        plan.record_decision(revision=3, stamp=live["stamp"], request_id="protocol", actor="A",
                             outcome="proceed", reason="Test", protocol="1")
    assert plan.read()["decisions"] == []
