"""Project-scoped SQLite memory; source files are opened only for reading."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from typing import Any
from uuid import uuid4, uuid5, NAMESPACE_URL
from .units import UNITS, BASE_UNITS, UNIT_REVISION, resolve_unit, canonical_unit, base_value, number_text
from .findings import comparison_category

SCHEMA = "uvyazka.project.v1"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def encode(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def file_revision(stat: os.stat_result) -> tuple[int, ...]:
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def normalized(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value)).strip()


def default_home() -> Path:
    if os.environ.get("UVYAZKA_HOME"):
        return Path(os.environ["UVYAZKA_HOME"]).expanduser().resolve()
    return (Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "uvyazka").resolve()


@contextmanager
def connection(path: Path, *, readonly: bool = False):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=30) if readonly else sqlite3.connect(path, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("pragma foreign_keys=on")
    db.create_function("casefold", 1, lambda s: str(s or "").casefold(), deterministic=True)
    try:
        with db:
            yield db
    finally:
        db.close()


PROJECT_SQL = """
create table metadata(key text primary key,value text not null);
create table documents(doc_id text primary key,relative_path text unique not null,
 extension text not null,sha256 text,size_bytes integer,mtime_ns integer,
 page_count integer,index_status text not null,parser_revision text,error text,
 revision_status text not null default 'unconfirmed');
create table document_versions(doc_id text not null,sha256 text not null,
 parser_revision text not null,recorded_at text not null,
 primary key(doc_id,sha256,parser_revision));
create table pages(doc_id text not null,sha256 text not null,parser_revision text not null,page_number integer not null,
 text text not null,locator text not null,low_text integer not null,
 primary key(doc_id,sha256,parser_revision,page_number));
create table chunks(chunk_id integer primary key,doc_id text not null,
 sha256 text not null,page_number integer not null,part integer not null,text text not null);
create virtual table chunk_fts using fts5(text,tokenize='unicode61 remove_diacritics 2');
create table facts(fact_id text not null,revision integer not null,fact_group text not null,
 payload text not null,active integer not null,primary key(fact_id,revision));
