"""Standalone Uvyazka verifier. Supply a separate trusted manifest, never the one from the ZIP."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile, BadZipFile, ZIP_STORED

BLOCK = 1024 * 1024


def verify_bundle(temp, manifest):
    try:
        doc = json.loads(manifest)
        files = doc["files"]
        if (doc["schema"] != "uvyazka/configuration/1" or not isinstance(files,list) or
                type(doc["revision"]) is not int or type(doc["package"]) is not int or
                not isinstance(doc["baseline"]["configuration"]["gaps"],list) or
                not files or len({f["member"] for f in files}) != len(files)):
            raise ValueError
        for f in files:
            if (not re.fullmatch(r"files/[0-9]+[.]\w{1,15}", f["member"]) or
                    type(f["version"]) is not int or not f["member"].startswith(f"files/{f['version']}.") or
                    type(f["size"]) is not int or f["size"] < 0 or
                    not re.fullmatch("[0-9a-f]{64}", f["sha256"])):
                raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError) as err:
        raise ValueError("Нужна отдельная опись конфигурации Увязки") from err
    payload = len(manifest) + sum(f["size"] for f in files)
    if not payload <= temp.seek(0, 2) <= payload + 4096 + 512 * len(files):
        raise ValueError("Размер архива расходится с описью")
    temp.seek(-22, 2)
    footer = temp.read()
    if footer[:4] != bytes.fromhex("504b0506") or footer[-2:] != bytes(2):
        raise ValueError("Повреждён конец архива")
    temp.seek(0)
    try:
        with ZipFile(temp) as archive:
            names = ["manifest.json"] + [f["member"] for f in files]
            if (not archive.infolist() or min(m.header_offset for m in archive.infolist()) != 0 or
                    sorted(archive.namelist()) != sorted(names) or
                    any(m.compress_type != ZIP_STORED or m.compress_size != m.file_size or m.flag_bits & 1
                        for m in archive.infolist())):
                raise ValueError("Лишние, отсутствующие или неподдерживаемые записи ZIP")
            if archive.getinfo(names[0]).file_size != len(manifest) or archive.read(names[0]) != manifest:
                raise ValueError("Опись не совпадает с базовой конфигурацией")
            for f in files:
                digest = hashlib.sha256()
                if archive.getinfo(f["member"]).file_size != f["size"]:
                    raise ValueError("Размер редакции не совпадает с описью")
                with archive.open(f["member"]) as src:
                    for block in iter(lambda: src.read(BLOCK), b""):
                        digest.update(block)
                if digest.hexdigest() != f["sha256"]:
                    raise ValueError(f"Изменено содержимое редакции № {f['version']}")
    except (BadZipFile, EOFError, RuntimeError) as error:
        raise ValueError("Архив повреждён или имеет неподдерживаемый формат") from error
    return dict(verified=True, count=len(files), gaps=doc["baseline"]["configuration"]["gaps"],
                revision=doc["revision"])


def make_receipt(manifest, verified):
    doc=json.loads(manifest)
    if doc["schema"]!="uvyazka/configuration/1" or type(verified) is not bool:
        raise ValueError("Неподдерживаемая опись")
    return dict(schema="uvyazka/verification/1",package=doc["package"],revision=doc["revision"],
                manifest_sha256=hashlib.sha256(manifest).hexdigest(),verified=verified,
                checked_at=datetime.now(timezone.utc).isoformat())


def main():
    parser = argparse.ArgumentParser(description="Сверка ZIP Увязки по отдельно полученной доверенной описи")
    parser.add_argument("archive", type=Path, help="ZIP с зависимостями")
    parser.add_argument("manifest", type=Path, help="Отдельная доверенная опись JSON")
    parser.add_argument("--receipt",type=Path,help="Записать результат в новый JSON для передачи в СОД")
    args = parser.parse_args()
    try:
        manifest = args.manifest.read_bytes()
        with args.archive.open("rb") as stream:
            try:
                result = verify_bundle(stream,manifest)
            except ValueError:
                if args.receipt:
                    report=make_receipt(manifest,False)
                    with args.receipt.open("x",encoding="utf-8") as out:
                        json.dump(report,out,indent=2)
                raise
        if args.receipt:
            report=make_receipt(manifest,True)
            with args.receipt.open("x",encoding="utf-8") as out:
                json.dump(report,out,indent=2)
    except (OSError,ValueError,TypeError,KeyError) as err:
        print(f"Проверка не пройдена. {err}",file=sys.stderr)
        return 1
    print(f"Состав и содержимое совпадают. Редакция № {result['revision']}. Файлов {result['count']}.")
    if result["gaps"]:
        print(f"Пробелов в исходной конфигурации {len(result['gaps'])}.")
    return 0


if __name__ == "__main__":
    # Redirected streams may use an ANSI code page that cannot represent Russian.
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
