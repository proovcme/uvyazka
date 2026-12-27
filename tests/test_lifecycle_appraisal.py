"""Synthetic fixtures only. No project, message or archive is modified."""
from copy import deepcopy

import pytest

from tools.lifecycle_demo import appraisal_demo, scan
from uvyazka.lifecycle import Lifecycle, search_lessons
from uvyazka.lifecycle_model import analyse, validate


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    ws = appraisal_demo(tmp_path_factory.mktemp("options"))
    return Lifecycle(ws, "example", "alternatives").read()


@pytest.fixture
def rows(demo):
    return deepcopy(demo["snapshot"]["rows"])


def report(rows):
    for row in rows.values():
        validate(row)
    pins = {k: dict(revision=1, links={x: 1 for x in r.get("depends", [])}) for k, r in rows.items()}
    return analyse(rows, pins, {})["appraisal"]


def comparison(a, uid="b"):
    return next(t for t in a["comparisons"]["compare"]["entries"] if t["option"] == uid)


def test_normalized_units_and_unranked_third_variant(rows):
    a = report(rows)
    assert a["options"]["a"]["kwh_per_m3"] == "0.2"
    assert a["options"]["b"]["kwh_per_m3"] == "0.16"
    assert comparison(a)["change_percent"] == "-20"
    assert comparison(a,"c")["change_percent"] is None
    assert comparison(a,"c")["blockers"] == ["Разный напор"]
    rows["b"].update(output_volume="10000000", volume_unit="л", head_m="40.00")
    assert comparison(report(rows))["change_percent"] == "-20"


@pytest.mark.parametrize("edits", [
    {"output_volume":"0"}, {"energy_unit":"кВт"}, {"volume_unit":"м3/ч"}, {"mode":"Пуск"},
    {"start":"2026-04-02"}, {"estimate_type":"measured_value"}, {"finish":"2026-05-01"},
    {"assumption":"Другая нагрузка"}, {"model":"Б-2М"},
])
def test_no_comparison_when_basis_is_different_or_undefined(rows,edits):
    rows["b"].update(edits)
    item = comparison(report(rows))
    assert item["change_percent"] is None and item["blockers"]


def test_missing_energy_and_zero_are_distinct(rows):
    del rows["b"]["energy"]
    assert report(rows)["options"]["b"]["kwh_per_m3"] is None
    rows["b"]["energy"] = "0"
    assert comparison(report(rows))["change_percent"] == "-100"
    rows["a"]["energy"] = "0"
    assert comparison(report(rows))["blockers"] == ["Нулевой базовый расход"]
    rows["a"]["energy"] = "-1"
    with pytest.raises(ValueError):
        report(rows)


def test_duplicate_code_selection_and_unresolved_source(rows):
    info = report(rows)["masters"]["code-b"]
    assert info["models"] == {"pump-b":"Б-2", "offer":"Б-2М"}
    assert info["selected"] == "pump-b" and info["conflict"] and not info["recheck"]
    del rows["code-b"]["resolution"]
    a = report(rows)
    assert a["masters"]["code-b"]["recheck"] and a["uses"]["reuse"]["recheck"]
    assert comparison(a)["change_percent"] is None
    del rows["code-b"]["selected_source"]
    assert report(rows)["masters"]["code-b"]["recheck"]
    rows["code-b"]["item_code"] = "01"
    assert report(rows)["masters"]["code-a"]["recheck"]
    rows["code-b"]["selected_source"] = "pump-a"
    with pytest.raises(ValueError,match="основания"):
        report(rows)


def test_event_receipt_is_not_inferred(rows):
    assert not report(rows)["events"]["ack"]["recheck"]
    rows["ack"]["event_on"] = "2026-05-01"
    assert report(rows)["events"]["ack"]["recheck"]
    rows["ack"]["event_on"] = "2026-05-13"
    rows["ack"]["edition"] = "1"
    with pytest.raises(ValueError,match="редакции"):
        report(rows)
    rows["ack"]["depends"] = ["compare"]
    assert report(rows)["events"]["ack"]["recheck"]
    rows["ack"]["edition"] = "2"
    rows["ack"]["depends"] = ["a"]
    assert report(rows)["events"]["dispatch"]["recheck"]


def test_negative_experience_decision_requires_review(rows):
    rows["reuse"]["application"] = "reject_lesson"
    assert not report(rows)["uses"]["reuse"]["recheck"]
    del rows["reuse"]["reviewer"]
    assert report(rows)["uses"]["reuse"]["recheck"]
    assert comparison(report(rows))["change_percent"] == "-20"


def test_selecting_another_model_does_not_transfer_old_calculation(rows):
    rows["code-b"].update(selected_source="offer",resolution="Принято предложение завода")
    a = report(rows)
    assert not a["masters"]["code-b"]["recheck"]
    assert a["options"]["b"]["recheck"] and comparison(a)["change_percent"] is None


def test_recheck_does_not_change_frozen_source_and_search_is_private(tmp_path):
    ws = appraisal_demo(tmp_path)
    assert not search_lessons(ws,["example"],"режимов")["items"]
    ledger = Lifecycle(ws, "example", "alternatives")
    before = ledger.read()
    rows = before["snapshot"]["rows"]
    ledger.save(title="Поправка", stage="ТЭО", point="TPR", actor="ГИП", reason="Уточнение марки",
                request_id="change", expected_revision=1, records=[dict(rows["offer"],model="Б-3")])
    current = ledger.read()["report"]
    assert comparison(current["appraisal"])["change_percent"] is None
    assert current["appraisal"]["uses"]["reuse"]["recheck"]
    assert "a" not in current["stale"] and "dispatch" in current["stale"]
    assert comparison(ledger.read(1)["report"]["appraisal"])["change_percent"] == "-20"
    (tmp_path/"sources"/"past.txt").write_text("New context",encoding="utf-8")
    scan(ws,"example")
    assert "past" in ledger.read()["report"]["stale"]
    assert ledger.read(1)["report"] == before["report"]
