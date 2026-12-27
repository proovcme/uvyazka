"""Synthetic procurement, checks and risk controls in a versioned plan."""
from copy import deepcopy

import pytest

from tools.lifecycle_demo import assurance_demo, scan
from uvyazka.lifecycle import Lifecycle
from uvyazka.lifecycle_model import analyse, validate


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    ws = assurance_demo(tmp_path_factory.mktemp("controls"))
    return Lifecycle(ws, "example", "supply").read()


@pytest.fixture
def rows(demo):
    return deepcopy(demo["snapshot"]["rows"])


def check(rows):
    for row in rows.values():
        validate(row)
    pins = {k: dict(revision=1, links={x: 1 for x in r.get("depends", [])}) for k, r in rows.items()}
    return analyse(rows, pins, {})


def messages(report, key):
    return " ".join(i["message"] for i in report["issues"] if i["id"] == key)


def test_partial_receipt_and_accounted_return(demo):
    report = demo["report"]
    supply = report["supply"]
    spec = supply["specs"]["spec"]
    assert (spec["ordered"], spec["received"], spec["received_remaining"]) == ("5", "4", "1")
    assert supply["purchases"]["line2"]["received_remaining"] == "1"
    assert supply["programs"] == {"list": "spec"}
    b = supply["batches"]["b1"]
    assert (b["programs"], b["samples"], b["status"]) == (["list"], ["sample"], "recorded")
    assert b["balances"] == {"Центральный склад": "1", "Участок А": "1"}
    assert b["issued"] == "1"
    assert supply["batches"]["b2"]["status"] == "pending"
    assert "позже" in messages(report, "b2")
    assert report["quality"]["exchange"]["documents"]["missing"] == {"b2": ["model"]}


@pytest.mark.parametrize("finding,status", [("conforms","waiting"), ("nonconforming","rejected"),
                                            ("inconclusive","pending")])
def test_control_is_not_a_release(rows, finding, status):
    rows["inspect"]["finding"] = finding
    del rows["release"]
    rows["issue"]["depends"].remove("release")
    r = check(rows)
    b = r["supply"]["batches"]["b1"]
    assert (b["status"], b["issued"]) == (status, "1")
    assert "без однозначного" in messages(r, "issue")


def test_ban_and_release(rows):
    rows["ban"] = dict(rows["release"], id="ban", purpose="ban")
    r = check(rows)
    assert r["supply"]["batches"]["b1"]["status"] == "banned"
    assert "противоречит" in messages(r, "inspect")
    assert "без однозначного" in messages(r, "issue")


def test_sampling_and_documented_exception(rows):
    rows["cert"].update(purpose="exception", missing_docs="Паспорт")
    rows["list"]["sample_count"] = "2"
    r = check(rows)
    assert r["supply"]["batches"]["b1"]["status"] == "review"
    assert "образцов" in messages(r,"inspect") and "качества" in messages(r,"inspect")
    rows["cert"]["norm_ref"] = "Учебная инструкция"
    rows["list"]["sample_count"] = "1"
    assert check(rows)["supply"]["batches"]["b1"]["status"] == "recorded"


def test_reject_foreign_sample_and_duplicate_lot(rows):
    rows["sample"]["depends"] = ["b2"]
    with pytest.raises(ValueError, match="другой партии"):
        check(rows)
    rows["sample"]["depends"] = ["b1"]
    rows["line2"]["lot_no"] = rows["line1"]["lot_no"].lower()
    with pytest.raises(ValueError, match="Повтор"):
        check(rows)


def test_overrun_unknown_and_incompatible_movements(rows):
    rows["line2"]["quantity"] = "3"
    rows["return"]["quantity"] = "4"
    del rows["b2"]["quantity"]
    r = check(rows)
    assert "превышают" in messages(r,"spec")
    assert r["supply"]["specs"]["spec"]["received"] is None
    assert "больше" in messages(r,"return")
    rows["transfer"]["unit"] = "кг"
    assert check(rows)["supply"]["batches"]["b1"]["balances"] is None


