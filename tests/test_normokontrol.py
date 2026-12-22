import pytest

from uvyazka.normokontrol import STANDARD, _findings


def report(*notes, page_count=3):
    return {
        "файл": "rd.pdf", "стадия": "rd", "замечания": list(notes),
        "статистика": {"листов": page_count, "замечаний": len(notes),
                       "ошибок": sum(note["severity"] == "error" for note in notes)},
    }


def test_finding_uses_stamp_sheet_and_preserves_original_basis():
    original = f"{STANDARD}, 4.3.3, приложение Е"
    note = {"code": "P18", "severity": "warning", "basis": original, "text": "Title mismatch",
            "page": 2, "pages": [0, 2]}

    item, = _findings(report(note), "rd.pdf", [None, "1", "2"], 0)

    assert (item["page_number"], item["sheet_number"]) == (3, "2")
    assert item["related_locations"] == [{"page_number": 1, "sheet_number": None},
                                         {"page_number": 3, "sheet_number": "2"}]
    assert item["engine_basis"] == original
    assert item["norm_reference"]["clause"] == "п. Б.2"
    assert "#:~:text=" in item["norm_reference"]["url"]


def test_missing_sheet_and_norm_remain_unresolved():
    note = {"code": "P16", "severity": "warning", "text": "Missing attachment", "basis": "",
            "page": 0}
    item, = _findings(report(note), "rd.pdf", [None, "1", "2"], 0)
    assert item["page_number"] == 1
    assert item["sheet_number"] is item["norm_reference"] is None
    assert item["status"] == "needs_companion_files"


def test_report_with_errors_uses_exit_one_and_rejects_bad_page():
    note = {"code": "P11", "severity": "error", "text": "Mismatch",
            "basis": f"{STANDARD}, приложение Е, графа 3", "page": 0}
    result, = _findings(report(note), "rd.pdf", [None, "1", "2"], 1)
    assert result["severity"] == "error"
    with pytest.raises(ValueError, match="exit status"):
        _findings(report(note), "rd.pdf", [None, "1", "2"], 0)
    with pytest.raises(ValueError, match="PDF page index"):
        _findings(report({**note, "page": 3}), "rd.pdf", [None, "1", "2"], 1)
