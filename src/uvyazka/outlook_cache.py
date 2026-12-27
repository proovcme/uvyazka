"""Read-only Outlook OST/PST cache reader, isolated from the MCP process."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from email import policy
from email.parser import Parser
from email.utils import getaddresses, parseaddr
from hashlib import sha256
from html.parser import HTMLParser
import json
from locale import getencoding
import mmap
import os
from pathlib import Path
import re
from shutil import copyfileobj
import sys
from tempfile import TemporaryFile

from .outlook_mail import normalize_text
from .outlook_delivery import linked,kind
from .outlook_dsn import extract


_REFERENCE = re.compile(r"outlook-cache:([a-f0-9]{32}):([0-9.]{1,250}):([0-9]{1,12})")
_INBOX = {"inbox", "входящие"}
_SENT = {"sent", "sent items", "sent messages", "отправленные", "отправленные сообщения"}
_IGNORE = {"deleted items", "trash", "deleted messages", "junk email", "junk e-mail", "spam", "sync issues",
           "удаленные", "удаленные сообщения", "нежелательная почта", "спам", "проблемы синхронизации"}


def parse_reference(reference):
    match = _REFERENCE.fullmatch(reference) if isinstance(reference, str) else None
    if not match or any(not part.isdecimal() for part in match[2].split(".")):
        raise ValueError("Укажите ссылку Outlook из результатов поиска.")
    return match[1], tuple(map(int, match[2].split("."))), int(match[3])


def cache_files():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return {}
    root = Path(local, "Microsoft", "Outlook")
    return {sha256(str(path.resolve()).casefold().encode()).hexdigest()[:32]: path
            for path in sorted(root.glob("*")) if path.is_file() and path.suffix.casefold() in {".ost", ".pst"}}


def snapshot_cache(path, snapshot):
    for _ in range(3):
        before = path.stat()
        with path.open("rb") as source, mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as mapped:
            copyfileobj(mapped, snapshot, length=8 * 1024 * 1024)
        after = path.stat()
        if (before.st_mtime_ns == after.st_mtime_ns and before.st_size == after.st_size == snapshot.tell()):
            snapshot.seek(0)
            return
        snapshot.seek(0)
        snapshot.truncate()
    raise OSError("Кэш Outlook изменялся во время создания копии. Повторите поиск.")


@contextmanager
def open_cache(path):
    import pypff

    with ExitStack() as cleanup:
        cache = pypff.file()
        try:
            cache.open(str(path))
        except OSError:
            snapshot = cleanup.enter_context(TemporaryFile())
            try:
                # Windows allows a read-only mapping while Outlook holds byte-range locks.
                snapshot_cache(path, snapshot)
                cache = pypff.file()
                cache.open_file_object(snapshot)
            except (OSError, ValueError) as error:
                raise OSError(f"Не удалось прочитать локальный кэш Outlook: {error}") from error
        cleanup.callback(cache.close)
        yield cache.root_folder


def timestamp(value):
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone().isoformat(timespec="seconds")


def _properties(item, tags):
    return {entry.entry_type: entry for record in getattr(item,'record_sets',()) for entry in record.entries
            if entry.entry_type in tags}


def _text(value, message):
    if not isinstance(value, bytes):
        return value or ""
    if value.startswith((b"\xff\xfe", b"\xfe\xff")):
        return value.decode("utf-16", errors="replace")
    try:
        return value.decode("utf-8-sig")
    except UnicodeDecodeError:
        declared = re.search(rb"""charset\s*=\s*["']?([\w-]+)""", value[:8192], re.IGNORECASE)
        if declared:
            codec = declared[1].decode("ascii")
        else:
            props = _properties(message, {0x3FDE})
            codec = f"cp{props[0x3FDE].data_as_integer}" if props else getencoding()
        try:
            return value.decode(codec, errors="replace")
        except LookupError:
            return value.decode(getencoding(), errors="replace")


