import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from uvyazka.core import Workspace
from uvyazka.outlook_cache import open_cache, read_message
from uvyazka.outlook_mail import OutlookMail, OutlookUnavailable, make_reference, official_numbers, parse_reference
from uvyazka.project_batch import ProjectBatch
from uvyazka.project_registers import ProjectRegisters


FIRST = make_reference(b"archive", b"first")
SECOND = make_reference(b"archive", b"second")
NUMBER = "ИСХ-TEST-2026-7"
CACHE = f"outlook-cache:{'a' * 32}:0.9:456"


def fake_worker(operation, args, timeout):
    def message(reference):
        return {"reference": reference, "subject": "Пересылка " + NUMBER, "message_id": (
            "<one@example.invalid>" if reference == FIRST else "<two@example.invalid>"),
            "sender": "Переславший", "sender_address": "sent@example.invalid", "to": "Получатель",
            "cc": "", "received_at": "2026-12-01T10:00:00+03:00", "sent_at": "", "has_attachments": True,
            "attachments": [{"number": 0, "name": "../ведомость.txt", "method": 1, "size": 20}]}

    if operation == "status":
        return {"mailboxes": [{"id": b"archive".hex(), "name": "Synthetic", "default": True}]}
    if operation == "search":
        assert args["from_date"] == "2026-12-01"
        assert args["terms"] == ["стройка", "геодезия"]
        return {"messages": [{**message(FIRST), "date": "2026-12-01T10:00:00+03:00"}], "matched": 1,
                "folders_searched": 1, "examined": 2, "limited_folders": [],
                "complete": False, "errors": [{"error": "Provider unavailable"}]}
    if operation == "read":
        assert args["offset"] == 10
        return {**message(args["reference"]), "body": "Вторая часть", "body_length": 21, "next_offset": None}
    messages = []
    for index, reference in enumerate(args["references"]):
        folder = Path(args["directory"], str(index))
        folder.mkdir()
        (folder / "message.msg").write_bytes(f"synthetic envelope {reference}".encode())
        (folder / "message.txt").write_text(f"Синтетическое письмо {reference}", encoding="utf-8")
        (folder / "0").write_bytes(b"identical attachment")
        info = message(reference)
        info["attachments"][0]["file"] = "0"
        info["attachments"].append({"number": 1, "name": "external", "export_error": "MAPI link"})
        messages.append(info)
    return messages


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    workspace = Workspace(tmp_path / "memory")
    workspace.create_project("test", "Стройка", root)
    registers = ProjectRegisters(workspace, "test")
    fields = [{"id": field, "label": field}
              for field in ("subject", "number", "sender", "recipient", "summary", "date")]
    registers.save("correspondence", "Переписка", fields, [
        {"id": "existing", "cells": ["Официальное письмо", NUMBER, "Автор", "Адресат", "Старое", None],
         "source_path": "official.pdf", "sources": [{"path": "official.pdf", "format": "PDF"}]},
    ])
    return workspace, registers, root, fields


def test_search_read_and_report_partial_coverage(project):
    mail = OutlookMail(project[0], fake_worker)
    found = mail.search("test", query="ГЕОДЕЗИЯ", from_date="2026-12-01", project_terms=["Стройка"])
    assert found["messages"][0]["number_candidates"] == [NUMBER]
    assert not found["complete"]
    read = mail.read(FIRST, offset=10)
    assert read["number_candidates"] == [NUMBER]
    assert read["body"] == "Вторая часть"
    assert mail.status()["available"]
    assert parse_reference(FIRST) == (b"archive", b"first")
    with pytest.raises(ValueError, match="ссылку Outlook"):
        mail.read("https://example.invalid")


def test_official_letter_number_stops_before_attachment_description():
    assert official_numbers("Пересылка письма", [
        {"name": "01_ИСХ-TEST-2026-7_Передача ведомости.pdf"},
        {"name": "ИСХ–TEST–2026–7-подписано.pdf"},
        {"name": "Исх. № TEST-2026-8.pdf", "hidden": True},
    ]) == [NUMBER]