def test_empty_exchange_and_risk_gaps(rows):
    rows["documents"].update(target_kind="zone", required_fields="owner,start")
    del rows["risk1"]["indicator"]
    r = check(rows)
    assert r["quality"]["exchange"]["documents"]["count"] == 0
    assert "Недостаточно" in messages(r,"documents")
    assert {v["id"]: v["missing"] for v in r["quality"]["risks"]["scale"]}["risk1"] == ["indicator"]
    rows["documents"]["required_fields"] = "model"
    with pytest.raises(ValueError, match="обязательные"):
        check(rows)
    rows["documents"]["required_fields"] = "owner"
    rows["scale"]["chance_high"] = rows["scale"]["chance_low"]
    with pytest.raises(ValueError, match="различия"):
        check(rows)


def test_conflicting_bounds_exact_endpoints_and_evidence(rows):
    limits = check(rows)["quality"]["limits"]
    assert limits["min"]["conflicts"] == ["max"]
    assert limits["min"]["readings"][0]["value"] == "0.58"
    assert limits["max"]["readings"][0]["state"] == "outside"
    rows["max"]["maximum"] = rows["test"]["measured"] = "600"
    rows["test"]["proof_type"] = "Письмо"
    limits = check(rows)["quality"]["limits"]
    for entry in limits.values():
        assert not entry["conflicts"]
        assert entry["readings"][0]["state"] == "inside"
        assert entry["readings"][0]["proof_mismatch"]
    rows["min"]["condition"] = "Другой режим"
    with pytest.raises(ValueError, match="условий"):
        check(rows)
    rows["test"]["depends"] = ["max"]
    rows["max"]["maximum"] = "550"
    assert not check(rows)["quality"]["limits"]["min"]["conflicts"]


def test_missing_is_not_zero(rows):
    rows["documents"].update(target_kind="reading", required_fields="measured")
    rows["test"]["measured"] = "0"
    q = check(rows)["quality"]
    assert not q["exchange"]["documents"]["missing"]
    assert q["limits"]["min"]["readings"][0]["state"] == "outside"
    rows["test"]["unit"] = "м"
    assert check(rows)["quality"]["limits"]["min"]["readings"][0]["state"] == "units"
    del rows["test"]["measured"]
    q = check(rows)["quality"]
    assert q["exchange"]["documents"]["missing"] == {"test":["measured"]}
    assert q["limits"]["min"]["readings"][0]["state"] == "missing"


def test_changed_protocol_only_invalidates_dependent_variant(tmp_path):
    ws = assurance_demo(tmp_path)
    ledger = Lifecycle(ws, "example", "supply")
    before = ledger.read()
    (tmp_path/"sources"/"test.txt").write_text("New reading", encoding="utf-8")
    scan(ws,"example")
    current = ledger.read()
    assert before["snapshot"] == current["snapshot"]
    q = current["report"]["quality"]
    assert q["limits"]["min"]["readings"][0]["recheck"]
    assert {item["id"]: item["recheck"] for item in q["risks"]["scale"]} == {"risk1":True,"risk2":False}
    assert current["report"]["supply"]["batches"]["b1"]["status"] == "recorded"


def test_serial_trace_and_substitution(rows):
    s = check(rows)["supply"]
    assert s["serials"]["serial"] == dict(batch="b1", catalog="catalog", installations=["mounted"])
    assert s["installations"]["mounted"] == dict(serial="serial", issue="issue", work="assembly", tests=["trial"])
    rows["serial"]["execution"] = "2"
    del rows["trial"]
    report = check(rows)
    assert "Расхождение" in messages(report,"serial")
    assert "испытания" in messages(report,"mounted")
    assert "паспорт" in messages(report,"mounted")
    rows["serial"]["depends"] = ["catalog","b2"]
    with pytest.raises(ValueError,match="выдачу"):
        check(rows)


def test_double_installation_and_duplicate_passport(rows):
    rows["another"] = dict(rows["mounted"], id="another", tag="Н2")
    rows["repeat"] = dict(rows["serial"], id="repeat")
    report = check(rows)
    assert "заводского номера" in messages(report,"serial")
    assert "Повтор места" in messages(report,"mounted")
    assert "Повтор места" in messages(report,"another")
    assert "с выдачей" in messages(report,"b1")
