"""Import selected meeting materials and run optional local speech recognition."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
from importlib.util import find_spec
import json
import os
import re
from pathlib import Path
from shutil import which
from tempfile import NamedTemporaryFile
import threading
from uuid import NAMESPACE_URL, uuid5

from .core import connection, digest, encode, now
from .ingest import scan
from .meeting_minutes import propose_literal_tasks
from .meeting_work import MATERIAL_KINDS, MeetingWork, _clean_date, _present
from .readers import SUPPORTED

RECORDINGS = {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".mp4", ".webm", ".mkv", ".mov"}
FOLDER = "Материалы совещаний"
IMPORT_SCHEMA = """
create table if not exists meeting_imports(
 id text primary key, source_path text not null, state text not null,
 payload text not null, updated_at text not null);
"""


def audio_available():
    return bool(which("ffmpeg") and find_spec("gigaam") and find_spec("torch"))


class MeetingMaterials:
    def __init__(self, workspace):
        self.workspace = workspace
        self.worker_lock = threading.Lock()
        self.scheduled = set()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="meeting-audio")

    def active(self):
        with self.worker_lock:
            return bool(self.scheduled)

    def register(self, project_id, doc_id, sha256, topic="", meeting_date="", kind="Протокол"):
        work = MeetingWork(self.workspace, project_id)
        record = work.register_source(doc_id, sha256, topic, meeting_date, kind)
        doc, _ = self.workspace.source_record(project_id, doc_id)
        record["index_status"] = doc["index_status"]
        record["suggestions"] = propose_literal_tasks(work, record, topic)
        return record

    def telemost(self, project_id, meeting_id, topic="", meeting_date=""):
        """Index just the exported subtitles of one meeting inside this project."""
        if not isinstance(meeting_id, str) or not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9]{6}", meeting_id):
            raise ValueError("Укажите номер встречи из архива Телемоста")
        _clean_date(meeting_date)
        if not isinstance(topic, str) or len(topic) > 250:
            raise ValueError("Уточните тему встречи")
        root = self.workspace.source_roots(project_id)[""].resolve(strict=True)
        relative = f"telemost-mcp/Архив/{meeting_id}/Субтитры.srt"
        path = root / relative
        if path.resolve() != path or not path.is_file():
            raise ValueError("Субтитры этой встречи не найдены в проекте. Выберите файл SRT вручную.")
        return self._index(project_id, relative, topic.strip() or "Телемост · " + meeting_id, meeting_date, "Телемост")

    def _base(self, project_id):
        root = Path(self.workspace.project(project_id)["source_root"]).resolve(strict=True)
        target = root / FOLDER
        if target.resolve() == target:
            target.mkdir(exist_ok=True)
        if not target.is_dir() or target.resolve() != target:
            raise ValueError("Папка материалов совещаний должна находиться внутри папки проекта.")
        return root, target

    def receive(self, project_id, filename, length, stream, topic="", meeting_date="", kind="Протокол"):
        ext = Path(filename).suffix.lower()
        if (not filename or len(filename) > 160 or filename[0] in ".~" or filename.endswith((" ", "."))
            or any(c in filename for c in '\\/:*?"<>|') or any(ord(c) < 32 for c in filename)):
            raise ValueError("Укажите обычное имя файла материала совещания.")
        if ext not in SUPPORTED | RECORDINGS:
            raise ValueError("Формат материала совещания не поддерживается.")
        if type(length) is not int or not 1 <= length <= (512 if ext in RECORDINGS else 64) * 1024 * 1024:
            raise ValueError("Файл пуст или превышает допустимый размер.")
        if ext in RECORDINGS and not audio_available():
            raise ValueError("Для записи подключите GigaAM и FFmpeg или добавьте готовую TXT-расшифровку.")
        _clean_date(meeting_date)
        if len(topic) > 250 or kind not in MATERIAL_KINDS:
            raise ValueError("Уточните тему и вид материала совещания.")
        if ext in RECORDINGS and kind in {"Телемост", "Teams"}:
            raise ValueError("Укажите готовую расшифровку или выберите вид «Расшифровка» для записи.")
        root, target = self._base(project_id)
        checksum = hashlib.sha256()
        with NamedTemporaryFile(dir=target, prefix=".meeting-", delete=False) as staging:
            temporary = Path(staging.name)
        try:
            with temporary.open("wb") as staging:
                remainder = length
                while remainder:
                    piece = stream.read(min(remainder, 1024 * 1024))
                    if not piece:
                        raise ValueError("Загрузка файла прервалась. Выберите его повторно.")
                    checksum.update(piece)
                    staging.write(piece)
                    remainder -= len(piece)
            sha = checksum.hexdigest()
            folder = target / sha[:24]
            folder.mkdir(exist_ok=True)
            destination = folder / filename
            if destination.resolve() != destination:
                raise ValueError("Материал должен оставаться в папке проекта.")
            try:
                os.link(temporary, destination)
            except FileExistsError:
                if digest(destination) != sha:
                    raise ValueError("Имя уже занято другим файлом в папке материалов.")
        finally:
            temporary.unlink(missing_ok=True)
        relative = destination.relative_to(root).as_posix()
        if ext in RECORDINGS:
            return self._queue(project_id, relative, sha, topic, meeting_date)
        return self._index(project_id, relative, topic, meeting_date, kind)

    def _index(self, project_id, relative, topic, meeting_date, kind):
        scan(self.workspace, project_id, 1, source_alias="", relative_prefix=relative)
        doc_id = uuid5(NAMESPACE_URL, project_id + "/" + relative).hex
        doc, _ = self.workspace.source_record(project_id, doc_id)
        if not doc["sha256"]:
            raise ValueError("Не удалось определить версию материала встречи.")
        return self.register(project_id, doc_id, doc["sha256"], topic, meeting_date, kind)

    def _queue(self, project_id, relative, sha, topic, meeting_date):
        job_id = hashlib.sha256(f"{relative}/{sha}".encode()).hexdigest()
        values = {"sha256": sha, "topic": topic, "date": meeting_date}
        with connection(self.workspace.db_path(project_id)) as db:
            db.executescript(IMPORT_SCHEMA)
            db.execute("insert or ignore into meeting_imports values(?,?, 'queued',?,?)", (job_id, relative, encode(values), now()))
        return self.retry(project_id, job_id, only_queued=True)

    def jobs(self, project_id):
        with connection(self.workspace.db_path(project_id), readonly=True) as db:
            if not _present(db, "meeting_imports"):
                return []
            return [dict(json.loads(row["payload"]), id=row["id"], state=row["state"], name=Path(row["source_path"]).name)
                    for row in db.execute("select * from meeting_imports order by updated_at desc limit 20")]

    def retry(self, project_id, job_id, only_queued=False):
        key = project_id, job_id
        with self.worker_lock:
            with connection(self.workspace.db_path(project_id)) as db:
                if not _present(db, "meeting_imports"):
                    raise ValueError("Запись совещания не найдена.")
                db.execute("begin immediate")
                row = db.execute("select state from meeting_imports where id=?", (job_id,)).fetchone()
                if row is None:
                    raise ValueError("Запись совещания не найдена.")
                state = row["state"]
                if key in self.scheduled or not (state == "queued" or not only_queued and state in {"failed", "running"}):
                    return {"job_id": job_id, "state": state}
                db.execute("update meeting_imports set state='queued',updated_at=? where id=?", (now(), job_id))
            self.scheduled.add(key)
            try:
                self.executor.submit(self._run, project_id, job_id)
            except RuntimeError:
                self.scheduled.remove(key)
                raise
        return {"job_id": job_id, "state": "queued"}

    def _run(self, project_id, job_id):
        try:
            with connection(self.workspace.db_path(project_id)) as db:
                claimed = db.execute("update meeting_imports set state='running',updated_at=? where id=? and state='queued'", (now(), job_id))
                if not claimed.rowcount:
                    return
                row = db.execute("select * from meeting_imports where id=?", (job_id,)).fetchone()
            data = json.loads(row["payload"])
            data.pop("error", None)
            try:
                from .transcription import transcribe
                root, folder = self._base(project_id)
                recording = (root / row["source_path"]).resolve(strict=True)
                if not recording.is_relative_to(folder) or digest(recording) != data["sha256"]:
                    raise ValueError("Запись изменилась. Добавьте её заново.")
                transcript = recording.with_name("Расшифровка — " + recording.name + ".txt")
                if not transcript.exists():
                    transcribe(recording, transcript, "cpu")
                data["result"] = self._index(project_id, transcript.relative_to(root).as_posix(), data["topic"],
                                             data["date"], "Расшифровка")
                state = "ready"
            except Exception as exc:
                data["error"] = str(exc)
                state = "failed"
            with connection(self.workspace.db_path(project_id)) as db:
                db.execute("update meeting_imports set state=?,payload=?,updated_at=? where id=?", (state, encode(data), now(), job_id))
        finally:
            with self.worker_lock:
                self.scheduled.discard((project_id, job_id))
