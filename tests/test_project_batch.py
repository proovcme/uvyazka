import sqlite3

import pytest

from uvyazka.core import Workspace, connection
from uvyazka.meeting_work import MeetingWork
from uvyazka.project_batch import BatchConflict, ProjectBatch
from uvyazka.project_registers import ProjectRegisters


@pytest.fixture
def project(tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    workspace = Workspace(tmp_path / "memory")
    workspace.create_project("test", "Тест", files)
    return workspace


@pytest.fixture
def registers(project):
    registers = ProjectRegisters(project, "test")
    registers.save("correspondence", "Переписка",
                   [{"id": "subject", "label": "Тема"}, {"id": "summary", "label": "Саммари"}],
                   [{"id": "existing", "cells": ["Письмо", "Старое саммари"],
                     "source_path": "letter.pdf", "sources": [{"path": "letter.pdf"}]},
                    {"id": "other", "cells": ["Другое письмо", None]}])
    registers.save("objects", "Объекты", [{"id": "object", "label": "Объект"}],
                   [{"id": "building", "cells": ["Корпус А"]}])
    registers.replace_links("correspondence", "objects", [
        {"left_row": "other", "right_row": "building", "basis": "Существующая связь"}])
    return registers


def packet():
    return {"reason": "Зарегистрировать письмо с поручением",
            "rows": [{"register_id": "correspondence", "row_id": "existing",
                      "values": {"summary": "Новое саммари"}}],
            "tasks": [{"task_id": "act-letter", "values": {"name": "Проверить комплект", "owner": "ГИП"}}],
            "links": [
                {"left_register": "meeting-actions", "left_row": "act-letter", "right_register": "correspondence",
                 "right_row": "existing", "basis": "Поручение из письма"},
                {"left_register": "correspondence", "left_row": "existing", "right_register": "objects",
                 "right_row": "building", "basis": "Указан в письме"},
            ]}


def test_preview_apply_and_retry_preserve_unmentioned_data(project, registers):
    batch = ProjectBatch(project, "test")
    changes = packet()
    preview = batch.preview(changes)
    assert preview["counts"] == {"create": 3, "update": 1, "unchanged": 0}
    assert preview["rows"][0]["fields"] == [
        {"field": "summary", "label": "Саммари", "before": "Старое саммари", "after": "Новое саммари"}]
    assert preview["links"][0]["left_name"] == "Проверить комплект"
    assert preview["links"][0]["right_name"] == "Письмо"
    assert registers.record("correspondence", "existing")["row"]["cells"][1] == "Старое саммари"
    assert MeetingWork(project, "test").view()["tasks"] == []

    receipt = batch.apply(changes, preview["preview_token"], "request-1")
    assert receipt["written"] == {"rows": 1, "tasks": 1, "links": 2}
    assert batch.apply(changes, preview["preview_token"], "request-1") == receipt
    card = registers.record("correspondence", "existing")
    assert card["row"]["cells"] == ["Письмо", "Новое саммари"]
    assert card["row"]["source_path"] == "letter.pdf"
    assert card["row"]["sources"] == [{"path": "letter.pdf"}]
    assert len(registers.record("objects", "building")["related"]) == 2
    assert {(link["register_id"], link["row_id"]) for link in card["related"]} == {
        ("meeting-actions", "act-letter"), ("objects", "building")}
    work = MeetingWork(project, "test")
    assert len(work.view()["tasks"]) == len(work.history("act-letter")) == 1
    assert batch.preview(changes)["counts"] == {"create": 0, "update": 0, "unchanged": 4}

    edit = {"reason": "Уточнить срок", "tasks": [{"task_id": "act-letter", "values": {"due": "2026-07-14"}}]}
    draft = batch.preview(edit)
    with pytest.raises(BatchConflict, match="другого пакета"):
        batch.apply(edit, draft["preview_token"], "request-1")
    batch.apply(edit, draft["preview_token"], "request-2")
    task, = work.view()["tasks"]
    assert (task["owner"], task["due"], task["status"]) == ("ГИП", "2026-07-14", "open")
    assert work.history("act-letter")[0]["reason"] == "Уточнить срок"


def test_conflict_detects_changed_records_and_links_but_not_siblings(project, registers):
    batch = ProjectBatch(project, "test")
    changes = packet()
    preview = batch.preview(changes)
    unrelated = {"reason": "Уточнить другое письмо",
                 "rows": [{"register_id": "correspondence", "row_id": "other", "values": {"summary": "Другое"}}]}
    batch.apply(unrelated, batch.preview(unrelated)["preview_token"], "sibling")
    assert batch.preview(changes)["preview_token"] == preview["preview_token"]

    touch = {"reason": "Переименовать корпус", "rows": [
        {"register_id": "objects", "row_id": "building", "values": {"object": "Корпус Б"}}]}
    batch.apply(touch, batch.preview(touch)["preview_token"], "other-edit")
    with pytest.raises(BatchConflict, match="Повторите предпросмотр"):
        batch.apply(changes, preview["preview_token"], "stale")
    assert registers.record("correspondence", "existing")["row"]["cells"][1] == "Старое саммари"
    assert not MeetingWork(project, "test").view()["tasks"]

    preview = batch.preview(changes)
    link = {"reason": "Связать записи", "links": [{**changes["links"][1], "basis": "Другое основание"}]}
    batch.apply(link, batch.preview(link)["preview_token"], "link-edit")
    with pytest.raises(BatchConflict, match="Повторите предпросмотр"):
        batch.apply(changes, preview["preview_token"], "stale-link")
    assert not MeetingWork(project, "test").view()["tasks"]


def test_failure_during_link_write_rolls_back_rows_and_tasks(project, registers):
    batch = ProjectBatch(project, "test")
    changes = packet()
    preview = batch.preview(changes)
    with connection(project.db_path("test")) as db:
        db.execute("""create trigger fail_synthetic_link before insert on project_register_links
                      when NEW.right_register='objects' begin select raise(abort, 'synthetic error'); end""")
    with pytest.raises(sqlite3.IntegrityError, match="synthetic error"):
        batch.apply(changes, preview["preview_token"], "retryable")
    assert not MeetingWork(project, "test").view()["tasks"]
    assert not MeetingWork(project, "test").history("act-letter")
    card = registers.record("correspondence", "existing")
    assert card["row"]["cells"][1] == "Старое саммари"
    assert not card["related"]
    with connection(project.db_path("test")) as db:
        db.execute("drop trigger fail_synthetic_link")
    assert batch.apply(changes, preview["preview_token"], "retryable")["written"]["links"] == 2


def test_task_only_batch_starts_from_empty_project_and_keeps_proposals(project):
    batch = ProjectBatch(project, "test")
    changes = {"reason": "Задача руководителя", "tasks": [{"task_id": "act-first", "values": {"name": "Открыть архив"}}]}
    preview = batch.preview(changes)
    assert ProjectRegisters(project, "test").list()["registers"] == []
    batch.apply(changes, preview["preview_token"], "first")
    work = MeetingWork(project, "test")
    proposal = work.propose({"name": "Черновик"}, origin="human")
    second = {"reason": "Уточнение поручения", "tasks": [{"task_id": "act-first", "values": {"status": "done"}}]}
    batch.apply(second, batch.preview(second)["preview_token"], "second")
    assert work.view()["proposals"][0]["id"] == proposal["id"]
    assert work.view()["tasks"][0]["status"] == "done"