def test_import_matches_existing_letter_and_preserves_originals(project):
    workspace, registers, root, _ = project
    mail = OutlookMail(workspace, fake_worker)
    selected = [{"reference": FIRST, "summary": "Саммари", "date": "2026-12-01"},
                {"reference": SECOND, "number": NUMBER}]
    result = mail.prepare("test", selected)
    assert result["preview"]["counts"] == {"create": 0, "update": 1, "unchanged": 0}
    assert all(item["row_id"] == "existing" for item in result["archived"])
    assert all(item["unavailable_attachments"][0]["name"] == "external" for item in result["archived"])
    assert all((root / source["path"]).is_file() for item in result["archived"] for source in item["files"])
    assert all(".." not in Path(source["path"]).parts for item in result["archived"] for source in item["files"])
    assert registers.record("correspondence", "existing")["row"]["cells"][4] == "Старое"
    batch = ProjectBatch(workspace, "test")
    changes = result["changes"]
    from uvyazka.lifecycle_sources import search_sources
    assert not search_sources(workspace, "test", channel="outlook")["items"]
    changes["tasks"] = [{"task_id": "act-mail", "values": {"name": "Проверить геодезию", "owner": "Инженер"}}]
    changes["links"] = [{"left_register": "meeting-actions", "left_row": "act-mail",
                        "right_register": "correspondence", "right_row": "existing", "basis": "Поручение из письма"}]
    batch.apply(changes, batch.preview(changes)["preview_token"], "mail-1")
    quotes = search_sources(workspace, "test", query="СИНТЕТИЧЕСКОЕ", channel="outlook")["items"]
    assert len(quotes) == 2 and {q["anchor"]["row_id"] for q in quotes} == {"existing"}
    assert len({q["anchor"]["doc_id"] for q in quotes}) == 2
    card = registers.record("correspondence", "existing")
    assert card["row"]["cells"] == ["Официальное письмо", NUMBER, "Автор", "Адресат", "Саммари", "2026-12-01"]
    assert card["row"]["source_path"] == "official.pdf"
    assert len(card["related"]) == 1
    sources = card["row"]["sources"]
    assert sum(source.get("format") == "MSG" for source in sources) == 2
    assert sum("attachment" in source for source in sources) == 1
    assert {source.get("outlook_reference") for source in sources if source.get("outlook_reference")} == {FIRST, SECOND}
    repeated = mail.prepare("test", selected)
    assert repeated["preview"]["counts"] == {"create": 0, "update": 0, "unchanged": 1}
    assert repeated["archived"] == result["archived"]


def test_requires_selection_when_existing_rows_are_ambiguous(project):
    workspace, registers, root, fields = project
    registers.save("correspondence", "Переписка", fields, [
        {"id": name, "cells": [name, NUMBER, None, None, None, None]} for name in ("first", "second")
    ], expected_revision=1)
    mail = OutlookMail(workspace, fake_worker)
    with pytest.raises(ValueError, match="Укажите row_id"):
        mail.prepare("test", [{"reference": FIRST}])
    assert not list(root.iterdir())
    found = mail.prepare("test", [{"reference": FIRST, "row_id": "second"}])
    assert found["changes"]["rows"][0]["row_id"] == "second"


def test_unavailable_outlook_is_reported_without_project_writes(project):
    def unavailable(*_):
        raise OutlookUnavailable("Test provider timeout")

    mail = OutlookMail(project[0], unavailable)
    assert mail.status() == {"available": False, "mailboxes": [], "error": "Test provider timeout"}
    with pytest.raises(OutlookUnavailable):
        mail.prepare("test", [{"reference": FIRST}])
    assert not list(project[2].iterdir())


