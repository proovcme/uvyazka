"""Configuration bundles. The trusted manifest comes from the local project."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import PurePosixPath
from tempfile import TemporaryFile
from zipfile import ZipFile, ZIP_STORED
from .verify_configuration import verify_bundle

from . import cde_publish as pub
from .cde import open_version
from .core import connection
from .document_tables import fingerprint
from .lifecycle import _table

BLOCK = 1024 * 1024


def catalogue(ws, project, key, package):
    with connection(ws.db_path(project), readonly=True) as db:
        db.execute("begin")
        pub.require(db, key, "reader")
        row = _table(db, "cde_baselines") and db.execute("""
            select b.payload,b.revision,m.data from cde_baselines b
            join cde_manifests m using(package,revision)
            where b.source_id=? and b.package=?""", (key, package)).fetchone()
        if not row:
            raise ValueError("Для комплекта нет зафиксированного состава")
        base = json.loads(row["payload"])
        cfg = base["configuration"]
        if fingerprint(cfg) != base["stamp"]:
            raise ValueError("Изменена базовая конфигурация")
        files = []
        for source in cfg["sources"]:
            version = source["version"]
            saved = db.execute("select size,path,sha256 from cde_versions where source_id=? and version=?",
                               (key, version)).fetchone()
            if not saved or any(saved[k] != source[k] for k in ("path", "sha256")):
                raise ValueError(f"Редакция № {version} расходится с базовой конфигурацией")
            suffix = PurePosixPath(saved["path"]).suffix
            suffix = suffix if suffix[1:].isalnum() and len(suffix) <= 16 else ".bin"
            files.append(dict(source, size=saved["size"], member=f"files/{version}{suffix}"))
        return dict(schema="uvyazka/configuration/1", project=project, source=key, package=package,
                    revision=row["revision"], manifest=json.loads(row["data"]), baseline=base, files=files)


def manifest_bytes(doc):
    return json.dumps(doc, sort_keys=True, ensure_ascii=False, indent=2).encode("utf-8")


@contextmanager
def export(ws, project, key, package):
    doc = catalogue(ws, project, key, package)
    with TemporaryFile(dir=ws.db_path(project).parent) as temp:
        with ZipFile(temp, "w", compression=ZIP_STORED) as archive:
            archive.writestr("manifest.json", manifest_bytes(doc))
            for f in doc["files"]:
                with open_version(ws, project, key, f["version"]) as src:
                    digest = hashlib.sha256()
                    with archive.open(f["member"], "w", force_zip64=True) as out:
                        for block in src["blocks"]:
                            digest.update(block)
                            out.write(block)
                    if digest.hexdigest() != f["sha256"]:
                        raise ValueError("Содержимое редакции изменилось во время сборки")
        size = temp.tell()
        temp.seek(0)
        yield temp, size


def verify(ws, project, key, package, stream, length):
    """Check all stored members without extracting or trusting uploaded file paths."""
    doc = catalogue(ws, project, key, package)
    manifest = manifest_bytes(doc)
    files = doc["files"]
    payload = len(manifest) + sum(f["size"] for f in files)
    if not payload <= length <= payload + 4096 + 512 * len(files):
        raise ValueError("Размер архива расходится с составом комплекта")
    with TemporaryFile(dir=ws.db_path(project).parent) as temp:
        while length:
            block = stream.read(min(BLOCK, length))
            if not block:
                raise ValueError("Передача архива прервана")
            temp.write(block)
            length -= len(block)
        return verify_bundle(temp,manifest)
