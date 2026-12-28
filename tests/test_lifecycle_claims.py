"""Fictitious serials and replacement deliveries. No external notifications."""
from copy import deepcopy

import pytest

from tools.lifecycle_demo import claims_demo
from uvyazka.lifecycle import Lifecycle
from uvyazka.lifecycle_model import analyse, validate


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    ws = claims_demo(tmp_path_factory.mktemp("claims"))
    return Lifecycle(ws, "example", "claims").read()["snapshot"]["rows"]


@pytest.fixture
def rows(demo):
    return deepcopy(demo)


def report(rows):
    for row in rows.values():
        validate(row)
    pins = {k: dict(revision=1, links={x: 1 for x in r.get("depends", [])}) for k, r in rows.items()}
    return analyse(rows, pins, {})


def replacement(rows):
    return report(rows)["supply"]["aftercare"]["replacements"]["replace"]


def test_scope_and_notice(rows):
    data = report(rows)
    supply = data["supply"]
    fault = supply["aftercare"]["issues"]["fault"]
    assert fault["installations"] == ["mount140"] and fault["recorded"]
    assert supply["installations"]["mount140"]["tests"] == ["test140"]
    assert {i["id"] for i in data["issues"] if "дефект экземпляра" in i["message"]} == {"work140", "mount140"}
    assert supply["batches"]["b24"]["issued"] == "2"
    rows["notice"]["event_on"] = "2026-04-12"
    assert not report(rows)["supply"]["aftercare"]["issues"]["fault"]["recorded"]
    rows["notice"]["event_on"] = "2026-04-15"
    del rows["notice"]["document"]
    assert not report(rows)["supply"]["aftercare"]["issues"]["fault"]["recorded"]


def test_late_full_replacement_does_not_close_or_release(rows):
    data = report(rows)
    s = data["supply"]
    r = s["aftercare"]["replacements"]["replace"]
    assert r["remaining"] == "0" and r["late"] == ["b25"] and not r["overdue"]
    assert s["specs"]["spec"]["retained"] == "20"
    assert s["batches"]["b25"]["status"] != "recorded"
    assert any(i["id"] == "replace" and "решение" in i["message"] for i in data["issues"])


def test_partial_pending_and_unknown(rows):
    rows["back"]["quantity"] = "2"
    assert replacement(rows)["remaining"] == "1"
    del rows["b25"]["quantity"]
    assert replacement(rows)["remaining"] is None
    rows["replace"]["depends"] = ["claim43"]
    r = replacement(rows)
    assert r["overdue"] and r["remaining"] == "2"
    rows["replace"]["event_on"] = "2026-04-10"
    assert not replacement(rows)["overdue"]


@pytest.mark.parametrize("change", ["supplier", "unit", "contract", "date", "original", "duplicate", "not_returned"])
def test_incompatible_receipts(rows, change):
    if change in {"supplier", "unit"}:
        rows["b25"][change] = "иной"
    if change == "contract":
        rows["another"] = dict(rows["contract"], id="another")
        rows["lot1"]["depends"] = ["spec", "another"]
        rows["b25"]["depends"] = ["lot1"]
    if change == "date":
        rows["b25"]["received_on"] = "2026-04-18"
    if change == "original":
        rows["replace"]["depends"] = ["claim43", "b23"]
    if change == "duplicate":
        rows["duplicate"] = dict(rows["replace"], id="duplicate")
    if change == "not_returned":
        rows["replace"]["depends"] = ["claim", "b25"]
    with pytest.raises(ValueError):
        report(rows)


def test_recurrence_needs_explicit_cause_and_review(rows):
    def control():
        return report(rows)["supply"]["aftercare"]["reviews"]["prevent"]
    assert control()["later"] == ["fault"]
    rows["fault"]["cause_code"] = "Иная"
    assert not control()["later"]
    rows["fault"]["cause_code"] = "уп-02"
    rows["effect"] = dict(rows["why"], id="effect", measure="effectiveness", depends=["back","prevent"],
                          event_on="2026-04-16", reviewer="Инспектор", assessment="Изменить меру")
    assert control()["decisions"] == ["effect"]
    assert control()["later"] == ["fault"]
    assert not any(i["id"] == "prevent" for i in report(rows)["issues"])
    rows["effect"]["event_on"] = "2026-04-12"
    assert any("Повтор после" in i["message"] for i in report(rows)["issues"])


def test_missing_receipt_proof_and_net_overrun(rows):
    rows["spec"]["quantity"] = "20"
    rows["lot3"]["quantity"] = "4"
    assert not any("Поступило сверх" in i["message"] for i in report(rows)["issues"])
    rows["b25"]["quantity"] = "2"
    assert any("Поступило сверх" in i["message"] for i in report(rows)["issues"])
    del rows["b25"]["document"]
    assert replacement(rows)["received"] is None


def test_split_receipts_and_second_credit(rows):
    rows["back"]["quantity"] = "2"
    rows["b26"] = dict(rows["b25"], id="b26", batch_no="П-26", received_on="2026-04-09")
    rows["replace"]["depends"].append("b26")
    r = replacement(rows)
    assert r["remaining"] == "0" and r["late"] == ["b25"]
    rows["return2"] = dict(rows["back"], id="return2", sequence="2")
    rows["claim2"] = dict(rows["claim43"], id="claim2", depends=["return2"], sequence="4")
    rows["replace2"] = dict(rows["replace"], id="replace2", claim_no="44", depends=["claim2","b26"])
    with pytest.raises(ValueError,match="зачесть повторно"):
        report(rows)