def test_cache_fallback_preserves_headers_body_and_attachments(project):
    workspace, registers, root, _ = project
    content = b"\x00attachment from cache\xff"
    original_headers = "From: Sender <test@example.invalid>\r\nMessage-ID: <cache@example.invalid>\r\n"
    message = SimpleNamespace(
        transport_headers=original_headers, subject="Пересылка " + NUMBER, sender_name="Sender",
        plain_text_body=b"", html_body=b"<head><style>test</style></head><p>First line</p><p>Second</p>",
        delivery_time=None, client_submit_time=None, number_of_attachments=1,
        attachments=[SimpleNamespace(record_sets=[], long_filename="original.pdf", size=len(content),
                                     read_buffer=lambda size: content[:size])],
    )

    def worker(operation, args, timeout):
        if operation == "status":
            raise OutlookUnavailable("Test provider timeout")
        if operation == "cache_status":
            return {"mailboxes": [{"id": "a" * 32, "name": "Synthetic", "default": False}]}
        if operation == "cache_search":
            return {"messages": [{"reference": CACHE, "subject": message.subject, "date": ""}], "matched": 1,
                    "folders_searched": 1, "examined": 1, "limited_folders": [], "complete": True, "errors": []}
        if operation == "cache_read":
            return read_message(message, args["reference"], args)
        assert operation == "cache_export"
        directory = Path(args["directory"], "0")
        directory.mkdir()
        return [read_message(message, CACHE, args, directory, 4096)[0]]

    mail = OutlookMail(workspace, worker)
    found = mail.search("test", sender="Sender")
    assert found["origin"] == "cache"
    assert found["profile_errors"] == [{"error": "Test provider timeout"}]
    read = mail.read(CACHE)
    assert read["body"] == "First line\nSecond"
    assert read["body_format"] == "html"
    assert read["message_id"] == "<cache@example.invalid>"
    preview = mail.prepare("test", [{"reference": CACHE, "summary": "Источник из кэша"}])
    archive, = preview["archived"]
    assert archive["row_id"] == "existing"
    assert archive["origin"] == "cache"
    assert not archive["native_msg"]
    assert {source["format"] for source in archive["files"]} == {"PDF", "TXT"}
    assert (root / archive["files"][1]["path"]).read_bytes() == original_headers.encode()
    assert (root / archive["files"][2]["path"]).read_bytes() == content
    assert registers.record("correspondence", "existing")["row"]["cells"][4] == "Старое"


def test_auto_search_skips_auxiliary_stores_unless_requested(project):
    calls = []

    def worker(operation, args, timeout):
        if operation == "status":
            return {"mailboxes": [{"id": "account", "name": "Account", "kind": "mailbox"},
                                  {"id": "archive", "name": "Network archive", "kind": "delegate"},
                                  {"id": "public", "name": "Public folders", "kind": "public"}]}
        calls.append(args["mailbox"])
        return {"messages": [], "matched": 0, "folders_searched": 1, "examined": 1,
                "limited_folders": [], "complete": True, "errors": []}

    mail = OutlookMail(project[0], worker)
    automatic = mail.search("test", query="Letter", folder_scope="all")
    assert automatic["complete"] and automatic["mailboxes"] == ["Account"]
    assert automatic["skipped_mailboxes"] == ["Network archive", "Public folders"]
    assert calls == ["account"]
    explicit = mail.search("test", query="Letter", mailbox="archive")
    assert explicit["mailboxes"] == ["Network archive"] and not explicit["skipped_mailboxes"]
    broad = mail.search("test", query="Letter", backend="profile")
    assert broad["mailboxes"] == ["Account", "Network archive", "Public folders"]


def test_auto_uses_only_the_named_mailbox_cache_on_profile_failure(project):
    def worker(operation, args, timeout):
        if operation == "status":
            return {"mailboxes": [{"id": "profile-id", "name": "Account"}]}
        if operation == "search":
            raise OutlookUnavailable("Test provider timeout")
        if operation == "cache_status":
            return {"mailboxes": [{"id": "cache-id", "name": "account"},
                                  {"id": "unrelated", "name": "Other"}]}
        assert operation == "cache_search" and args["mailbox"] == "cache-id"
        return {"messages": [], "matched": 0, "folders_searched": 1, "examined": 1,
                "limited_folders": [], "complete": True, "errors": []}

    found = OutlookMail(project[0], worker).search("test", query="Letter", mailbox="profile-id")
    assert found["origin"] == "cache" and found["mailboxes"] == ["account"]
    assert found["profile_errors"] == [{"mailbox": "Account", "error": "Test provider timeout"}]


