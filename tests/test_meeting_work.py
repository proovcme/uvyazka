from io import BytesIO
from pathlib import Path
import json
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest

from uvyazka.core import Workspace
from uvyazka.dashboard import make_handler
from uvyazka.meeting_materials import MeetingMaterials
from uvyazka.meeting_work import MeetingConflict, MeetingWork
from uvyazka.project_registers import ProjectRegisters


def project(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    workspace = Workspace(tmp_path / "state")
    workspace.create_project("test", "Тест", source)
    return workspace, source


def spreadsheet(due, status="нет"):
    from openpyxl import Workbook
    book = Workbook()
    sheet = book.active
    sheet.title = "Протокол"
    sheet.append(["№COR", "Наименование", "Ответственный", "Срок", "Согласован всеми сторонами"])
    sheet.append(["COR 12", "Передать ведомость", "Подрядчик", due, status])
    content = BytesIO()
    book.save(content)
    return content.getvalue()


def test_protocol_update_is_confirmed_once_and_retains_previous_source(tmp_path):
    workspace, _ = project(tmp_path)
    materials = MeetingMaterials(workspace)
    work = MeetingWork(workspace, "test")

    def receive(name, data):
        return materials.receive("test", name, len(data), BytesIO(data))

    first_bytes = spreadsheet("01.12.2026")
    first = receive("Первый.xlsx", first_bytes)
    assert first["suggestions"]["proposed"] == 1
    assert receive("Копия.xlsx", first_bytes)["id"] == first["id"]
    assert work.view()["protocol_count"] == 1
    assert not work.view()["tasks"]
    draft = work.view()["proposals"][0]
    work.decide(draft["id"], "accepted")
    work.decide(draft["id"], "accepted")
    assert work.view()["tasks"][0]["due"] == "2026-12-01"

    second = receive("Второй.xlsx", spreadsheet("01.12.2026\n05.12.2026", "да"))
    assert second["suggestions"]["proposed"] == 1
    revision = work.view()["proposals"][0]
    assert revision["before"]["due"] == "2026-12-01"
    assert revision["after"]["due"] == "2026-12-05"
    assert revision["after"]["status"] == "agreed"
    work.decide(revision["id"], "accepted", {**revision["after"], "agenda": True})
    current, = work.view()["tasks"]
    assert current["id"] == draft["task_id"] and current["due"] == "2026-12-05"
    assert current["agenda"] is True
    assert work.history(current["id"])[0]["suggested"]["agenda"] is False
    records = ProjectRegisters(workspace, "test")
    card = records.record("meeting-actions", current["id"])
    assert {row["row_id"] for row in card["related"]} == {first["id"], second["id"]}
    assert records.evidence("meeting-actions", current["id"], 0)["locator"]["row"] == 2


def test_stale_material_and_concurrent_task_edit_cannot_be_approved(tmp_path):
    workspace, _ = project(tmp_path)
    materials = MeetingMaterials(workspace)
    work = MeetingWork(workspace, "test")
    payload = spreadsheet("01.12.2026")
    result = materials.receive("test", "Первый.xlsx", len(payload), BytesIO(payload))
    draft = work.view()["proposals"][0]
    _, path = workspace.source_record("test", result["doc_id"])
    path.write_bytes(payload + b"changed")
    with pytest.raises(MeetingConflict, match="Файл изменился"):
        work.decide(draft["id"], "accepted")
    assert not work.view()["tasks"]
    manual = work.propose({"name":"Задача"}, origin="human")
    work.decide(manual["id"], "accepted")
    before, = work.view()["tasks"]
    changes = [work.propose({"name":"Задача", "owner": owner}, before["id"], origin="human", task_version=before["version"])
               for owner in ("РП", "ГИП")]
    work.decide(changes[0]["id"], "accepted")
    with pytest.raises(MeetingConflict, match="Поручение изменилось"):
        work.decide(changes[1]["id"], "accepted")


def test_local_dashboard_registers_transcripts_and_guards_writes(tmp_path):
    from http.server import ThreadingHTTPServer
    workspace, source = project(tmp_path)
    with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(workspace)) as http:
        thread = threading.Thread(target=http.serve_forever)
        thread.start()
        try:
            base = f"http://127.0.0.1:{http.server_port}"
            with urlopen(base + "/api/meetings/runtime") as resp:
                token = json.load(resp)["write_token"]
            data = "[00:00:04] Обсудили передачу ведомости".encode()
            query = urlencode({"project_id":"test", "filename":"Встреча.txt", "kind":"Расшифровка"})
            url = base + "/api/meetings/upload?" + query
            with pytest.raises(HTTPError) as error:
                urlopen(Request(url, data=data, headers={"Content-Type":"application/octet-stream"}))
            assert error.value.code == 403
            with urlopen(Request(url, data=data, headers={"X-Uvyazka-Token":token,"Content-Type":"application/octet-stream"})) as resp:
                review = json.load(resp)
            assert review["index_status"] == "text_indexed" and review["suggestions"]["proposed"] == 0
            assert (source / "Материалы совещаний").is_dir()
            with urlopen(base + "/api/meetings/work?project_id=test") as resp:
                assert json.load(resp)["protocol_count"] == 1
        finally:
            http.shutdown()
            thread.join()


def test_recordings_in_two_projects_are_processed_in_order(tmp_path, monkeypatch):
    workspace, _ = project(tmp_path)
    source = tmp_path / "another"
    source.mkdir()
    workspace.create_project("another", "Другой проект", source)
    first_started = threading.Event()
    release_first = threading.Event()

    def fake_transcription(recording, output, device):
        if recording.name == "Первый.webm":
            first_started.set()
            assert release_first.wait(5)
        Path(output).write_text("[00:00:00.000–00:00:04.000] Текст встречи", encoding="utf-8")

    monkeypatch.setattr("uvyazka.meeting_materials.audio_available", lambda: True)
    monkeypatch.setattr("uvyazka.transcription.transcribe", fake_transcription)
    materials = MeetingMaterials(workspace)
    try:
        materials.receive("test", "Первый.webm", 1, BytesIO(b"a"))
        assert first_started.wait(5)
        materials.receive("another", "Второй.webm", 1, BytesIO(b"b"))
        assert materials.jobs("another")[0]["state"] == "queued"
        release_first.set()
        deadline = time.monotonic() + 5
        while materials.active() and time.monotonic() < deadline:
            time.sleep(.025)
        for project_id in ("test", "another"):
            job, = materials.jobs(project_id)
            assert job["state"] == "ready", job
            assert job["result"]["index_status"] == "text_indexed"
            assert MeetingWork(workspace, project_id).view()["protocol_count"] == 1
    finally:
        release_first.set()
        materials.executor.shutdown(wait=True)
