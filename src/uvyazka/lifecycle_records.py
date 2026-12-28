"""Correspondence checks in a plan. The file registry remains the evidence store."""
import json
import re
from collections import defaultdict

KINDS = dict(attachment_check="Проверка приложения", instruction="Резолюция",
             instruction_action="Контроль и исполнение", filing="Направление в дело")
REQUIRED = dict(attachment_check=["attachment_name"], instruction=["event_on", "assessment", "issuer"],
                instruction_action=["event_on", "instruction_step"],
                filing=["event_on", "file_index", "file_year", "position_title"])
FIELDS = {k:set(v) for k,v in REQUIRED.items()}
FIELDS["instruction"].add("due_on")
MARKS = dict(listed={"name", "sheets", "copies"}, in_text={"sheets", "copies"},
             bound_copy={"name", "copies"}, nested_total={"name", "sheets"}, no_mark=set())
PAIRS = {"name":"Наименование", "sheets":"Листы", "copies":"Экземпляры"}
FIELDS["attachment_check"].update({"mark_type"} | {p+k for p in ("mark_","inventory_") for k in PAIRS})
OPTIONS = dict(instruction_step=("supervise", "fulfil"), mark_type=tuple(MARKS))
LABELS = dict(attachment_name="Имя заявленного файла", issuer="Автор резолюции",
              instruction_step="Действие по резолюции", file_index="Индекс дела",
              file_year="Год по номенклатуре", position_title="Должность ответственного")
LABELS["mark_type"] = "Вид отметки о приложении"
for _field, _title in PAIRS.items():
    LABELS["mark_"+_field] = _title+" в отметке"
    LABELS["inventory_"+_field] = _title+" в описи"
HINTS = dict(attachment_check="Выберите обращение и при необходимости ответ с письмом Outlook. Документ задаёт ожидаемую редакцию файла. Для сверки описи выберите вид отметки и внесите данные обеих сторон. В основании укажите источник описи.",
             instruction="Выберите обращение. Внесите исполнителей в поле ответственного, поручение и автора. Приложите документ резолюции.",
             instruction_action="Выберите одну резолюцию. Приложите документ контроля или исполнения и укажите ответственного.",
             filing="Выберите обращение и запись о закрытии. Укажите оформителя, должность и приложите документ с отметкой о направлении в дело.")


def validate(row):
    if row["kind"] == "attachment_check":
        for field in PAIRS:
            for prefix in ("mark_", "inventory_"):
                value = row.get(prefix+field)
                if value and not row.get("mark_type"):
                    raise ValueError("Выберите вид отметки для сверки с описью")
                if value and field != "name" and not re.fullmatch("[1-9][0-9]{0,6}",value):
                    raise ValueError("Укажите положительное целое количество листов или экземпляров")
    if row["kind"] == "filing" and not re.fullmatch("[1-9][0-9]{3}", row["file_year"]):
        raise ValueError("Укажите четырёхзначный год дела")
    if row["kind"] == "instruction" and row.get("due_on","9999") < row["event_on"]:
        raise ValueError("Срок исполнения раньше резолюции")


def inventory(row):
    if not row.get("mark_type"):
        return []
    def norm(s):
        return " ".join(s.casefold().split())
    checks = []
    for field, title in PAIRS.items():
        a, b = row.get("mark_"+field), row.get("inventory_"+field)
        if field not in MARKS[row["mark_type"]]:
            status = "na"
        elif not a or not b:
            status = "missing"
        else:
            status = "match" if norm(a)==norm(b) else "different"
        checks.append(dict(field=field, title=title, declared=a, inventory=b, status=status))
    return checks


def mail_files(workspace, project, db, rows, row):
    parents = [rows[k] for k in row.get("depends", [])]
    letters = [r for r in parents if r["kind"] == "complaint_event"] or [
        r for r in parents if r["kind"] == "complaint"]
    anchors = [a for r in letters for a in r.get("communications", []) if a.get("channel") == "outlook"]
    if len(anchors) != 1:
        return dict(status="no_letter", files=[])
    anchor = anchors[0]
    data = db.execute("""select b.sources, d.relative_path from project_register_rows b
        join documents d on d.doc_id=? where b.register_id='correspondence' and b.row_id=?""",
        (anchor["doc_id"], anchor["row_id"])).fetchone()
    if not data:
        return dict(status="no_letter", files=[])
    sources = json.loads(data[0])
    body = next((s for s in sources if s.get("path")==data[1] and s.get("sha256")==anchor["sha256"]
                 and not s.get("attachment") and s.get("outlook_reference")), None)
    if not body:
        return dict(status="no_letter", files=[])
    files = []
    for ref in sources:
        name = ref.get("attachment")
        if not name or ref.get("outlook_reference") != body["outlook_reference"]:
            continue
        if name.strip().casefold() != row["attachment_name"].strip().casefold():
            continue
        doc = db.execute("select doc_id,sha256,index_status from documents where relative_path=?",
                         (ref["path"],)).fetchone()
        status = "missing"
        if doc:
            live = workspace.source_state(project,doc["doc_id"],full_hash=True,_db=db)["status"]
            if doc["sha256"] != ref["sha256"] or live != "content_hash_matches":
                status = "changed"
            elif doc["index_status"] != "text_indexed":
                status = "unread"
            elif not row.get("document"):
                status = "unverified"
            else:
                status = "match" if doc["sha256"] == row["document"]["sha256"] else "different"
        files.append(dict(path=ref["path"], sha256=ref["sha256"], status=status))
    status = "duplicate" if len(files)>1 else files[0]["status"] if files else "missing"
    return dict(status=status, files=files)


