"""Local CLI bridge for source-pinned findings from Нормоконтроль ПСД."""

import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import quote

from .core import digest, encode
from .design_navigation import title_block_hints
from .engineering_work import EngineeringWork, identifier
from .file_register_pdf import continuation_stamp
from .pdf_source import PDF_LOCK, read_pdf_snapshot

CONFIG = "normokontrol.json"
ENGINE = "Нормоконтроль ПСД"
VERSION = "1.0"
ADAPTER_REVISION = "normokontrol-psd-rd-v1"
STANDARD = "ГОСТ Р 21.101-2026"
STANDARD_URL = "https://protect.gost.ru/gost/details/17bc12e8-6579-4145-b141-56855e772e7f"
CORRECTION_URL = "https://protect.gost.ru/gost/changesdetails/c0ff9ff2-26b1-48d1-8b3b-0d2a0df11f23"
TEXT_URL = ("https://meganorm.ru/mega_doc/norm_update_01052026/vedomost_forma/0/"
            "gost_r_21_101-2026_natsionalnyy_standart_rossiyskoy.html")
# The engine's broad citations for P18 and P19 are retained in engine_basis.
CLAUSES = {
    "P11": ("приложение Е, графа 3", "в графе 3 - наименование здания"),
    "P18": ("п. Б.2", "Б.2 В ведомости графической части и ведомости рабочих чертежей"),
    "P19": ("п. 5.2.7, рис. Ж.1", "5.2.7 Расположение основной надписи"),
}
MAX_PAGES = 400
MAX_REPORT_BYTES = 2 * 1024**2


def _run(command, arguments, directory, timeout):
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "USERPROFILE",
                              "APPDATA", "LOCALAPPDATA", "HOME", "LANG", "LC_ALL"}}
    try:
        return subprocess.run(
            [*command, *arguments], cwd=directory, env=env, stdin=subprocess.DEVNULL,
            capture_output=True, timeout=timeout, shell=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Нормоконтроль ПСД exceeded the execution time limit") from exc
    except OSError as exc:
        raise ValueError("Could not start the configured Нормоконтроль ПСД") from exc


def _settings(executable, script=None):
    # A virtual environment can expose Python via a symlink.
    executable = Path(executable).expanduser().absolute()
    if not executable.is_file() or executable.suffix.lower() in {".cmd", ".bat", ".ps1", ".py", ".sh"}:
        raise ValueError("Choose a local executable or a Python executable with --script")
    binaries = {"executable": executable}
    if script is not None:
        script = Path(script).expanduser().resolve(strict=True)
        if not script.is_file() or script.name != "nk_desktop.py":
            raise ValueError("Choose the Нормоконтроль ПСД standalone/nk_desktop.py entry point")
        binaries["script"] = script
    return {key: str(path) for key, path in binaries.items()} | {
        "sha256": {key: digest(path) for key, path in binaries.items()},
    }


def _command(settings):
    command = [settings["executable"]]
    if "script" in settings:
        command.extend(["-I", "-X", "utf8", settings["script"]])
    return command


def configure(home, executable, script=None):
    settings = _settings(executable, script)
    with TemporaryDirectory(prefix="uvyazka-normokontrol-") as directory:
        result = _run(_command(settings), ["--version"], directory, timeout=30)
    if result.returncode or result.stdout.decode("utf-8", errors="replace").strip() != f"{ENGINE} {VERSION}":
        raise ValueError(f"Expected {ENGINE} {VERSION} from --version")
    home = Path(home)
    settings["version"] = VERSION
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=home, delete=False) as stream:
        stream.write(encode(settings))
        target = Path(stream.name)
    target.replace(home / CONFIG)
    return {"configured": True, "engine": ENGINE, "version": VERSION}


def _configured(home):
    path = Path(home) / CONFIG
    if not path.is_file():
        raise ValueError("Configure Нормоконтроль ПСД locally with uvyazka configure-normokontrol")
    if path.stat().st_size > 16 * 1024:
        raise ValueError("Invalid Нормоконтроль ПСД configuration")
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
        actual = _settings(settings["executable"], settings.get("script"))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise ValueError("Нормоконтроль ПСД configuration or runtime is unavailable") from exc
    if settings.get("version") != VERSION or settings.get("sha256") != actual["sha256"]:
        raise ValueError("Нормоконтроль ПСД files changed; verify and configure the runtime again")
    return settings


def _sheets(pdf_bytes):
    try:
        import pymupdf
    except ImportError as exc:
        raise ValueError("Install uvyazka[readers] to read PDF sheet numbers") from exc
    with PDF_LOCK, pymupdf.open(stream=pdf_bytes, filetype="pdf") as pdf:
        if pdf.needs_pass or not 1 <= len(pdf) <= MAX_PAGES:
            raise ValueError(f"Choose a readable PDF with 1–{MAX_PAGES} pages")
        sheets = []
        for page in pdf:
            candidates = {hint["value"] for hint in title_block_hints(page) if hint["field"] == "sheet_number"}
            sheet = next(iter(candidates)) if len(candidates) == 1 else None
            if not candidates:
                sheet = continuation_stamp(page)[0]
            sheets.append(sheet)
    return sheets


