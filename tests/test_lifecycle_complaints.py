"""Synthetic messages, evidence-backed responses and two claims on one delivery."""
from copy import deepcopy

import pytest

from tools.lifecycle_demo import responses_demo, scan
from uvyazka.lifecycle import Lifecycle
from uvyazka.lifecycle_model import analyse, validate


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    ws = responses_demo(tmp_path_factory.mktemp("replies"))
    return Lifecycle(ws, "example", "responses").read()


@pytest.fixture
def rows(demo):
    return deepcopy(demo["snapshot"]["rows"])


def report(rows, external=None):
    for row in rows.values():
        validate(row)
    pins = {k: dict(revision=1, links={x: 1 for x in r.get("depends", [])}) for k, r in rows.items()}
    return analyse(rows, pins, external or {})["supply"]["aftercare"]


def ticket(rows, external=None):
    return report(rows, external)["complaints"]["letter"]


def append(rows, *steps):
    last = ticket(rows)["last"]
    for number, step in enumerate(steps, 1):
        key = "e" + str(number)
        rows[key] = dict(rows["reply_sent"], id=key, response_step=step, event_on="2026-03-10",
                         sequence=str(number), depends=["letter", last])
        if step == "reopen_case":
            rows[key]["next_step"] = "Пересмотреть состав"
        if step not in {"reply_sent","reply_draft"}:
            rows[key].pop("reply_to_no")
            rows[key].pop("reply_to_on")
        last = key


def test_rejection_stays_open_with_real_anchors(demo, rows):
    data = demo["report"]
    assert data["external"]["letter"]["communications"][0]["message_id"] == "demo-letter"
    assert {s["channel"] for s in data["external"]["investigate"]["communications"] if s["start"]} == {"Teams","Телемост"}
    assert ticket(rows)["status"] == "declined"
    del rows["decline"]["next_step"]
    with pytest.raises(ValueError, match="следующее"):
        report(rows)


def test_draft_and_no_mail(rows):
    del rows["decline"]
    del rows["reply_sent"]["document"]
    rows["reply_sent"]["communications"] = rows["investigate"]["communications"]
    assert ticket(rows)["status"] == "draft"
    assert ticket(rows)["first_reply"] is None
    del rows["reply_sent"]["reply_to_no"]
    assert ticket(rows)["status"] == "draft"
    assert ticket(rows)["references"]["reply_sent"] == "unknown"
    rows["letter"]["communications"] = rows["investigate"]["communications"]
    assert ticket(rows)["status"] == "recheck"


@pytest.mark.parametrize("steps", [("close_case",), ("accept", "implement", "close_case"),
                                   ("reply_sent", "close_case"), ("reply_sent","accept","close_case")])
def test_no_shortcuts(rows, steps):
    append(rows, *steps)
    assert ticket(rows)["status"] != "closed"


def test_reopen_and_earlier_evidence(rows):
    append(rows,"reply_sent","accept","implement","close_case","reopen_case")
    assert ticket(rows)["status"] == "review"
    del rows["e5"]
    assert ticket(rows)["status"] == "closed"
    assert ticket(rows, {"letter": {"stale": True}})["status"] == "recheck"
    del rows["e3"]["document"]
    assert ticket(rows)["status"] == "recheck"


def test_events_cannot_cross_or_skip(rows):
    rows["decline"]["depends"] = ["letter","investigate"]
    with pytest.raises(ValueError, match="последним"):
        report(rows)


def test_document_date_is_not_the_receipt_date(rows):
    assert ticket(rows)["references"]["reply_sent"] == "match"
    rows["reply_sent"]["reply_to_on"] = rows["letter"]["event_on"]
    assert ticket(rows)["references"]["reply_sent"] == "conflict"
    assert ticket(rows)["status"] == "recheck"
    del rows["reply_sent"]["reply_to_no"]
    assert ticket(rows)["references"]["reply_sent"] == "unknown"
    with pytest.raises(ValueError):
        rows["letter"]["letter_on"] = "2026-02-31"
        report(rows)


def test_credit_once_and_only_with_proof(rows):
    result = report(rows)["replacements"]
    assert [r["received"] for r in result.values()] == ["1","1"]
    assert all(r["remaining"] == "0" for r in result.values())
    del rows["part43"]["document"]
    result = report(rows)["replacements"]
    assert result["replace"]["remaining"] is None and result["replace2"]["received"] == "1"
    result = report(rows, {"b25": {"stale": True}})["replacements"]
    assert all(r["received"] is None for r in result.values())


@pytest.mark.parametrize("change", ["overflow","zero","unit","foreign","whole","serial","other_batch"])
def test_split_failures(rows, change):
    if change == "overflow":
        rows["part44"]["quantity"] = "1.01"
    if change == "zero":
        rows["part43"]["quantity"] = "0"
    if change == "unit":
        rows["part44"]["unit"] = "м"
    if change == "foreign":
        rows["part43"]["depends"] = ["claim44","b25"]
    if change == "whole":
        rows["replace2"]["depends"] = ["claim44","b25"]
    if change == "serial":
        rows["passport"] = dict(rows["serial140"], id="passport", serial_no="200", depends=["catalog","b25"])
        rows["part43"]["depends"].append("passport")
        rows["part44"]["depends"].append("passport")
    if change == "other_batch":
        rows["part43"]["depends"].append("serial140")
    with pytest.raises(ValueError):
        report(rows)


def test_revision_rechecks_both_allocations(tmp_path):
    ws = responses_demo(tmp_path)
    ledger = Lifecycle(ws, "example", "responses")
    receipt = ledger.read()["snapshot"]["rows"]["b25"]
    ledger.save(title="Сверка накладной", stage="Комплектация", point="TPR", actor="Координатор",
                reason="Уточнение поступления", expected_revision=1, request_id="correct",
                records=[dict(receipt, title="Проверенное поступление П-25")])
    assert {"part43","part44","replace","replace2"} <= set(ledger.read()["report"]["stale"])
    (tmp_path/"sources"/"split.txt").write_text("Исправленная накладная",encoding="utf-8")
    scan(ws,"example")
    current = ledger.read()["report"]
    assert {"part43","part44","replace","replace2"} <= set(current["stale"])
    assert all(r["received"] is None for r in current["supply"]["aftercare"]["replacements"].values())
    assert "b25" in current["stale"]
    historical = ledger.read(1)["report"]["supply"]["aftercare"]
    assert historical["replacements"]["replace"]["received"] == "1"
