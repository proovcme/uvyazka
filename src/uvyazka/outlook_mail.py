"""Outlook references, local reader and correspondence intake plans."""
from __future__ import annotations

import base64
import binascii
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
import hashlib
from importlib.util import find_spec
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
import unicodedata

from .core import connection, digest, encode
from .ingest import scan
from .project_batch import ProjectBatch


_DASHES = str.maketrans("‐‑‒–—−", "------")
_NUMBER = re.compile(
    r"(?<![^\W_])исх(?=[\s._№-])[\s._-]*(?:№\s*)?"
    r"((?:[^\W_]+\s*[-/]\s*)*?(?:19|20)\d{2}\s*[-/]\s*\d+)(?![^\W_])", re.I,
)
_MESSAGE_ID = re.compile(r"<[^<>\s]+@[^<>\s]+>")
_ARCHIVE = Path("Почта", "Outlook")


class OutlookUnavailable(RuntimeError):
    pass


def make_reference(store, entry):
    data = json.dumps({"store": store.hex(), "entry": entry.hex()}, separators=(",", ":")).encode()
    return "outlook:" + base64.urlsafe_b64encode(data).decode().rstrip("=")


def parse_reference(reference):
    try:
        if not isinstance(reference, str) or not re.fullmatch(r"outlook:[\w-]{1,3200}", reference, re.ASCII):
            raise ValueError
        token = reference.removeprefix("outlook:")
        data = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
        if set(data) != {"store", "entry"}:
            raise ValueError
        values = (data["store"], data["entry"])
        if not all(re.fullmatch(r"(?:[\da-fA-F]{2}){1,500}", value, re.ASCII) for value in values):
            raise ValueError
        return tuple(bytes.fromhex(value) for value in values)
    except (ValueError, KeyError, TypeError, binascii.Error):
        raise ValueError("Укажите ссылку Outlook из результатов поиска.") from None


def normalize_text(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().replace("ё", "е").split())


def _number_key(value):
    text = normalize_text(str(value or "").translate(_DASHES))
    text = re.sub(r"^исх\b[\s.-]*", "", text)
    return re.sub(r"[\s№]", "", text)


def reply_ids(value):
    """Conservative RFC 5322 msg-id tokens, never a substring or subject match."""
    return re.findall(r"<[^<>\s@]+@[^<>\s@]+>",value or "")


def _message_key(value):
    return str(value or "").strip().strip("<>").casefold()


def official_numbers(subject, attachments):
    candidates = {}
    visible = [item["name"] for item in attachments if not item.get("hidden")]
    for text in [subject, *(Path(name).stem for name in visible)]:
        for match in _NUMBER.finditer(text.translate(_DASHES)):
            number = re.sub(r"\s+", "", match[1])
            candidates.setdefault(_number_key(number), "ИСХ-" + number)
    return list(candidates.values())


def _worker(operation, args, timeout):
    if sys.platform != "win32":
        raise OutlookUnavailable("Локальный профиль Outlook доступен только на Windows.")
    use_cache = operation.startswith("cache_")
    if use_cache and not find_spec("pypff"):
        raise OutlookUnavailable("Установите дополнение Увязки outlook-cache для чтения OST/PST.")
    if not use_cache and not find_spec("win32com"):
        raise OutlookUnavailable("Установите дополнение Увязки outlook для чтения локального профиля.")
    request = json.dumps({"operation": operation, "args": args}, ensure_ascii=False).encode()
    if getattr(sys, "frozen", False):
        arguments = ["--outlook-cache-worker" if use_cache else "--outlook-mapi-worker"]
    else:
        module = "uvyazka.outlook_cache" if use_cache else "uvyazka.outlook_mapi"
        arguments = ["-m", module]
    try:
        process = subprocess.run(
            [sys.executable, *arguments], input=request, capture_output=True,
            timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW, check=False,
        )
    except subprocess.TimeoutExpired as error:
        location = "Кэш Outlook" if use_cache else "Локальный профиль Outlook"
        raise OutlookUnavailable(f"{location} не ответил за {timeout} с.") from error
    try:
        response = json.loads(process.stdout)
    except ValueError as error:
        raise OutlookUnavailable(f"Сбой локального процесса Outlook (код {process.returncode}).") from error
    if "error" in response:
        raise OutlookUnavailable(response["error"])
    return response["result"]