ATTACHMENT_STATUS = dict(no_letter="Нужно одно письмо Outlook", missing="Файл отсутствует среди доступных вложений",
    duplicate="Несколько вложений с этим именем", changed="Файл изменился или недоступен",
    unread="Содержимое вложения не прочитано", different="Редакция вложения отличается",
    unverified="Файл найден, укажите ожидаемую редакцию", match="Редакция совпала")


def analyse(rows, ids, one, refs, external, stale, flag, has_record, tickets):
    instructions, actions, attachments, filings = {}, defaultdict(list), {}, {}
    for key in ids:
        r = rows[key]
        kind = r["kind"]
        if kind not in KINDS:
            continue
        if kind == "instruction_action":
            target = one(key,"instruction","Резолюция")
            if r["event_on"] < rows[target]["event_on"]:
                raise ValueError("Дата действия раньше резолюции")
            actions[target].append(key)
            continue
        ticket = one(key, "complaint", "Обращение заказчика")
        events = refs(key,"complaint_event")
        if len(events)>1 or any(k not in tickets[ticket]["events"] for k in events):
            raise ValueError("Выберите одно действие по этому обращению")
        if kind == "attachment_check":
            result = external.get(key,{}).get("mail_files",dict(status="no_letter",files=[]))
            status = result["status"]
            if key in stale and status in {"match", "unverified"}:
                status = "changed"
            if status != "match":
                flag(key, ATTACHMENT_STATUS[status])
            attachments[key] = dict(ticket=ticket, status=status, label=ATTACHMENT_STATUS[status],
                                    files=result["files"])
            checks = inventory(r)
            if checks:
                attachments[key]["inventory"] = checks
                for check in checks:
                    if check["status"] in {"different","missing"}:
                        reason = "расхождение с описью" if check["status"]=="different" else "недостаточно данных для сверки описи"
                        flag(key, check["title"]+" · "+reason)
        elif kind == "instruction":
            if r["event_on"] < rows[ticket]["event_on"]:
                raise ValueError("Резолюция раньше получения обращения")
            instructions[key] = dict(ticket=ticket)
        else:
            close = one(key,"complaint_event","Закрытие обращения")
            if rows[close]["response_step"] != "close_case" or r["event_on"] < rows[close]["event_on"]:
                raise ValueError("Направление в дело возможно после записи о закрытии")
            current = tickets[ticket]["status"]=="closed" and tickets[ticket]["last"]==close
            if not current:
                flag(key, "Отметка относится к прежнему или неподтверждённому закрытию")
            filings[key] = dict(ticket=ticket, close=close, current=current and has_record(key))
    for key, info in instructions.items():
        events = sorted(actions[key], key=lambda k: (rows[k]["event_on"],k))
        valid = [k for k in events if has_record(k)]
        control = [k for k in valid if rows[k]["instruction_step"]=="supervise"]
        done = [k for k in valid if rows[k]["instruction_step"]=="fulfil"]
        if len(done)>1 or len(control)>1:
            raise ValueError("Повторная отметка по резолюции")
        if control and done and rows[control[0]]["event_on"]>rows[done[0]]["event_on"]:
            raise ValueError("Постановка на контроль позже исполнения")
        status = "done" if done else "controlled" if control else "assigned"
        if not has_record(key) or len(valid)!=len(events):
            status = "recheck"
        completed = rows[done[0]]["event_on"] if done and status!="recheck" else None
        if completed and completed>rows[key].get("due_on","9999"):
            flag(key, "Поручение исполнено позже срока")
        if status!="done":
            flag(key, "Проверьте исполнение резолюции")
        info.update(status=status, completed=completed, actions=events)
    locations = defaultdict(set)
    for key, entry in filings.items():
        if entry["current"]:
            locations[entry["close"]].add((rows[key]["file_index"], rows[key]["file_year"]))
    for key, entry in filings.items():
        if entry["current"] and len(locations[entry["close"]]) > 1:
            entry["current"] = False
            flag(key, "Для одного закрытия указаны разные дела. Уточните место хранения")
    for ticket, info in tickets.items():
        if info["status"]=="closed" and not any(f["current"] and f["ticket"]==ticket for f in filings.values()):
            flag(ticket, "Нет подтверждённой отметки о направлении в дело")
    return {k:v for k,v in dict(instructions=instructions, attachments=attachments, filings=filings).items() if v}