def _norm_reference(code, basis):
    prefix = re.match(r"^ГОСТ\s+Р\s+21\.101[-–—]2026\s*,\s*(.+)$", basis, re.IGNORECASE)
    if not prefix:
        return None
    if code in CLAUSES:
        clause, phrase = CLAUSES[code]
        url = f"{TEXT_URL}#:~:text={quote(phrase)}"
        origin = "verified_rule_mapping"
    else:
        clause, url, origin = prefix[1], STANDARD_URL, "engine_reported"
    return {"standard": STANDARD, "clause": clause, "url": url, "origin": origin}


def _findings(report, filename, sheets, returncode):
    if not isinstance(report, dict) or report.get("стадия") != "rd" or report.get("файл") != filename:
        raise ValueError("Нормоконтроль ПСД report does not identify this RD album")
    notes, summary = report.get("замечания"), report.get("статистика")
    if (not isinstance(notes, list) or not isinstance(summary, dict) or summary.get("замечаний") != len(notes)
            or summary.get("листов") != len(sheets)):
        raise ValueError("Нормоконтроль ПСД report is incomplete")

    def location(index):
        if type(index) is not int or not 0 <= index < len(sheets):
            raise ValueError("Нормоконтроль ПСД returned an invalid PDF page index")
        return {"page_number": index + 1, "sheet_number": sheets[index]}

    findings = []
    for note in notes:
        if not isinstance(note, dict) or any(not isinstance(note.get(key), str)
                                               for key in ("code", "severity", "text", "basis")):
            raise ValueError("Invalid remark in Нормоконтроль ПСД report")
        code = note["code"]
        primary = (location(note["page"]) if note.get("page") is not None
                   else {"page_number": None, "sheet_number": None})
        related = note.get("pages", [])
        if not isinstance(related, list):
            raise ValueError("Invalid related pages in Нормоконтроль ПСД report")
        findings.append({
            "rule": code, "severity": note["severity"], "status": "needs_companion_files" if code == "P16" else "reported",
            **primary, "related_locations": [location(index) for index in related],
            "norm_reference": _norm_reference(code, note["basis"]), "engine_basis": note["basis"],
            "engine_text": note["text"],
        })
    errors = sum(item["severity"] == "error" for item in findings)
    if summary.get("ошибок") != errors or returncode != int(errors > 0):
        raise ValueError("Нормоконтроль ПСД exit status disagrees with its report")
    return findings


def run(workspace, project_id, check_id, doc_id, sha256, request_id, expected_revision=0, reason=""):
    identifier(check_id)
    identifier(request_id)
    work = EngineeringWork(workspace, project_id)
    settings = _configured(workspace.home)
    record, pdf_bytes = read_pdf_snapshot(workspace, project_id, doc_id, sha256)
    sheets = _sheets(pdf_bytes)
    filename = Path(record["relative_path"]).name
    with TemporaryDirectory(prefix="uvyazka-normokontrol-") as directory:
        root = Path(directory)
        (root / "out").mkdir()
        source, target = root / filename, root / "out" / "report.json"
        source.write_bytes(pdf_bytes)
        result = _run(_command(settings),
                      ["--audit", str(source), "--out-json", str(target), "--stage", "rd", "--quiet"],
                      directory, timeout=120)
        if result.returncode not in {0, 1} or not target.is_file() or target.stat().st_size > MAX_REPORT_BYTES:
            raise ValueError(f"Нормоконтроль ПСД produced no usable JSON report (exit {result.returncode})")
        try:
            report = json.loads(target.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise ValueError("Нормоконтроль ПСД produced an invalid JSON report") from exc
    findings = _findings(report, filename, sheets, result.returncode)
    data = {
        "adapter_revision": ADAPTER_REVISION, "stage": "rd",
        "engine": {"name": ENGINE, "version": VERSION, "sha256": settings["sha256"]},
        "standard": {"name": STANDARD, "url": STANDARD_URL, "correction_url": CORRECTION_URL},
        "pdf_pages": len(sheets), "findings": findings,
        "coverage": "Один PDF. Отдельно выпущенные приложения и подписи требуют собственной проверки.",
    }
    sources = [{"doc_id": doc_id, "sha256": sha256, "reason": "Проверенная версия рабочего комплекта PDF"}]
    return work.save("document_check", check_id, "Нормоконтроль РД — " + filename, STANDARD,
                     sources, [], data, request_id, expected_revision, reason)
