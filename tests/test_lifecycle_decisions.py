"""Protocol snapshots, local evidence and review of impact. Synthetic projects only."""
import pytest

from tools.lifecycle_demo import decisions_demo
from uvyazka.lifecycle import Lifecycle
from uvyazka.lifecycle_decisions import decision_index
from uvyazka.project_participants import ProjectParticipants


@pytest.fixture
def project(tmp_path):
    return decisions_demo(tmp_path)


def test_review_latest_per_plan_and_frozen_evidence(project, tmp_path):
    first = decision_index(project, "example", "station", limit=1)
    assert first["next_offset"] == 1
    item, = first["items"]
    assert item["plan_id"] == "brief" and item["needs_review"] and item["complete"]
    assert any(p["titles"] == ["Расчётный расход", "Опросный лист", "Наличие поля"] for p in item["paths"])
    other, = decision_index(project, "example", offset=1)["items"]
    assert other["plan_id"] == "recheck" and not other["needs_review"]
    assert decision_index(project, "example", "unknown")["items"] == []
    plan = Lifecycle(project, "example", "brief")
    before = plan.read()
    entry, = before["decisions"]
    assert entry["decision_id"] == item["decision_id"]
    assert before["snapshot"]["assessment"]["status"] == "ready_for_consideration"
    assert before["report"]["status"] == "needs_attention"
    assert {t["revision"] for t in entry["details"]["tasks"]} == {2}
    assert entry["details"]["risk_review"]["owner"] == "ГИП"
    assert entry["accepted"] is False
    plan.save(title="Follow-up", stage=plan.plan["stage"], point="TPKR", actor="QA", reason="Review",
              request_id="again", expected_revision=1, records=[])
    assert not plan.read()["decisions"]
    old = plan.read(1)
    assert old["report"] == before["snapshot"]["assessment"]
    assert old["decisions"][0]["details"] == entry["details"]
    item = decision_index(project, "example")["items"][0]
    assert item["historical"] and item["head"] == 2 and item["revision"] == 1


def test_recheck_participant_assignment_and_formal_files(project, tmp_path):
    ledger = Lifecycle(project, "example", "brief")
    original, = ledger.read()["decisions"]
    person = original["details"]["participant"]
    ProjectParticipants(project,"example").save(**dict(person,role="Another role"))
    for name in ("decision.txt", "mandate.txt"):
        (tmp_path/"sources"/name).write_text("replaced",encoding="utf-8")
    current, = ledger.read()["decisions"]
    reasons = " ".join(current["review_reasons"])
    assert "назначение" in reasons and "decision.txt" in reasons and "mandate.txt" in reasons
    assert original["details"] == current["details"] and current["needs_review"]
    assert not Lifecycle(project,"example","recheck").read()["decisions"][0]["needs_review"]


def test_decision_specific_meeting_and_mail_sources(project, tmp_path):
    ledger = Lifecycle(project,"example","recheck")
    entry, = ledger.read()["decisions"]
    assert [o["selected"] for o in entry["details"]["options"]] == [True,True,False]
    quotes = entry["details"]["communications"]
    assert len(quotes)==3
    for name in ("message.txt", "telemost.srt"):
        (tmp_path/"sources"/name).write_text("changed",encoding="utf-8")
    current = ledger.read()["decisions"][0]
    assert current["needs_review"] and current["details"]["communications"] == quotes
    assert any("Outlook" in reason for reason in current["review_reasons"])
    assert any("Телемост" in reason for reason in current["review_reasons"])


def test_reject_ambiguous_choices_mismatched_names_and_changed_references(project):
    ledger = Lifecycle(project, "example", "recheck")
    args = dict(revision=1, stamp=ledger.read()["report"]["stamp"], request_id="later", actor="Tester",
                outcome="return", reason="Incomplete", protocol="P2")
    details = dict(result="Reviewed",model_state="Gaps",decided_on="2026-03-06",
                   options=[dict(name="Revise",selected=True)])
    person, = ProjectParticipants(project,"example").rows()["items"]
    for change in (dict(options=[]),dict(options=[dict(name="same",selected=False)]),
                   dict(options=details["options"]*2),dict(model_state=""),dict(verified_by="invalid"),
                   dict(participant=dict(id=person["id"],revision=1)),dict(risk_review={"event":"only"})):
        with pytest.raises(ValueError):
            ledger.record_decision(**args,details=details|change)
    assert len(ledger.read()["decisions"]) == 1
    result = ledger.record_decision(**args,details=details)
    assert ledger.record_decision(**args,details=details) == result
    with pytest.raises(ValueError,match="Повтор"):
        ledger.record_decision(**args, details=dict(details,result="Other"))
    view = ledger.read()
    assert len(view["decisions"]) == 2 and view["decisions"][0]["complete"]


def test_incomplete_key_return_and_invalid_approval(project):
    ledger = Lifecycle(project,"example")
    report = ledger.read()["report"]
    args = dict(revision=2,stamp=report["stamp"],request_id="return1",actor="QA",
                reason="Evidence requested",protocol="Incomplete",outcome="return",
                details=dict(result="Gaps",model_state="Needs work",decided_on="2026-04-04",
                             options=[dict(name="Review",selected=True)]))
    ledger.record_decision(**args)
    entry, = ledger.read()["decisions"]
    assert not entry["complete"] and "Оценка рисков" in entry["missing"] and "Участник" in entry["missing"]
    assert not entry["accepted"]
    with pytest.raises(ValueError):
        ledger.record_decision(**dict(args,request_id="bad",outcome="proceed",risks="Reviewed"))
