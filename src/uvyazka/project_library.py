"""Object drill-down. Resolve only stored references within the selected project."""
import hashlib
import json
from pathlib import Path, PurePosixPath

from .core import connection
from .project_document_navigation import object_document_items


def _mirrors(workspace, project_id, roots):
    config = workspace.db_path(project_id).with_name("document-mirrors.json")
    if not config.is_file():
        return {}
    configured = json.loads(config.read_text(encoding="utf-8-sig"))
    return {key: Path(path).resolve() for key, path in configured.items()
            if key and key in roots and Path(path).is_absolute() and Path(path).is_dir()}


def _inside(root, name):
    if not root or not name or "\\" in name or ":" in name or ".." in PurePosixPath(name).parts:
        return None
    try:
        path = (root / name).resolve()
        if path.is_relative_to(root) and path.is_file():
            return path
    except (OSError, ValueError):
        pass
    return None


def _locate(relative, roots, mirrors):
    alias, _, name = relative.partition("/")
    if not alias or alias not in roots:
        return _inside(roots[""], relative), False
    original = _inside(roots[alias], name)
    if original:
        return original, False
    return _inside(mirrors.get(alias), name), True


def _validated(path, expected):
    if path and path.suffix.lower() == ".pdf" and expected:
        try:
            data = path.read_bytes()
        except OSError:
            return None
        if hashlib.sha256(data).hexdigest() == expected:
            return data
    return None


def mirror_pdf(workspace, project_id, doc):
    """Only for an unavailable indexed original. The caller checks the requested hash."""
    roots = workspace.source_roots(project_id)
    alias, _, name = doc["relative_path"].partition("/")
    root = _mirrors(workspace, project_id, roots).get(alias)
    return _validated(_inside(root, name), doc["sha256"])


def pinned_pdf(workspace, project_id, register_id, row_id, sha256):
    """A PDF can have a checked register version even before text indexing."""
    if register_id not in {"documents", "design"}:
        return None
    with connection(workspace.db_path(project_id), readonly=True) as db:
        row = db.execute("""select r.source_path,r.sources from project_register_rows r
            left join documents d on d.relative_path=r.source_path
            where r.register_id=? and r.row_id=? and d.doc_id is null""",
            (register_id, row_id)).fetchone()
    if not row or not row[0] or not row[0].lower().endswith(".pdf"):
        return None
    pins = {s["sha256"] for s in json.loads(row[1]) if s.get("path")==row[0] and s.get("sha256")}
    if pins != {sha256}:
        return None
    roots = {k:v.resolve() for k,v in workspace.source_roots(project_id).items()}
    path, _ = _locate(row[0], roots, _mirrors(workspace, project_id, roots))
    return _validated(path, sha256)


def library(workspace, project_id, object_id):
    items = object_document_items(workspace, project_id, object_id, include_models=True)
    with connection(workspace.db_path(project_id), readonly=True) as db:
        roots = {k:v.resolve() for k,v in workspace.source_roots(project_id, _db=db).items()}
        mirrors = _mirrors(workspace, project_id, roots)
        models = {r[0]:r[1] for r in db.execute("""select source_path,row_id from project_register_rows
            where register_id='bim-models' and source_path is not null""")}
        uploads = set()
        if db.execute("select 1 from sqlite_master where name='uploaded_sources'").fetchone():
            uploads = {r[0] for r in db.execute("select doc_id from uploaded_sources")}
    for item in items:
        relative = item["relative_path"] or ""
        if relative and relative in models and not item.get("model_id"):
            item["model_id"] = models[relative]
        item["format"] = PurePosixPath(relative or item["name"]).suffix[1:].upper()
        if item["format"] != "PDF" or item["index_status"] == "source_changed":
            continue
        if not (item["sha256"] or item["pinned_sha256"]):
            continue
        if item["doc_id"] in uploads:
            if workspace.source_state(project_id, item["doc_id"])["status"] == "snapshot_metadata_matches":
                item["pdf"] = "original"
            continue
        path, mirror = _locate(relative, roots, mirrors)
        if path:
            item["pdf"] = "mirror" if mirror else "original"
    return dict(items=items)
