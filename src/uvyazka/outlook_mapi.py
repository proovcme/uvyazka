"""Isolated Windows Extended MAPI reader for the local Outlook profile."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

from .outlook_mail import make_reference, parse_reference
from .outlook_delivery import headers,linked,kind
from .outlook_dsn import extract


_STORE_PROVIDER_KINDS = {
    bytes.fromhex("78b2fa70aff711cd9bc800aa002fc45a"): "public",
    bytes.fromhex("9eb4770074e411ce8c5e00aa004254e2"): "delegate",
}
_PR_SMTP_ADDRESS_W = 0x39FE001F


class OutlookMAPI:
    def __init__(self):
        import pythoncom
        from win32com import storagecon
        from win32com.mapi import mapi, mapitags

        self.com = pythoncom
        self.storage = storagecon
        self.mapi = mapi
        self.tags = mapitags
        self.smtp = 0x5D01001F
        self.internet_id = 0x1035001F

    @contextmanager
    def session(self):
        mapi = self.mapi
        mapi.MAPIInitialize(None)
        try:
            flags = (mapi.MAPI_EXTENDED | mapi.MAPI_USE_DEFAULT | mapi.MAPI_NEW_SESSION
                     | mapi.MAPI_NO_MAIL | mapi.MAPI_TIMEOUT_SHORT)
            session = mapi.MAPILogonEx(0, self.profile(), "", flags)
            try:
                yield session
            finally:
                session.Logoff(0, 0, 0)
        finally:
            mapi.MAPIUninitialize()

    @staticmethod
    def profile():
        from winreg import HKEY_CURRENT_USER, OpenKey, QueryValueEx

        office = r"Software\Microsoft\Office"
        keys = [office + f"\\{version}\\Outlook" for version in ("16.0", "15.0", "14.0")]
        keys.append(r"Software\Microsoft\Windows NT\CurrentVersion\Windows Messaging Subsystem\Profiles")
        for path in keys:
            try:
                with OpenKey(HKEY_CURRENT_USER, path) as key:
                    name = QueryValueEx(key, "DefaultProfile")[0]
            except FileNotFoundError:
                continue
            if name:
                return name
        return "Outlook"

    @staticmethod
    def properties(values):
        return {tag: value for tag, value in values if tag & 0xFFFF != 0x000A}

    def read_properties(self, item, tags):
        return self.properties(item.GetProps(tags, self.mapi.MAPI_UNICODE)[1])

    def rows(self, table, tags):
        table.SetColumns(tags, 0)
        while rows := table.QueryRows(128, 0):
            yield from map(self.properties, rows)

    def stores(self, session):
        t = self.tags
        for row in self.rows(session.GetMsgStoresTable(0),
                             (t.PR_ENTRYID, t.PR_DISPLAY_NAME_W, t.PR_DEFAULT_STORE, t.PR_MDB_PROVIDER)):
            if entry := row.get(t.PR_ENTRYID):
                yield {"id": entry.hex(), "name": row.get(t.PR_DISPLAY_NAME_W) or entry.hex(),
                       "default": bool(row.get(t.PR_DEFAULT_STORE)),
                       "kind": _STORE_PROVIDER_KINDS.get(row.get(t.PR_MDB_PROVIDER), "mailbox")}

    def open_store(self, session, entry):
        mapi = self.mapi
        return session.OpenMsgStore(0, entry, None, mapi.MDB_NO_DIALOG | mapi.MDB_NO_MAIL | mapi.MDB_TEMPORARY)

    def folders(self, store, scope):
        mapi, t = self.mapi, self.tags
        try:
            inbox = store.GetReceiveFolder("IPM.Note", 0)[0]
        except self.com.com_error:
            inbox = None
        properties = self.read_properties(
            store, (t.PR_IPM_SENTMAIL_ENTRYID, t.PR_IPM_SUBTREE_ENTRYID, t.PR_IPM_WASTEBASKET_ENTRYID))
        sent = properties.get(t.PR_IPM_SENTMAIL_ENTRYID)
        subtree = properties.get(t.PR_IPM_SUBTREE_ENTRYID)
        if scope == "all" and subtree:
            roots = [(subtree, "sent" if subtree == sent else "other", "")]
        else:
            roots = [(entry, direction, "") for entry, direction in ((inbox, "in"), (sent, "out")) if entry]
        if not roots:
            raise ValueError("В хранилище Outlook не найдены папки почты.")
        visited = {properties.get(t.PR_IPM_WASTEBASKET_ENTRYID)}
        while roots:
            entry, direction, parent = roots.pop(0)
            if entry in visited:
                continue
            visited.add(entry)
            folder = store.OpenEntry(entry, None, 0)
            props = self.read_properties(folder, (t.PR_DISPLAY_NAME_W, t.PR_CONTAINER_CLASS_W))
            label = props.get(t.PR_DISPLAY_NAME_W, "").strip()
            name = "/".join(filter(None, (parent, label)))
            if entry == inbox:
                direction = "in"
            elif entry == sent:
                direction = "out"
            container = props.get(t.PR_CONTAINER_CLASS_W, "")
            if not container or container.casefold().startswith("ipf.note"):
                yield folder, name, direction
            for child in self.rows(folder.GetHierarchyTable(0), (t.PR_ENTRYID,)):
                if child_entry := child.get(t.PR_ENTRYID):
                    roots.append((child_entry, direction, name))

    @staticmethod
    def timestamp(value):
        if not isinstance(value, datetime):
            return ""
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone().isoformat(timespec="seconds")

    def metadata_tags(self):
        t = self.tags
        return (t.PR_ENTRYID, t.PR_SUBJECT_W, t.PR_SENDER_NAME_W, t.PR_SENDER_EMAIL_ADDRESS_W,
                self.smtp, self.internet_id, 0x1042001F, 0x1046001F, t.PR_DISPLAY_TO_W, t.PR_DISPLAY_CC_W,
                t.PR_MESSAGE_DELIVERY_TIME, t.PR_CLIENT_SUBMIT_TIME, t.PR_HASATTACH, t.PR_MESSAGE_CLASS_W)

    def metadata(self, row, reference):
        t = self.tags
        return {
            "reference": reference, "message_id": row.get(self.internet_id, ""),
            "in_reply_to":row.get(0x1042001F,""),"original_id":row.get(0x1046001F,""),
            "message_class":row.get(t.PR_MESSAGE_CLASS_W,""),
            "subject": row.get(t.PR_SUBJECT_W, ""), "sender": row.get(t.PR_SENDER_NAME_W, ""),
            "sender_address": row.get(self.smtp) or row.get(t.PR_SENDER_EMAIL_ADDRESS_W, ""),
            "to": row.get(t.PR_DISPLAY_TO_W, ""), "cc": row.get(t.PR_DISPLAY_CC_W, ""),
            "received_at": self.timestamp(row.get(t.PR_MESSAGE_DELIVERY_TIME)),
            "sent_at": self.timestamp(row.get(t.PR_CLIENT_SUBMIT_TIME)),
            "has_attachments": bool(row.get(t.PR_HASATTACH)),
        }

    def search(self, session, args):
        t = self.tags
        stores = list(self.stores(session))
        key = args["mailbox"].casefold()
        if key:
            stores = [s for s in stores if key in (s["id"], s["name"].casefold())]
            if not stores:
                raise ValueError("Хранилище не найдено. Проверьте outlook_status.")
        from .outlook_mail import normalize_text

        matches, errors, counts = [], [], []
        for item in stores:
            entry = bytes.fromhex(item["id"])
            try:
                store = self.open_store(session, entry)
                for folder, name, direction in self.folders(store, args["folder_scope"]):
                    count = {"mailbox": item["name"], "folder": name, "examined": 0, "limited": False}
                    counts.append(count)
                    try:
                        self.search_folder(store, folder, count, matches, args, entry, direction, normalize_text)
                    except self.com.com_error as error:
                        errors.append({"mailbox": item["name"], "folder": name, "error": str(error)})
            except (self.com.com_error, ValueError) as error:
                errors.append({"mailbox": item["name"], "error": str(error)})
        matches.sort(key=lambda result: (datetime.fromisoformat(result["date"]).timestamp() if result["date"]
                                          else float("-inf"), result["reference"]), reverse=True)
        return {"messages": matches[:args["limit"]], "matched": len(matches),
                "complete": not errors and not any(count["limited"] for count in counts),
                "mailboxes": [store["name"] for store in stores],
                "folders_searched": len(counts), "examined": sum(count["examined"] for count in counts),
                "limited_folders": [count for count in counts if count["limited"]], "errors": errors}

    def search_folder(self, store, folder, count, matches, args, entry, direction, normalize_text):
        mapi, t = self.mapi, self.tags
        table = folder.GetContentsTable(0)
        tag = t.PR_CLIENT_SUBMIT_TIME if direction == "out" else t.PR_MESSAGE_DELIVERY_TIME
        try:
            table.SortTable((((tag, mapi.TABLE_SORT_DESCEND),),), 0)
            ordered = True
        except self.com.com_error:
            ordered = False
        for row in self.rows(table, self.metadata_tags()):
            if count["examined"] == args["scan_limit"]:
                count["limited"] = True
                return
            count["examined"] += 1
            message_entry = row.get(t.PR_ENTRYID)
            if not message_entry or not row.get(t.PR_MESSAGE_CLASS_W, "").casefold().startswith(("ipm.note","report.")):
                continue
            info = self.metadata(row, make_reference(entry, message_entry))
            primary_date = self.timestamp(row.get(tag))[:10]
            date = (info["sent_at"] or info["received_at"]) if direction == "out" else (
                info["received_at"] or info["sent_at"])
            day = date[:10]
            if (args["from_date"] and primary_date and primary_date < args["from_date"]
                    and ordered and direction != "other"):
                return
            if ((args["from_date"] and day < args["from_date"])
                    or (args["to_date"] and (not day or day > args["to_date"]))):
                continue
            if args.get("reply_to"):
                if direction!="in" or not (linked(info,args["reply_to"]) or kind(info) in ("failed","report")):
                    continue
                message=store.OpenEntry(message_entry,None,0)
                self.transport(message,info)
                if info.get("has_attachments") and kind(info) in ("failed","report"):
                    self.reports(message,info,self.attachment_rows(message))
                    if info.get("dsn",{}).get("partial"):
                        count["limited"]=True
                if not linked(info,args["reply_to"]):
                    continue
            sender = normalize_text(info["sender"] + " " + info["sender_address"])
            if args["sender"] and args["sender"] not in sender:
                continue
            haystack = normalize_text(" ".join((info["subject"], sender, info["to"], info["cc"])))
            terms = args["terms"]
            if any(term not in haystack for term in terms) and args["include_body"]:
                message = store.OpenEntry(message_entry, None, 0)
                haystack += " " + normalize_text(self.body(message))
            if all(term in haystack for term in terms):
                matches.append({**info, "date": date, "direction": direction,
                                "mailbox": count["mailbox"], "folder": count["folder"]})

    def body(self, message):
        t = self.tags
        props = self.read_properties(message, (t.PR_BODY_W,))
        if t.PR_BODY_W in props:
            return props[t.PR_BODY_W]
        try:
            stream = message.OpenProperty(t.PR_BODY_W, self.com.IID_IStream, 0, 0)
        except self.com.com_error as error:
            if error.hresult & 0xFFFFFFFF == 0x8004010F:  # MAPI_E_NOT_FOUND
                return ""
            raise
        data = bytearray()
        while chunk := stream.Read(1024 * 1024):
            data.extend(chunk)
            if len(data) > 16 * 1024 * 1024:
                raise ValueError("Текст письма Outlook превышает допустимый размер.")
        return data.decode("utf-16-le").lstrip("\ufeff").rstrip("\0")

    def recipients(self, message):
        t = self.tags
        tags = (t.PR_DISPLAY_NAME_W, t.PR_RECIPIENT_TYPE, t.PR_EMAIL_ADDRESS_W, _PR_SMTP_ADDRESS_W)
        return [{"name": row.get(t.PR_DISPLAY_NAME_W, ""), "type": row.get(t.PR_RECIPIENT_TYPE),
                 "address": row.get(_PR_SMTP_ADDRESS_W) or row.get(t.PR_EMAIL_ADDRESS_W, "")}
                for row in self.rows(message.GetRecipientTable(0), tags)]

    def attachment_rows(self, message):
        t = self.tags
        tags = (t.PR_ATTACH_NUM, t.PR_ATTACH_LONG_FILENAME_W, t.PR_ATTACH_FILENAME_W,
                t.PR_ATTACH_SIZE, t.PR_ATTACH_METHOD, 0x370E001F, 0x7FFE000B)
        for row in self.rows(message.GetAttachmentTable(0), tags):
            number = row.get(t.PR_ATTACH_NUM)
            if number is not None:
                if not (row.get(t.PR_ATTACH_LONG_FILENAME_W) or row.get(t.PR_ATTACH_FILENAME_W)):
                    attachment = message.OpenAttach(number, None, 0)
                    row.update(self.read_properties(attachment, tags[1:]))
                yield {"number": number, "name": row.get(t.PR_ATTACH_LONG_FILENAME_W)
                       or row.get(t.PR_ATTACH_FILENAME_W) or "", "size": row.get(t.PR_ATTACH_SIZE),
                       "method": row.get(t.PR_ATTACH_METHOD), "mime_type": row.get(0x370E001F, ""),
                       "hidden": bool(row.get(0x7FFE000B))}

    def reports(self,message,info,attachments):
        def load(item,limit):
            try:
                entry=message.OpenAttach(item["number"],None,0)
                if item["method"]==5:
                    original=entry.OpenProperty(self.tags.PR_ATTACH_DATA_OBJ,self.mapi.IID_IMessage,0,0)
                    return self.read_properties(original,(self.internet_id,)).get(self.internet_id,"")
                if item["method"]==1:
                    stream=entry.OpenProperty(self.tags.PR_ATTACH_DATA_BIN,self.com.IID_IStream,0,0)
                    return stream.Read(limit+1)
            except self.com.com_error:
                return None
        extract(info,attachments,load)

    def transport(self,message,info):
        raw=self.read_properties(message,(0x007D001F,)).get(0x007D001F)
        for k,v in headers(raw).items():
            if v and not info.get(k):
                info[k]=v

    def open_message(self, session, reference):
        store_id, entry_id = parse_reference(reference)
        store = self.open_store(session, store_id)
        message = store.OpenEntry(entry_id, None, 0)
        info = self.metadata(self.read_properties(message, self.metadata_tags()), reference)
        self.transport(message,info)
        return store, message, info

    def read(self, session, args):
        store, message, info = self.open_message(session, args["reference"])
        body = self.body(message)
        offset, length = args["offset"], args["max_chars"]
        attachments=list(self.attachment_rows(message))
        self.reports(message,info,attachments)
        return {**info, "attachments": attachments,
                "recipients": self.recipients(message),
                "body": body[offset:offset + length], "body_length": len(body),
                "next_offset": offset + length if offset + length < len(body) else None}

    def save_msg(self, message, path):
        mapi, t, storage = self.mapi, self.tags, self.storage
        flags = storage.STGM_READWRITE | storage.STGM_SHARE_EXCLUSIVE | storage.STGM_CREATE
        target = self.com.StgCreateDocfile(str(path), flags, 0)
        copy = mapi.OpenIMsgOnIStg(0, None, target, None, 0, mapi.MAPI_UNICODE)
        omit = (t.PR_ACCESS, t.PR_ENTRYID, t.PR_STORE_SUPPORT_MASK)
        status, problems = message.CopyTo(None, omit, 0, None, mapi.IID_IMessage, copy, 0, True)
        if status != 0 or any(problem[1] in (t.PR_MESSAGE_ATTACHMENTS, t.PR_BODY_W) for problem in problems or ()):
            raise RuntimeError("Outlook не смог полностью скопировать письмо в MSG.")
        copy.SaveChanges(0)
        target.Commit(0)

    def save_attachment(self, message, attachment, path, max_bytes):
        t = self.tags
        entry = message.OpenAttach(attachment["number"], None, 0)
        if attachment["method"] == 5:
            embedded = entry.OpenProperty(t.PR_ATTACH_DATA_OBJ, self.mapi.IID_IMessage, 0, 0)
            self.save_msg(embedded, path)
            return path.stat().st_size
        stream = entry.OpenProperty(t.PR_ATTACH_DATA_BIN, self.com.IID_IStream, 0, 0)
        count = 0
        with path.open("wb") as target:
            while chunk := stream.Read(1024 * 1024):
                count += len(chunk)
                if count > max_bytes:
                    raise ValueError("Превышен объём выгрузки Outlook. Разделите письма на несколько пакетов.")
                target.write(chunk)
        return count

    def export(self, session, args):
        root = Path(args["directory"])
        result = []
        remaining = args["max_bytes"]
        for index, reference in enumerate(args["references"]):
            directory = root / str(index)
            directory.mkdir()
            store, message, info = self.open_message(session, reference)
            body = self.body(message)
            attachments = list(self.attachment_rows(message))
            target = directory / "message.msg"
            self.save_msg(message, target)
            remaining -= target.stat().st_size
            recipients = self.recipients(message)
            text = "\n".join(f"{title}: {info[key]}" for title, key in (
                ("Тема", "subject"), ("От", "sender"), ("Адрес отправителя", "sender_address"),
                ("Кому", "to"), ("Копия", "cc"), ("Получено", "received_at"), ("Отправлено", "sent_at"),
                ("Internet Message-ID", "message_id")))
            for recipient in recipients:
                label = {1: "Кому", 2: "Копия", 3: "Скрытая копия"}.get(recipient["type"], "Получатель")
                text += f"\n{label}: {recipient['name']} <{recipient['address']}>"
            text += "\n\n" + body
            target = directory / "message.txt"
            target.write_text(text, encoding="utf-8", newline="\n")
            remaining -= target.stat().st_size
            if remaining < 0:
                raise ValueError("Превышен объём выгрузки Outlook. Разделите письма на несколько пакетов.")
            for attachment in attachments:
                name = str(attachment["number"])
                if attachment["method"] not in (1, 5):
                    attachment["export_error"] = "Вложение доступно через исходное письмо (тип MAPI)."
                    continue
                if (attachment["size"] or 0) > remaining:
                    raise ValueError("Превышен объём выгрузки Outlook. Разделите письма на несколько пакетов.")
                try:
                    remaining -= self.save_attachment(message, attachment, directory / name, remaining)
                except self.com.com_error as error:
                    (directory / name).unlink(missing_ok=True)
                    attachment["export_error"] = str(error)
                    continue
                if remaining < 0:
                    raise ValueError("Превышен объём выгрузки Outlook. Разделите письма на несколько пакетов.")
                attachment["file"] = name
            result.append({**info, "attachments": attachments, "recipients":recipients})
        return result


def main():
    try:
        request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        backend = OutlookMAPI()
        with backend.session() as session:
            operation = request["operation"]
            if operation == "status":
                result = {"mailboxes": list(backend.stores(session))}
            else:
                result = {"search": backend.search, "read": backend.read,
                          "export": backend.export}[operation](session, request["args"])
    except Exception as error:
        response = {"error": str(error) or type(error).__name__}
    else:
        response = {"result": result}
    sys.stdout.buffer.write(json.dumps(response, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