def fields(message, reference):
    headers = _text(message.transport_headers, message)
    mail = Parser(policy=policy.default).parsestr(headers, headersonly=True)
    name, address = parseaddr(str(mail.get("From", "")))
    recipients = []
    for kind, key in enumerate(("To", "Cc", "Bcc"), 1):
        recipients.extend({"name": name, "address": address, "type": kind}
                          for name, address in getaddresses([str(mail.get(key, ""))]) if name or address)
    props = _properties(message, {0x1035, 0x1042, 0x1046, 0x001A, 0x5D01, 0x0E04, 0x0E03})

    def fallback(header, tag):
        return str(mail[header]) if mail.get(header) else props[tag].data_as_string if tag in props else ""

    return {"reference": reference, "message_id": fallback("Message-ID", 0x1035),
            "in_reply_to":fallback("In-Reply-To",0x1042),"original_id":fallback("Original-Message-ID",0x1046),
            "message_class":props[0x001A].data_as_string if 0x001A in props else _text(getattr(message,"message_class",""),message),
            "auto_submitted":str(mail.get("Auto-Submitted","")), "report_type":mail.get_param("report-type") or "",
            "failed_to":str(mail.get("X-Failed-Recipients","")),
            "subject": message.subject or str(mail.get("Subject", "")), "sender": message.sender_name or name,
            "sender_address": address or (props[0x5D01].data_as_string if 0x5D01 in props else ""),
            "to": fallback("To", 0x0E04), "cc": fallback("Cc", 0x0E03),
            "received_at": timestamp(message.delivery_time), "sent_at": timestamp(message.client_submit_time),
            "has_attachments": bool(message.number_of_attachments), "recipients": recipients}, headers


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = set()

    def handle_starttag(self, tag, attrs):
        if tag in {"head", "script", "style"}:
            self.hidden.add(tag)
        elif tag in {"br", "p", "div", "tr", "li", "blockquote"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        self.hidden.discard(tag)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def body(message):
    text = _text(message.plain_text_body, message)
    if text.strip():
        return text, "plain"
    html = message.html_body
    if html:
        parser = _HTMLText()
        parser.feed(_text(html, message))
        parser.close()
        text = "".join(parser.parts).strip()
    return (text, "html") if text else ("", "unavailable")


def attachment_info(attachment, number):
    values = _properties(attachment, {0x3705, 0x370E, 0x7FFE})
    return {"number": number, "name": attachment.long_filename or "", "size": attachment.size,
            "method": values[0x3705].data_as_integer if 0x3705 in values else None,
            "mime_type": values[0x370E].data_as_string if 0x370E in values else "",
            "hidden": values[0x7FFE].data_as_boolean if 0x7FFE in values else False}


def reports(message,info):
    if not info.get("has_attachments") or kind(info) not in ("failed","report"):
        return
    items=[]
    def descriptors():
        for i,item in enumerate(message.attachments):
            items.append(item)
            yield attachment_info(item,i)
    def load(meta,limit):
        if meta["method"] not in (1,None) or not meta["size"]:
            return
        raw=items[meta["number"]].read_buffer(min(limit+1,meta["size"]))
        return raw if len(raw)==meta["size"] else None
    extract(info,descriptors(),load)


def locate(root, coordinates, identifier):
    folder = root
    for index in coordinates[:-1]:
        if index >= folder.number_of_sub_folders:
            raise ValueError("Расположение письма в кэше изменилось. Повторите поиск.")
        folder = folder.get_sub_folder(index)
    index = coordinates[-1]
    if index < folder.number_of_sub_messages:
        message = folder.get_sub_message(index)
        if message.identifier == identifier:
            return message
    raise ValueError("Расположение письма в кэше изменилось. Повторите поиск.")


def folders(folder, path=(), labels=(), direction="other"):
    name = folder.name or ""
    key = normalize_text(name)
    if key in _IGNORE:
        return
    if key in _INBOX:
        direction = "in"
    elif key in _SENT:
        direction = "out"
    here = (*labels, name) if name else labels
    yield folder, path, "/".join(here), direction
    for index, child in enumerate(folder.sub_folders):
        yield from folders(child, (*path, index), here, direction)


def search(root, file_id, name, args):
    matches, errors, limited = [], [], []
    examined, folder_count = 0, 0
    for folder, path, label, direction in folders(root):
        if args["folder_scope"] == "inbox_sent" and direction == "other":
            continue
        folder_count += 1
        count = folder.number_of_sub_messages
        floor = max(0, count - args["scan_limit"])
        if floor:
            limited.append({"mailbox": name, "folder": label, "examined": count - floor, "limited": True})
        failed = 0
        for index in range(count - 1, floor - 1, -1):
            examined += 1
            try:
                message = folder.get_sub_message(index)
                received, sent = timestamp(message.delivery_time), timestamp(message.client_submit_time)
                time = (sent or received) if direction == "out" else (received or sent)
                day = time[:10]
                if ((args["from_date"] and day < args["from_date"])
                        or (args["to_date"] and (not day or day > args["to_date"]))):
                    continue
                locator = ".".join(map(str, (*path, index)))
                ref = f"outlook-cache:{file_id}:{locator}:{message.identifier}"
                info, _ = fields(message, ref)
                if args.get("reply_to") and direction=="in":
                    reports(message,info)
                    if info.get("dsn",{}).get("partial"):
                        limited.append({"mailbox":name,"folder":label,"examined":index,"limited":True})
                if args.get("reply_to") and (direction!="in" or not linked(info,args["reply_to"])):
                    continue
                sender = normalize_text(info["sender"] + " " + info["sender_address"])
                if args["sender"] and args["sender"] not in sender:
                    continue
                haystack = normalize_text(" ".join((info["subject"], sender, info["to"], info["cc"])))
                if any(term not in haystack for term in args["terms"]) and args["include_body"]:
                    text, _ = body(message)
                    haystack += " " + normalize_text(text)
                if all(term in haystack for term in args["terms"]):
                    matches.append({**info, "date": time, "direction": direction, "mailbox": name, "folder": label})
            except (OSError, ValueError, UnicodeError, RuntimeError) as error:
                failed += 1
                if failed == 1:
                    errors.append({"mailbox": name, "folder": label, "error": str(error)})
        if failed:
            errors[-1]["unread_messages"] = failed
    matches.sort(key=lambda item: (datetime.fromisoformat(item["date"]).timestamp() if item["date"]
                                   else float("-inf"), item["reference"]), reverse=True)
    return {"messages": matches[:args["limit"]], "matched": len(matches), "errors": errors,
            "limited_folders": limited, "examined": examined, "folders_searched": folder_count,
            "complete": not errors and not limited and bool(folder_count)}


def read_message(message, reference, args, directory=None, remaining=0):
    info, headers = fields(message, reference)
    if directory is None:
        reports(message,info)
    text, body_format = body(message)
    attachments = []
    if directory is not None:
        header_path = directory / "headers.txt"
        header_path.write_text(headers, encoding="utf-8", newline="")
        text_path = directory / "message.txt"
        text_path.write_text("\n".join(f"{key}: {info[key]}" for key in
                             ("subject", "sender", "sender_address", "to", "cc", "received_at", "sent_at",
                              "message_id")) + "\n\n" + text, encoding="utf-8", newline="\n")
        remaining -= header_path.stat().st_size + text_path.stat().st_size
        if remaining < 0:
            raise ValueError("Превышен объём выгрузки Outlook. Разделите письма на несколько пакетов.")
    for number, item in enumerate(message.attachments):
        attachment = attachment_info(item, number)
        attachments.append(attachment)
        if directory is None:
            continue
        if attachment["method"] not in (None, 1):
            attachment["export_error"] = "Кэш Outlook не содержит отдельного файла для вложения этого типа."
            continue
        size = attachment["size"]
        if size > remaining:
            raise ValueError("Превышен объём выгрузки Outlook. Разделите письма на несколько пакетов.")
        destination = directory / str(number)
        try:
            with destination.open("wb") as stream:
                unread = size
                while unread:
                    chunk = item.read_buffer(min(unread, 1024 * 1024))
                    if not chunk or len(chunk) > unread:
                        raise OSError("Кэш Outlook вернул только часть вложения.")
                    stream.write(chunk)
                    unread -= len(chunk)
        except (OSError, RuntimeError) as error:
            destination.unlink(missing_ok=True)
            attachment["export_error"] = str(error)
        else:
            remaining -= size
            attachment["file"] = str(number)
    result = {**info, "attachments": attachments, "origin": "cache", "body_format": body_format}
    if directory is not None:
        return result, remaining
    offset, length = args["offset"], args["max_chars"]
    return {**result, "body": text[offset:offset + length], "body_length": len(text),
            "next_offset": offset + length if offset + length < len(text) else None}


def dispatch(operation, args):
    files = cache_files()
    if operation == "cache_status":
        return {"mailboxes": [{"id": key, "name": path.stem, "default": False,
                               "modified_at": timestamp(datetime.fromtimestamp(path.stat().st_mtime, timezone.utc))}
                              for key, path in files.items()]}
    if operation == "cache_search":
        key = args["mailbox"]
        path = files[key]
        with open_cache(path) as root:
            return search(root, key, path.stem, args)
    if operation == "cache_read":
        key, coordinates, identifier = parse_reference(args["reference"])
        with open_cache(files[key]) as root:
            return read_message(locate(root, coordinates, identifier), args["reference"], args)
    remaining = args["max_bytes"]
    records = []
    for index, reference in enumerate(args["references"]):
        key, coordinates, identifier = parse_reference(reference)
        directory = Path(args["directory"], str(index))
        directory.mkdir()
        with open_cache(files[key]) as root:
            info, remaining = read_message(locate(root, coordinates, identifier), reference, args, directory, remaining)
        records.append(info)
    return records


def main():
    try:
        request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        response = {"result": dispatch(request["operation"], request["args"])}
    except Exception as error:
        response = {"error": str(error) or type(error).__name__}
    sys.stdout.buffer.write(json.dumps(response, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