def _iso_day(value):
    if not value:
        return ""
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        raise ValueError("Укажите дату в формате ГГГГ-ММ-ДД.") from None


def _sha(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _archive_name(name):
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    suffix = Path(safe).suffix[:20]
    return (Path(safe).stem[:100].rstrip(" .") or "вложение") + suffix


def _copy_verified(root, source, relative, checksum):
    target = root / relative
    if not target.resolve().is_relative_to(root):
        raise ValueError("Папка архива Outlook выходит за пределы проекта.")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if target.is_file() and digest(target) == checksum:
            return
        raise ValueError(f"Файл архива Outlook изменён: {relative.as_posix()}")
    with NamedTemporaryFile(dir=target.parent, prefix=".outlook-", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        shutil.copyfile(source, temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _source(info, relative, file, checksum, attachment=None):
    result = {"path": relative.as_posix(), "sha256": checksum, "size": file.stat().st_size,
              "format": relative.suffix.lstrip(".").upper() or "BIN"}
    for field in ("sender", "received_at", "subject", "message_id", "outlook_reference"):
        value = info.get("reference" if field == "outlook_reference" else field)
        if value and len(value) <= 1800:
            result[field] = value
    if attachment:
        result["attachment"] = attachment[:1800]
    return result


def _archive_files(info, directory, root):
    attachments, unavailable = [], []
    for item in info["attachments"]:
        if "file" not in item:
            unavailable.append({"name": item["name"], "error": item.get("export_error", "Вложение недоступно.")})
            continue
        name = item["name"] or f"Вложение-{item['number']}"
        if item["method"] == 5 and not name.lower().endswith(".msg"):
            name += ".msg"
        file = directory / str(item["number"])
        attachments.append((file, name, digest(file)))
    body = directory / "message.txt"
    msg = directory / "message.msg"
    body_hash = digest(body)
    from_cache = info.get("origin") == "cache"
    headers = directory / "headers.txt"
    header_hash = digest(headers) if from_cache else ""
    snapshot = _sha(encode([info["reference"], body_hash, header_hash, [(name, sha) for _, name, sha in attachments],
                            unavailable]))
    base = _ARCHIVE / snapshot
    if not (root / base).resolve().is_relative_to(root):
        raise ValueError("Папка архива Outlook выходит за пределы проекта.")
    originals = [(body, None, body_hash, base / body.name)]
    if from_cache:
        originals.append((headers, None, header_hash, base / headers.name))
    else:
        # Compound storage may assign different metadata when copying the same snapshot.
        existing = sorted(path for path in (root / base).glob("message-*.msg")
                          if re.fullmatch(r"message-[a-f0-9]{64}\.msg", path.name))
        archive = existing[0] if existing else None
        msg_hash = archive.stem.removeprefix("message-") if archive else digest(msg)
        originals.append((archive or msg, None, msg_hash, base / f"message-{msg_hash}.msg"))
    return base, originals + [
        (file, name, sha, base / (sha[:16] + "-" + _archive_name(name))) for file, name, sha in attachments
    ], unavailable


def _existing_rows(db, register_id):
    exists = db.execute("select 1 from sqlite_master where name='project_registers'").fetchone()
    schema = db.execute("select fields from project_registers where id=?", (register_id,)).fetchone() if exists else None
    if not schema:
        raise ValueError(f"Создайте реестр {register_id} для импорта переписки.")
    fields = [field["id"] for field in json.loads(schema["fields"])]
    if "subject" not in fields:
        raise ValueError("В реестре переписки требуется поле subject.")
    rows = {}
    for record in db.execute("select row_id,cells,source_path,sources from project_register_rows where register_id=?",
                             (register_id,)):
        rows[record["row_id"]] = {"values": dict(zip(fields, json.loads(record["cells"]))),
                                  "source_path": record["source_path"], "sources": json.loads(record["sources"])}
    return fields, rows


def _mail_keys(info, number):
    keys = [("reference", info["reference"])]
    if info["message_id"]:
        keys.append(("message_id", _message_key(info["message_id"])))
    if number:
        keys.append(("number", _number_key(number)))
    return set(keys)


def _matching_rows(rows):
    matches = {}
    for row_id, row in rows.items():
        keys = set()
        if number := _number_key(row["values"].get("number")):
            keys.add(("number", number))
        for source in row["sources"]:
            if reference := source.get("outlook_reference"):
                keys.add(("reference", reference))
            if message := source.get("message_id"):
                keys.add(("message_id", _message_key(message)))
            for message in _MESSAGE_ID.findall(str(source.get("note") or "")):
                keys.add(("message_id", _message_key(message)))
        for key in keys:
            matches.setdefault(key, set()).add(row_id)
    return matches


def _group_messages(messages):
    groups = []
    for mail in messages:
        related = [group for group in groups if any(previous["keys"] & mail["keys"] for previous in group)]
        group = [mail]
        for previous in related:
            groups.remove(previous)
            group.extend(previous)
        groups.append(group)
    return [sorted(group, key=lambda mail: mail["index"]) for group in groups]


def _row_id(group, rows, matches):
    requested = {mail["selection"]["row_id"] for mail in group if mail["selection"].get("row_id")}
    if requested:
        if len(requested) != 1 or next(iter(requested)) not in rows:
            raise ValueError("Укажите одну существующую строку реестра для всех связанных пересылок.")
        return next(iter(requested))
    keys = set().union(*(mail["keys"] for mail in group))
    existing = set().union(*(matches.get(key, set()) for key in keys))
    if len(existing) > 1:
        raise ValueError("В реестре есть несколько подходящих строк. Укажите row_id: " + ", ".join(sorted(existing)))
    if existing:
        return existing.pop()
    priority = {"number": 0, "message_id": 1, "reference": 2}
    key = min(keys, key=lambda item: (priority[item[0]], item[1]))
    return "outlook-" + _sha(encode(key))[:32]


def _locator(reference):
    if isinstance(reference, str) and reference.startswith("outlook-cache:"):
        from .outlook_cache import parse_reference as parse_cache_reference

        return "cache", parse_cache_reference(reference)
    return "profile", parse_reference(reference)


def _options(selection):
    keys = {"reference", "row_id", "number", "summary", "date", "direction", "sender", "recipient"}
    if (not isinstance(selection, dict) or "reference" not in selection or selection.keys() - keys
            or any(not isinstance(value, str) or len(value) > 32767 for value in selection.values())):
        raise ValueError("Укажите ссылку и текстовые атрибуты выбранного письма.")
    _locator(selection["reference"])
    _iso_day(selection.get("date", ""))
    return {key: value.strip() for key, value in selection.items() if value.strip()}


class OutlookMail:
    def __init__(self, workspace, worker=None):
        self.workspace = workspace
        self.worker = worker or _worker

    def status(self, backend="profile"):
        if backend not in {"profile", "cache"}:
            raise ValueError("Выберите профиль или кэш Outlook: profile, cache.")
        try:
            operation = "cache_status" if backend == "cache" else "status"
            result = self.worker(operation, {}, 20)
            return {"available": bool(result["mailboxes"]), **result}
        except OutlookUnavailable as error:
            return {"available": False, "mailboxes": [], "error": str(error)}

    def search(self, project_id, *, query="", sender="", from_date="", to_date="", mailbox="",
               project_terms=None, folder_scope="inbox_sent", include_body=False, limit=30, offset=0,
               scan_limit=5000, backend="auto",reply_to=None):
        project = self.workspace.project(project_id)
        if folder_scope not in {"inbox_sent", "all"}:
            raise ValueError("Выберите область: inbox_sent или all.")
        if backend not in {"auto", "profile", "cache"}:
            raise ValueError("Выберите источник Outlook: auto, profile или cache.")
        if not (1 <= limit <= 100 and 0 <= offset <= 10000 and 1 <= scan_limit <= 50000):
            raise ValueError("Проверьте размер страницы, смещение и глубину поиска.")
        first, last = _iso_day(from_date), _iso_day(to_date)
        if first and last and first > last:
            raise ValueError("Начальная дата позже конечной.")
        if project_terms is None:
            project_terms = [] if query.strip() or sender.strip() else [project["name"]]
        if len(project_terms) > 10 or any(not term.strip() for term in project_terms):
            raise ValueError("Укажите до 10 непустых фраз для проекта.")
        terms = [normalize_text(term) for term in project_terms]
        terms.extend(normalize_text(query).split())
        filters = {"terms": terms, "sender": normalize_text(sender), "folder_scope": folder_scope, "from_date": first,
                   "to_date": last, "include_body": include_body, "limit": offset + limit, "scan_limit": scan_limit}
        if reply_to is not None:
            if reply_ids(reply_to)!=[reply_to]:
                raise ValueError("У исходящего нет однозначного Message-ID")
            filters["reply_to"]=reply_to
        selected = "profile" if backend == "auto" else backend
        result = self._search_backend(selected, mailbox, filters, offset, limit, skip_auxiliary=backend == "auto")
        if backend == "auto" and not result["complete"] and not result["examined"]:
            cache_mailbox = result["mailboxes"][0] if mailbox.strip() and result["mailboxes"] else mailbox
            cache = self._search_backend("cache", cache_mailbox, filters, offset, limit, allow_missing=True)
            if cache["mailboxes"]:
                result = {**cache, "profile_errors": result["errors"],
                          "skipped_mailboxes": result["skipped_mailboxes"]}
        return {"project_id": project_id, "project_terms": project_terms, "folder_scope": folder_scope, **result}

    def _search_backend(self, backend, mailbox, filters, offset, limit, *, skip_auxiliary=False, allow_missing=False):
        status = self.status(backend)
        mailbox_key = mailbox.strip().casefold()
        mailboxes = [item for item in status["mailboxes"]
                     if not mailbox_key or mailbox_key in (item["id"], item["name"].casefold())]
        if mailbox_key and status["available"] and not mailboxes and not allow_missing:
            raise ValueError("Хранилище не найдено. Проверьте outlook_status.")
        skipped = [item for item in mailboxes if skip_auxiliary and not mailbox_key
                   and not item.get("default") and item.get("kind") in {"public", "delegate"}]
        mailboxes = [item for item in mailboxes if item not in skipped]

        def find(item):
            try:
                operation = "cache_search" if backend == "cache" else "search"
                return self.worker(operation, {**filters, "mailbox": item["id"]}, 35)
            except OutlookUnavailable as error:
                return {"messages": [], "matched": 0, "complete": False, "folders_searched": 0, "examined": 0,
                        "limited_folders": [], "errors": [{"mailbox": item["name"], "error": str(error)}]}

        if len(mailboxes) == 1:
            results = [find(mailboxes[0])]
        else:
            with ThreadPoolExecutor(max_workers=4) as executor:
                results = list(executor.map(find, mailboxes))
        messages = [item for result in results for item in result["messages"]]
        messages.sort(key=lambda item: (datetime.fromisoformat(item["date"]).timestamp() if item["date"]
                                       else float("-inf"), item["reference"]), reverse=True)
        matched = sum(result["matched"] for result in results)
        messages = messages[offset:offset + limit]
        for item in messages:
            item["number_candidates"] = official_numbers(item["subject"], ())
            item["origin"] = backend
        errors = [error for result in results for error in result["errors"]]
        if not mailboxes:
            errors.append({"error": status.get("error", "Не найдены хранилища Outlook.")})
        return {
            "origin": backend,
            "messages": messages, "matched": matched, "next_offset": offset + limit if offset + limit < matched else None,
            "mailboxes": [item["name"] for item in mailboxes], "complete": bool(mailboxes) and all(
                result["complete"] for result in results),
            "folders_searched": sum(result["folders_searched"] for result in results),
            "examined": sum(result["examined"] for result in results),
            "limited_folders": [item for result in results for item in result["limited_folders"]],
            "errors": errors, "skipped_mailboxes": [item["name"] for item in skipped],
            **({"cache_stores": mailboxes} if backend == "cache" else {}),
        }

    def read(self, reference, offset=0, max_chars=12000):
        backend, _ = _locator(reference)
        if not (offset >= 0 and 1 <= max_chars <= 50000):
            raise ValueError("Выберите смещение и размер фрагмента письма.")
        operation = "cache_read" if backend == "cache" else "read"
        result = self.worker(operation, {"reference": reference, "offset": offset, "max_chars": max_chars}, 40)
        return {**result, "origin": backend,
                "number_candidates": official_numbers(result["subject"], result["attachments"])}

    def prepare(self, project_id, messages, register_id="correspondence"):
        if not 1 <= len(messages) <= 20:
            raise ValueError("Выберите от 1 до 20 писем Outlook.")
        selections = [_options(item) for item in messages]
        refs = [item["reference"] for item in selections]
        if len(set(map(_locator, refs))) != len(refs):
            raise ValueError("Уберите повторные ссылки на одно и то же письмо.")
        self.workspace.valid_id(register_id)
        root = self.workspace.source_roots(project_id)[""].resolve(strict=True)
        batch = ProjectBatch(self.workspace, project_id)
        with TemporaryDirectory(prefix="uvyazka-outlook-") as directory:
            exported = {}
            for backend, operation in (("profile", "export"), ("cache", "cache_export")):
                scope = [ref for ref in refs if _locator(ref)[0] == backend]
                if not scope:
                    continue
                staging = Path(directory) / backend
                staging.mkdir()
                items = self.worker(operation, {"references": scope, "directory": str(staging),
                                                "max_bytes": 128 * 1024 * 1024}, 90)
                if [item["reference"] for item in items] != scope:
                    raise RuntimeError("Выгрузка Outlook вернула другой набор писем.")
                for index, info in enumerate(items):
                    exported[info["reference"]] = ({**info, "origin": backend}, staging / str(index))
            mails, copies, manifests = [], [], []
            for index, selection in enumerate(selections):
                info, staging = exported[selection["reference"]]
                candidates = official_numbers(info["subject"], info["attachments"])
                number = selection.get("number") or (candidates[0] if len(candidates) == 1 else "")
                if len(candidates) > 1 and not (selection.get("number") or selection.get("row_id")):
                    raise ValueError("В письме несколько номеров. Укажите number или row_id при выборе письма.")
                base, files, unavailable = _archive_files(info, staging, root)
                sources = []
                for file, name, checksum, relative in files:
                    existing = root / relative
                    if not existing.resolve().is_relative_to(root):
                        raise ValueError("Папка архива Outlook выходит за пределы проекта.")
                    sources.append(_source(info, relative, file, checksum, name))
                    copies.append((file, relative, checksum))
                manifest = {"reference": info["reference"], "archive_path": base.as_posix(),
                            "origin": info["origin"], "native_msg": info["origin"] == "profile",
                            "files": sources, "unavailable_attachments": unavailable}
                if "body_format" in info:
                    manifest["body_format"] = info["body_format"]
                manifests.append(manifest)
                mails.append({"index": index, "selection": selection, "info": info, "number": number,
                              "keys": _mail_keys(info, number), "manifest": manifest})
            with connection(batch.db_path, readonly=True) as db:
                db.execute("begin")
                fields, rows = _existing_rows(db, register_id)
                changes = self._plan(register_id, fields, rows, mails)
                preview, _ = batch._plan(db, changes)
            for file, relative, checksum in copies:
                _copy_verified(root, file, relative, checksum)
        index_results = {}
        for scope in dict.fromkeys(item["archive_path"] for item in manifests):
            index_results[scope] = scan(self.workspace, project_id, 1000, retry_failed=False,
                                        source_alias="", relative_prefix=scope)
        return {"project_id": project_id, "changes": changes, "preview": preview,
                "archived": manifests, "index": index_results}

    @staticmethod
    def _plan(register_id, fields, rows, mails):
        matches = _matching_rows(rows)
        by_row = {}
        for group in _group_messages(mails):
            row_id = _row_id(group, rows, matches)
            by_row.setdefault(row_id, []).extend(group)
        changes = []
        for row_id, group in by_row.items():
            old = rows.get(row_id, {})
            selected = {}
            for mail in group:
                for key, value in mail["selection"].items():
                    if key in {"reference", "row_id"}:
                        continue
                    prior = selected.get(key)
                    if prior is not None and key == "number" and _number_key(prior) == _number_key(value):
                        continue
                    if prior is not None and prior != value:
                        raise ValueError(f"Для одной строки указаны разные значения поля {key}.")
                    selected[key] = value
            first = group[0]
            info = first["info"]
            values = old.get("values", {})
            note_field = "summary" if "summary" in fields else "notes"
            if "summary" in selected and note_field != "summary":
                selected[note_field] = selected.pop("summary")
            numbers = {_number_key(mail["number"]): mail["number"] for mail in group if mail["number"]}
            if len(numbers) > 1 and "number" not in selected:
                raise ValueError("Для одной строки найдены разные номера. Укажите номер письма явно.")
            defaults = {"subject": info["subject"], "number": next(iter(numbers.values()), "")}
            if not (numbers or values.get("number")):
                defaults.update(date=(info["sent_at"] or info["received_at"])[:10],
                                sender=info["sender"] or info["sender_address"], recipient=info["to"])
            edit = {key: value for key, value in defaults.items() if key in fields and value and not values.get(key)}
            edit.update({key: value for key, value in selected.items() if key in fields})
            if missing := selected.keys() - fields:
                raise ValueError("В реестре нет выбранных полей: " + ", ".join(sorted(missing)))
            sources = list(old.get("sources", []))
            paths = {source.get("path") for source in sources}
            used = {source.get("sha256") for source in sources
                    if source.get("attachment") or source.get("format") != "MSG"}
            files = [source for mail in group for source in mail["manifest"]["files"]]
            # Keep all message copies first. Excess files stay in the archive and the returned manifest.
            files.sort(key=lambda source: bool(source.get("attachment")))
            unlinked = []
            for source in files:
                path, sha = source["path"], source["sha256"]
                if path in paths or source.get("attachment") and sha in used:
                    continue
                if len(sources) == 20:
                    unlinked.append(path)
                    continue
                sources.append(source)
                paths.add(path)
                if source.get("attachment"):
                    used.add(sha)
            for mail in group:
                manifest = mail["manifest"]
                manifest["row_id"] = row_id
                manifest["unlinked_paths"] = [source["path"] for source in manifest["files"]
                                              if source["path"] in unlinked]
            source_path = old.get("source_path") or first["manifest"]["files"][0]["path"]
            changes.append({"register_id": register_id, "row_id": row_id, "values": edit,
                            "source_path": source_path, "sources": sources})
        return {"reason": "Импорт отобранной переписки из локального Outlook.", "rows": changes}