create unique index active_fact on facts(fact_id) where active=1;
create table checks(check_id text primary key,status text not null,payload text not null);
create table events(event_id integer primary key,created_at text not null,kind text not null,payload text not null);
create table requests(request_id text primary key,payload_hash text not null,result text not null);
create index chunk_location on chunks(doc_id,page_number);
"""


class Workspace:
    def __init__(self, home: str | Path | None = None):
        self.home = Path(home).expanduser().resolve() if home else default_home()
        self.home.mkdir(parents=True, exist_ok=True)
        self.registry = self.home / "registry.sqlite3"
        with connection(self.registry) as db:
            db.execute("create table if not exists projects(project_id text primary key,name text not null,location text not null,source_root text not null,created_at text not null)")
            db.execute("""create table if not exists archived_projects(
                       project_id text primary key references projects(project_id),
                       archived_at text not null)""")

    @staticmethod
    def valid_id(project_id: str) -> None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", project_id or ""):
            raise ValueError("project_id: 1–64 lowercase Latin letters, digits, hyphens or underscores")
        if project_id.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *("COM" + str(n) for n in range(1, 10)), *("LPT" + str(n) for n in range(1, 10))}:
            raise ValueError("Reserved project_id")

    def project(self, project_id: str) -> dict:
        self.valid_id(project_id)
        with connection(self.registry, readonly=True) as db:
            row = db.execute("select * from projects where project_id=?", (project_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown project_id: " + project_id)
        return dict(row)

    def db_path(self, project_id: str) -> Path:
        self.project(project_id)
        return self.home / "projects" / project_id / "project.sqlite3"

    def create_project(self, project_id: str, name: str, source_root: str | Path, location: str = "") -> dict:
        self.valid_id(project_id)
        root = Path(source_root).expanduser().resolve(strict=True)
        if not root.is_dir() or not name.strip():
            raise ValueError("A source directory and nonempty project name are required")
        if self.home == root or self.home.is_relative_to(root):
            raise ValueError("State directory must be outside the source directory")
        with connection(self.registry) as db:
            db.execute("begin immediate")
            self._create_project(db, project_id, name, root, location)
        return self.project(project_id)

    def _create_project(self, registry, project_id, name, root, location=""):
        if registry.execute("select 1 from projects where project_id=?", (project_id,)).fetchone():
            raise ValueError("Project ID already exists")
        folder = self.home / "projects" / project_id
        folder.mkdir(parents=True, exist_ok=False)
        with connection(folder / "project.sqlite3") as db:
            db.executescript(PROJECT_SQL)
            db.executemany("insert into metadata values (?,?)", [("schema", SCHEMA), ("source_root", str(root)), ("snapshot_created", now()), ("approval_status", "unconfirmed")])
        registry.execute("insert into projects values (?,?,?,?,?)", (project_id, name.strip(), location, str(root), now()))

    def ensure_folder_project(self, source_root, name="", project_id=None):
        """One registry transaction makes UI/MCP folder registration converge."""
        if not isinstance(name, str):
            raise ValueError("Project name must be text")
        if not isinstance(source_root, (str, Path)) or not str(source_root).strip():
            raise ValueError("Explicit source_root required")
        if not Path(source_root).expanduser().is_absolute():
            raise ValueError("Absolute source_root required; UI and MCP may have different working directories")
        root = Path(source_root).expanduser().resolve(strict=True)
        if not root.is_dir() or self.home == root or self.home.is_relative_to(root):
            raise ValueError("Choose a source directory outside the state directory's ancestors")
        if project_id is not None:
            self.valid_id(project_id)
        name = name.strip() or root.name or "Project"
        if len(name) > 200:
            raise ValueError("Project name exceeds 200 characters")
        key = os.path.normcase(str(root))
        with connection(self.registry) as db:
            db.execute("begin immediate")
            rows = db.execute("select * from projects").fetchall()
            existing = next((r for r in rows if os.path.normcase(str(Path(r["source_root"]).resolve())) == key), None)
            if existing:
                if project_id is not None and project_id != existing["project_id"]:
                    raise ValueError("Folder already belongs to project " + existing["project_id"])
                if db.execute("select 1 from archived_projects where project_id=?", (existing["project_id"],)).fetchone():
                    raise ValueError("Проект в архиве. Восстановите его в разделе «Управление проектами».")
                return {"project": dict(existing), "reused": True}
            project_id = project_id or "project-" + uuid4().hex[:12]
            self._create_project(db, project_id, name, root)
        return {"project": self.project(project_id), "reused": False}

    def list_projects(self, *, include_status: bool = True) -> dict:
        with connection(self.registry, readonly=True) as db:
            rows = [dict(r) for r in db.execute(
                """select p.* from projects p left join archived_projects a using(project_id)
                   where a.project_id is null order by p.created_at,p.project_id""")]
        result = []
        for row in rows:
            item = {k: row[k] for k in ("project_id", "name", "location")}
            item["id"] = item["project_id"]
            if not include_status:
                result.append(item)
                continue
            try:
                status = self.project_status(row["project_id"])
                item.update(status="ready", counts=status["counts"], questions=status["questions"], snapshot_created=status["snapshot"]["snapshot_created"])
            except (OSError, sqlite3.Error, ValueError) as exc:
                item.update(status="unavailable", error=str(exc))
            result.append(item)
        return {"projects": result, "default_project": rows[0]["project_id"] if rows else None}

    def project_directory(self) -> dict:
        with connection(self.registry, readonly=True) as db:
            rows = db.execute("""select p.project_id as id,p.name,p.location,a.archived_at from projects p
                                 left join archived_projects a using(project_id)
                                 order by p.created_at,p.project_id""")
            return {"projects": [dict(row) for row in rows]}

    def set_projects_archived(self, project_ids, archived: bool) -> dict:
        if not isinstance(project_ids, list) or not 1 <= len(project_ids) <= 500 or type(archived) is not bool:
            raise ValueError("Выберите от 1 до 500 проектов и действие")
        for project_id in project_ids:
            if not isinstance(project_id, str):
                raise ValueError("Некорректный идентификатор проекта")
            self.valid_id(project_id)
        ids = list(dict.fromkeys(project_ids))
        with connection(self.registry) as db:
            db.execute("begin immediate")
            known = {row[0] for row in db.execute("select project_id from projects")}
            if not set(ids).issubset(known):
                raise ValueError("Один из проектов не найден. Обновите список проектов.")
            if archived:
                timestamp = now()
                db.executemany("insert or ignore into archived_projects values (?,?)",
                               [(project_id, timestamp) for project_id in ids])
            else:
                db.executemany("delete from archived_projects where project_id=?", [(project_id,) for project_id in ids])
        return self.project_directory()

    def source_roots(self, project_id: str, *, _db=None) -> dict[str, Path]:
        primary = Path(self.project(project_id)["source_root"])
        with (connection(self.db_path(project_id), readonly=True) if _db is None else nullcontext(_db)) as db:
            if not db.execute("select 1 from sqlite_master where name='linked_source_folders'").fetchone():
                return {"": primary}
            linked = {row["alias"]: Path(row["source_root"]) for row in
                      db.execute("select alias,source_root from linked_source_folders order by alias")}
        return {"": primary, **linked}

    def link_source_folder(self, project_id: str, alias: str, source_root: str, *, _managed_cde=False) -> dict:
        self.valid_id(alias)
        path = Path(source_root).expanduser()
        if not path.is_absolute():
            raise ValueError("An absolute source_root is required")
        root = path.resolve(strict=True)
        managed = (_managed_cde and alias.startswith("cde-") and
                   root == self.db_path(project_id).parent / "cde" / alias)
        if not root.is_dir() or (root.is_relative_to(self.home) and not managed) or self.home.is_relative_to(root):
            raise ValueError("Choose a source folder outside the project state")
        with connection(self.db_path(project_id)) as db:
            db.execute("begin immediate")
            roots = self.source_roots(project_id, _db=db)
            if alias in roots:
                if roots[alias] != root:
                    raise ValueError("Source alias is already in use for another folder")
                return {"alias": alias, "source_root": str(root), "reused": True}
            if any(root.is_relative_to(existing) or existing.is_relative_to(root)
                   for existing in roots.values()):
                raise ValueError("Linked source folders must not overlap")
            if any(item.name.casefold() == alias.casefold() for item in roots[""].iterdir()):
                raise ValueError("Source alias collides with a primary folder or file")
            if db.execute("select 1 from documents where casefold(relative_path)=? or"
                          " substr(casefold(relative_path),1,?)=?",
                          (alias.casefold(), len(alias) + 1, alias.casefold() + "/")).fetchone():
                raise ValueError("Source alias collides with registered documents")
            db.execute("create table if not exists linked_source_folders("
                       "alias text primary key, source_root text unique not null)")
            db.execute("insert into linked_source_folders values (?,?)", (alias, str(root)))
        return {"alias": alias, "source_root": str(root), "reused": False}

    def project_status(self, project_id: str) -> dict:
        project = self.project(project_id)
        with connection(self.db_path(project_id), readonly=True) as db:
            meta = dict(db.execute("select key,value from metadata"))
            counts = {t: db.execute("select count(*) from " + t).fetchone()[0] for t in ("documents", "chunks", "checks")}
            counts["pages"] = db.execute("select count(*) from pages p join documents d on d.doc_id=p.doc_id and d.sha256=p.sha256 and d.parser_revision=p.parser_revision where d.index_status='text_indexed'").fetchone()[0]
            counts["facts"] = db.execute("select count(*) from facts where active=1").fetchone()[0]
            coverage = {r[0]: r[1] for r in db.execute("select index_status,count(*) from documents group by index_status")}
            reading_counts = dict(db.execute("select 'low_text_blocks',count(*) from pages p join documents d on d.doc_id=p.doc_id and d.sha256=p.sha256 and d.parser_revision=p.parser_revision where p.low_text=1"))
            reading_counts.update(dict(db.execute("select 'ocr_pages',count(*) from pages p join documents d on d.doc_id=p.doc_id and d.sha256=p.sha256 and d.parser_revision=p.parser_revision where json_extract(p.locator,'$.extraction_method')='ocr'")))
            drawing_counts = {}
            if db.execute("select 1 from sqlite_master where name='drawing_records'").fetchone():
                drawing_counts = {r[0]: r[1] for r in db.execute(
                    "select kind,count(distinct id) from drawing_records group by kind")}
        reconciliation = self.get_reconciliation(project_id)
        from .project_summary import ProjectSummary
        automatic_summary = ProjectSummary(self,project_id).state()
        questions = sum(c["status"] != "matches" for c in reconciliation["checks"])
        return {"project": project, "snapshot": meta, "automatic_summary": automatic_summary, "counts": counts, "coverage": coverage, "questions": questions, "finding_counts": reconciliation["finding_counts"], "questions_semantics": "Legacy unresolved total; use finding_counts to distinguish discrepancies, questions and unchecked work.",
                "reading_work": {"counts": reading_counts, "resume_tool": "ocr_pdf_pages", "note": "Low text is a review signal, not proof of a scan; OCR pages still require visual review."},
                "drawing_work": {"counts": drawing_counts, "resume_tool": "get_drawing_measurements",
                                 "note": "Recorded work only; read records for source freshness, unresolved questions and revisions."},
                "limitations": ["Text indexing is not a complete numerical or engineering audit.", "Observations are unconfirmed; source metadata matches do not approve a revision.", "RVT/IFC extraction and scheduling have separate coverage; Selected PDF pages support local OCR via ocr_pdf_pages; OCR and automatic engineering acceptance remain separate."]}

    def source_record(self, project_id: str, doc_id: str, *, _db=None) -> tuple[dict, Path]:
        with (connection(self.db_path(project_id), readonly=True) if _db is None else nullcontext(_db)) as db:
            row = db.execute("select * from documents where doc_id=?", (doc_id,)).fetchone()
            uploaded = None
            if db.execute("select 1 from sqlite_master where name='uploaded_sources'").fetchone():
                uploaded = db.execute('select relative_path from uploaded_sources where doc_id=?',(doc_id,)).fetchone()
            roots = self.source_roots(project_id, _db=db)
        if row is None:
            raise ValueError("Unknown document in selected project")
        record = dict(row)
        root = roots[""].resolve()
        relative = record['relative_path']
        if uploaded:
            parent=self.db_path(project_id).parent.resolve();root=(parent/'uploads').resolve()
            if not root.is_relative_to(parent):raise ValueError('Upload directory is outside the project state')
            relative=uploaded['relative_path']
        else:
            alias, separator, nested = relative.partition("/")
            if separator and alias in roots:
                root, relative = roots[alias].resolve(), nested
        target = (root / relative).resolve()
        if target == root or not target.is_relative_to(root):
            raise ValueError("Source is outside the project's source root")
        return record, target

    def source_state(self, project_id: str, doc_id: str, *, full_hash: bool = False, _db=None) -> dict:
        record, target = self.source_record(project_id, doc_id, _db=_db)
        if not target.is_file():
            return {"status": "source_unavailable"}
        stat = target.stat()
        if (stat.st_size, stat.st_mtime_ns) != (record["size_bytes"], record["mtime_ns"]):
            return {"status": "needs_refresh"}
        if full_hash and digest(target) != record["sha256"]:
            return {"status": "needs_refresh"}
        return {"status": "content_hash_matches" if full_hash else "snapshot_metadata_matches", "note": "Source freshness is separate from revision acceptance."}

    def find_documents(self, project_id: str, query: str = "", limit: int = 20, offset: int = 0) -> dict:
        from .design_navigation import path_hints
        limit = max(1, min(int(limit), 50)); offset = max(0, int(offset))
        with connection(self.db_path(project_id), readonly=True) as db:
            total = db.execute("select count(*) from documents where casefold(relative_path) like casefold(?)", ("%" + query + "%",)).fetchone()[0]
            rows = [dict(r) for r in db.execute("select * from documents where casefold(relative_path) like casefold(?) order by relative_path limit ? offset ?", ("%" + query + "%", limit, offset))]
        for row in rows:
            row["navigation_hints"] = path_hints(row["relative_path"])
        return {"project_id": project_id, "documents": rows, "total": total, "offset": offset, "limit": limit, "next_offset": offset + len(rows) if offset + len(rows) < total else None}

    def search_project(self, project_id: str, query: str, limit: int = 6, doc_id: str | None = None) -> dict:
        terms = re.findall(r"\w+", query, re.UNICODE)[:12]
        if not terms:
            return {"project_id": project_id, "results": []}
        expression = " AND ".join('"' + term + '"*' for term in terms)
        sql = """select ch.doc_id,ch.sha256,ch.page_number,d.relative_path,d.parser_revision,
          snippet(chunk_fts,0,'[',']',' … ',40) snippet,bm25(chunk_fts) rank
          from chunk_fts join chunks ch on ch.chunk_id=chunk_fts.rowid
          join documents d on d.doc_id=ch.doc_id
          where chunk_fts match ? and d.index_status='text_indexed'"""
        args: list = [expression]
        if doc_id:
            sql += " and ch.doc_id=?"; args.append(doc_id)
        sql += " order by rank limit ?"; args.append(max(1, min(int(limit), 15)))
        with connection(self.db_path(project_id), readonly=True) as db:
            rows = [dict(r) for r in db.execute(sql, args)]
        for row in rows:
            row["freshness"] = self.source_state(project_id, row["doc_id"])["status"]
        return {"project_id": project_id, "results": rows, "retrieval": "SQLite FTS5 prefixes; no model or embeddings", "warning": "Open the source locator before accepting a number; a query is not a full source review."}

    def read_evidence(self, project_id: str, doc_id: str, page_number: int = 1, offset: int = 0, max_chars: int = 5000, sha256: str | None = None, parser_revision: str | None = None) -> dict:
        if page_number < 1 or offset < 0:
            raise ValueError("page_number >= 1 and offset >= 0 required")
        record, _ = self.source_record(project_id, doc_id)
        sha = sha256 or record["sha256"]
        parser = parser_revision or record["parser_revision"]
        with connection(self.db_path(project_id), readonly=True) as db:
            row = db.execute("select * from pages where doc_id=? and sha256=? and parser_revision=? and page_number=?", (doc_id, sha, parser, page_number)).fetchone()
        if row is None:
            raise ValueError("Page/block not indexed for this document version")
        end = offset + max(200, min(int(max_chars), 12000)); text = row["text"]
        freshness = self.source_state(project_id, doc_id)
        if sha != record["sha256"] or parser != record["parser_revision"]:
            freshness = {"status": "historical_snapshot", "note": "Original file may represent another version; cached text is retained."}
        return {"project_id": project_id, "doc_id": doc_id, "sha256": sha, "parser_revision": parser, "source_path": record["relative_path"], "page_number": page_number,
                "locator": json.loads(row["locator"]), "text": text[offset:end], "next_offset": end if end < len(text) else None, "low_text": bool(row["low_text"]), "freshness": freshness}

    def get_project_facts(self, project_id: str, group: str | None = None) -> dict:
        sql = "select payload from facts where active=1"; args = []
        if group:
            sql += " and fact_group=?"; args.append(group)
        with connection(self.db_path(project_id), readonly=True) as db:
            facts = [json.loads(r[0]) for r in db.execute(sql, args)]
        for fact in facts:
            states = {}
            for source in fact["sources"]:
                current, _ = self.source_record(project_id, source["doc_id"])
                states[source["doc_id"]] = "stale_version" if current["sha256"] != source["sha256"] or current["parser_revision"] != source.get("parser_revision", current["parser_revision"]) else self.source_state(project_id, source["doc_id"])["status"]
            fact["source_freshness"] = states
        return {"project_id": project_id, "facts": facts, "coverage": "Recorded observations only; not all numbers have been extracted or accepted."}

    def get_reconciliation(self, project_id: str, status: str | None = None) -> dict:
        sql = "select payload from checks"; args = []
        with connection(self.db_path(project_id), readonly=True) as db:
            checks = [json.loads(r[0]) for r in db.execute(sql, args)]
        facts = {f["id"]: f for f in self.get_project_facts(project_id)["facts"]}
        for check in checks:
            if any(facts.get(k, {}).get("revision") != rev or any(v not in ("snapshot_metadata_matches", "content_hash_matches") for v in facts.get(k, {}).get("source_freshness", {}).values()) for k, rev in check.get("fact_revisions", {}).items()):
                check.update(status="needs_review", stale_reason="An input observation or source changed")
        for check in checks:
            check["category"] = comparison_category(check)
        finding_counts = {key: sum(c["category"] == key for c in checks) for key in ("match", "discrepancy", "question", "unchecked")}
        if status:
            checks = [r for r in checks if r["status"] == status]
        return {"project_id": project_id, "checks": checks, "finding_counts": finding_counts, "scope": "Checks of recorded comparable observations; not a complete engineering audit."}

    def get_evidence_chain(self, project_id: str, fact_id: str) -> dict:
        facts = self.get_project_facts(project_id)["facts"]
        fact = next((f for f in facts if f["id"] == fact_id), None)
        if not fact:
            raise ValueError("Unknown observation in selected project")
        with connection(self.db_path(project_id), readonly=True) as db:
            history = [json.loads(r[0]) for r in db.execute("select payload from facts where fact_id=? order by revision", (fact_id,))]
        return {"project_id": project_id, "fact": fact, "history": history, "checks": [c for c in self.get_reconciliation(project_id)["checks"] if fact_id in c["fact_ids"]]}

    def record_observations(self, project_id: str, observations: list[dict], request_id: str) -> dict:
        """Append source-backed, unapproved observations; retry is idempotent."""
        return self._record_observations(project_id, observations, request_id)

    def _record_observations(self, project_id, observations, request_id, *, transaction=None):
        if not request_id or len(request_id) > 128 or not 1 <= len(observations) <= 40:
            raise ValueError("request_id and a batch of 1–40 observations are required")
        if len(encode(observations)) > 100000:
            raise ValueError("Observation batch exceeds 100000 characters")
        fingerprint = hashlib.sha256(encode(observations).encode()).hexdigest()
        with (connection(self.db_path(project_id)) if transaction is None else nullcontext(transaction)) as db:
            if transaction is None:
                db.execute("begin immediate")
            previous = db.execute("select * from requests where request_id=?", (request_id,)).fetchone()
            if previous:
                if previous["payload_hash"] != fingerprint:
                    raise ValueError("request_id was already used with different data")
                return json.loads(previous["result"])
            saved = []; seen = set()
            for item in observations:
                for key in ("name", "group", "unit", "basis", "raw_value", "sources"):
                    if not item.get(key):
                        raise ValueError("Observation requires " + key)
                if "value" not in item:
                    raise ValueError("Observation requires value (null means unknown)")
                if item.get("revision_approved") or item.get("status") not in (None, "source_observation"):
                    raise ValueError("This tool cannot approve an engineering value")
                fact_id = str(item.get("id") or uuid4())
                if not re.fullmatch(r"[\w.-]{1,80}", fact_id) or fact_id in seen:
                    raise ValueError("Invalid or duplicate observation ID")
                seen.add(fact_id)
                old = db.execute("select * from facts where fact_id=? and active=1", (fact_id,)).fetchone()
                if old and (not item.get("correction_reason") or item.get("expected_revision") != old["revision"]):
                    raise ValueError("Correction requires reason and current expected_revision")
                sources = json.loads(encode(item["sources"]))
                if not isinstance(sources, list) or not 1 <= len(sources) <= 8:
                    raise ValueError("1–8 exact source locators required")
                for source in sources:
                    record, _ = self.source_record(project_id, source["doc_id"])
                    if source.get("sha256") != record["sha256"] or self.source_state(project_id, source["doc_id"], full_hash=True)["status"] != "content_hash_matches":
                        raise ValueError("Source changed; refresh and reread before recording")
                    if source.get("parser_revision", record["parser_revision"]) != record["parser_revision"]:
                        raise ValueError("Extraction changed; reread the source block")
                    source["parser_revision"] = record["parser_revision"]
                    evidence = self.read_evidence(project_id, source["doc_id"], int(source["page_number"]), max_chars=12000)
                    # Exact literal evidence is required, but its semantic interpretation remains unapproved.
                    with connection(self.db_path(project_id), readonly=True) as read:
                        text = read.execute("select text from pages where doc_id=? and sha256=? and parser_revision=? and page_number=?", (source["doc_id"], source["sha256"], source["parser_revision"], int(source["page_number"]))).fetchone()[0]
                    literal = normalized(item["raw_value"])
                    haystack = normalized(text)
                    found = bool(re.search(r"(?<![\d.,])" + re.escape(literal) + r"(?![\d.,])", haystack)) if re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?", literal) else literal in haystack
                    if not found:
                        raise ValueError("raw_value must occur in every cited page/block")
                    if source.get("sheet") and source["sheet"] != evidence["locator"].get("sheet"):
                        raise ValueError("Source sheet does not match the block")
                revision = old["revision"] + 1 if old else 1
                fact = {k: v for k, v in item.items() if k not in {"expected_revision", "revision_approved", "status"}}
                fact.update(id=fact_id, project_id=project_id, revision=revision, status="source_observation", revision_approved=False, recorded_at=now(), sources=sources)
                if old:
                    db.execute("update facts set active=0 where fact_id=?", (fact_id,))
                    for row in db.execute("select * from checks").fetchall():
                        check = json.loads(row["payload"])
                        if fact_id in check["fact_ids"]:
                            check.update(status="needs_review", stale_reason="Observation corrected")
                            db.execute("update checks set status=?,payload=? where check_id=?", ("needs_review", encode(check), row["check_id"]))
                db.execute("insert into facts values (?,?,?,?,1)", (fact_id, revision, fact["group"], encode(fact)))
                db.execute("insert into events(created_at,kind,payload) values (?,?,?)", (now(), "observation_corrected" if old else "observation_recorded", encode(fact)))
                saved.append({"id": fact_id, "revision": revision})
            result = {"project_id": project_id, "observations": saved, "status": "source_observation", "note": "Recording evidence does not accept the engineering interpretation."}
            db.execute("insert into requests values (?,?,?)", (request_id, fingerprint, encode(result)))
        return result

    def compare_facts(self, project_id: str, first_id: str, second_id: str, tolerance: str = "0") -> dict:
        if first_id == second_id:
            raise ValueError("Choose two distinct observations")
        facts = {f["id"]: f for f in self.get_project_facts(project_id)["facts"]}
        if first_id not in facts or second_id not in facts:
            raise ValueError("Both observation IDs must belong to the selected project")
        a, b = facts[first_id], facts[second_id]
        result = compare_quantity(a, b, tolerance)
        if any(v not in ("snapshot_metadata_matches", "content_hash_matches") for f in (a, b) for v in f["source_freshness"].values()):
            result = {"status": "needs_review", "explanation": "A source is stale or unavailable"}
        check = {"id": str(uuid4()), "project_id": project_id, "title": a["name"] + " ↔ " + b["name"], "fact_ids": [first_id, second_id], "fact_revisions": {f["id"]: f["revision"] for f in (a, b)},
                 "sources": a["sources"] + b["sources"], "created_at": now(), **result}
        with connection(self.db_path(project_id)) as db:
            db.execute("insert into checks values (?,?,?)", (check["id"], check["status"], encode(check)))
        return check





def compare_quantity(a: dict, b: dict, tolerance: str = "0") -> dict:
    for key in ("entity", "property", "basis", "revision_set"):
        if not a.get(key) or not b.get(key):
            return {"status": "not_comparable", "explanation": "Missing semantic field: " + key}
        if a[key] != b[key]:
            return {"status": "question", "explanation": "Different " + key}
    if a.get("specification") != b.get("specification"):
        return {"status": "question", "explanation": "Different material/size/specification"}
    if a.get("value") is None or b.get("value") is None:
        return {"status": "not_comparable", "explanation": "Missing value is not zero"}
    ua, ub = resolve_unit(a.get("unit")), resolve_unit(b.get("unit"))
    if not ua or not ub or ua[0] != ub[0]:
        return {"status": "not_comparable", "explanation": "Units need an explicit compatible conversion"}
    try:
        av, bv = Decimal(str(a["value"])), Decimal(str(b["value"]))
        tol = Decimal(tolerance)
        if not all(v.is_finite() for v in (av, bv, tol)) or tol < 0:
            raise ValueError("Finite values and nonnegative tolerance required")
        if any(len(v.as_tuple().digits) > 128 or abs(v.as_tuple().exponent) > 1000 for v in (av, bv, tol)):
            raise ValueError("Decimal exceeds supported precision/exponent bounds")
        delta = base_value(bv, b["unit"]) - base_value(av, a["unit"])
    except (InvalidOperation, TypeError) as exc:
        raise ValueError("Values and tolerance must be decimal strings") from exc
    return {"status": "matches" if abs(delta) <= Fraction(tol) else "question", "difference": number_text(delta),
            "difference_exact": str(delta), "unit_revision": UNIT_REVISION,
            "compared_units": [canonical_unit(a["unit"]), canonical_unit(b["unit"])],
            "base_dimension": ua[0], "base_unit": BASE_UNITS[ua[0]], "tolerance": str(tol),
            "explanation": "Compared with explicit units and semantic scope. This is not engineering acceptance."}