def test_locked_cache_uses_a_temporary_snapshot(tmp_path, monkeypatch):
    source = tmp_path / "example.ost"
    source.write_bytes(b"synthetic store")

    class MailFile:
        root_folder = object()

        def open(self, path):
            assert Path(path) == source
            raise OSError("locked by Outlook")

        def open_file_object(self, stream):
            streams.append(stream)
            assert stream.read() == source.read_bytes()

        def close(self):
            assert not streams[0].closed

    streams = []
    monkeypatch.setitem(sys.modules, "pypff", SimpleNamespace(file=MailFile))
    with open_cache(source) as root:
        assert root is MailFile.root_folder and not streams[0].closed
    assert streams[0].closed


def classic_outlook_available():
    if sys.platform != "win32":
        return False
    import winreg

    app_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\OUTLOOK.EXE"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, app_path, 0, winreg.KEY_READ | view) as key:
                    executable = winreg.QueryValueEx(key, "")[0]
            except OSError:
                continue
            if Path(os.path.expandvars(executable).strip('"')).is_file():
                return True
    return False


@pytest.mark.skipif(not classic_outlook_available(), reason="Classic Outlook MAPI provider is not installed")
def test_native_msg_copy_preserves_body_and_file_attachment(tmp_path):
    pytest.importorskip("win32com.mapi.mapi")
    from uvyazka.outlook_mapi import OutlookMAPI

    backend = OutlookMAPI()
    mapi, tags, storage = backend.mapi, backend.tags, backend.storage
    payload = b"\x00synthetic bytes\x80"
    mapi.MAPIInitialize(None)
    try:
        original = backend.com.StgCreateDocfile(str(tmp_path / "origin.msg"),
                                                storage.STGM_READWRITE | storage.STGM_SHARE_EXCLUSIVE, 0)
        message = mapi.OpenIMsgOnIStg(0, None, original, None, 0, mapi.MAPI_UNICODE)
        message.SetProps(((tags.PR_SUBJECT_W, "Синтетическое письмо"), (tags.PR_BODY_W, "Текст"),
                          (tags.PR_MESSAGE_CLASS_W, "IPM.Note")))
        _, attach = message.CreateAttach(None, 0)
        attach.SetProps(((tags.PR_ATTACH_METHOD, 1), (tags.PR_ATTACH_LONG_FILENAME_W, "вложение.bin"),
                         (tags.PR_ATTACH_DATA_BIN, payload)))
        attach.SaveChanges(0)
        del attach
        message.SaveChanges(0)
        original.Commit(0)

        target = tmp_path / "copy.msg"
        backend.save_msg(message, target)
        copied = backend.com.StgOpenStorage(str(target), None, storage.STGM_READ | storage.STGM_SHARE_EXCLUSIVE)
        readback = mapi.OpenIMsgOnIStg(0, None, copied, None, 0, mapi.MAPI_UNICODE)
        assert backend.body(readback) == "Текст"
        assert backend.recipients(readback) == []
        attachment, = backend.attachment_rows(readback)
        assert attachment["name"] == "вложение.bin"
        extracted = tmp_path / "payload.bin"
        assert backend.save_attachment(readback, attachment, extracted, 1024) == len(payload)
        assert extracted.read_bytes() == payload
        del readback, copied, message, original
    finally:
        mapi.MAPIUninitialize()


def test_notification_identity_and_recipient():
    from uvyazka.outlook_delivery import headers,kind,notice
    parent="<sent@demo.invalid>"
    row=headers("Auto-Submitted: auto-replied; owner=x\r\nIn-Reply-To: "+parent+"\r\n")
    assert kind(row)=="auto"
    row.update(auto_submitted="no")
    assert not kind(row)
    row.update(message_class="REPORT.IPM.Note.NDR",received_at="2026-01-01",reference="ref",
               body="Final-Recipient: rfc822; elsewhere@demo.invalid\nAction: failed\nStatus: 5.1.1")
    addr="test@demo.invalid"
    assert notice(row,parent,addr)["kind"]=="report"
    row["body"]+="\nFinal-Recipient: rfc822; test@demo.invalid\nAction: delayed\nStatus: 4.2.2"
    assert notice(row,parent,addr)["kind"]=="delayed"
    assert notice(row,"<other@demo.invalid>",addr) is None
    row.update(body="",failed_to="elsewhere@demo.invalid")
    assert notice(row,parent,addr)["kind"]=="report"
