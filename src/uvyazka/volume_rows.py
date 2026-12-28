"""Import selected rows of indexed spreadsheets into an immutable work statement."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, localcontext
import json
import re

from .core import connection
from .document_tables import bounded, fingerprint, number
from .review_work import identifier, text

ROLES = {"quantity": "ВОР", "estimate": "Смета", "contract_quantity": "Договор",
         "actual": "Обмер", "claimed": "Акт"}
PERIODIC = ("actual", "claimed")
TYPES = (".xlsx", ".xlsm", ".csv", ".tsv")


def _date(value):
    try:
        if not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value:
            raise ValueError
    except ValueError:
        raise ValueError("Укажите дату в формате ГГГГ-ММ-ДД")
    return value


def _source(ws, project, db, doc_id, sha256):
    text(doc_id, "документ", 100)
    rec, _ = ws.source_record(project, doc_id, _db=db)
    if rec["extension"] not in TYPES or rec["index_status"] != "text_indexed":
        raise ValueError("Выберите прочитанную таблицу XLSX, XLSM, CSV или TSV")
    if (not sha256 or rec["sha256"] != sha256 or
            ws.source_state(project, doc_id, full_hash=True, _db=db)["status"] != "content_hash_matches"):
        raise ValueError("Таблица изменилась или недоступна. Обновите индекс и выберите строку заново")
    return rec


def _line(page):
    loc = json.loads(page["locator"])
    if loc.get("kind") == "excel_row":
        cells = {c["cell"]: dict(value=c["value"], usable=c["type"] not in ("f", "e", "b"))
                 for c in loc["cells"]}
    elif loc.get("kind") == "csv_row":
        cells = {str(i): dict(value=v, usable=True) for i,v in enumerate(loc["cells"],1) if v.strip()}
    else:
        raise ValueError("Не удалось прочитать адрес ячеек")
    return dict(page_number=page["page_number"], sheet=loc.get("sheet"), row_number=loc["row"], cells=cells)


def browse_rows(ws, project, doc_id, sha256, offset=0, query=""):
    number(offset,"offset",0)
    if not isinstance(query,str) or len(query)>150:
        raise ValueError("Сократите запрос")
    with connection(ws.db_path(project), readonly=True) as db:
        db.execute("begin")
        doc = _source(ws, project, db, doc_id, sha256)
        pages = db.execute("""select page_number,locator from pages where doc_id=? and sha256=?
                            and parser_revision=? and instr(casefold(text),casefold(?))>0
                            order by page_number limit 11 offset ?""",
                           (doc_id,sha256,doc["parser_revision"],query,offset)).fetchall()
        return bounded(dict(project_id=project, doc_id=doc_id, sha256=sha256,
                            parser_revision=doc["parser_revision"], roles=ROLES,
                            items=[_line(p) for p in pages[:10]], next_offset=offset+10 if len(pages)>10 else None))


def _literal(cells, address, label):
    cell = cells.get(text(address,"ячейка",32))
    if not cell or not cell["usable"]:
        raise ValueError(label+" · выберите заполненную ячейку без формулы и ошибки")
    return text(cell["value"].strip(), label, 160)


def _amount(raw):
    value = raw.replace(",",".")
    if not re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,6})?",value):
        raise ValueError("Нужно неотрицательное число без разделителей тысяч, до шести десятичных знаков")
    return value


def _extract(ledger, db, spec, cache):
    fields = {"role","document_number","edition","doc_id","sha256","parser_revision","page_number","cells"}
    if not isinstance(spec,dict) or not isinstance(spec.get("role"),str) or spec["role"] not in ROLES:
        raise ValueError("Выберите вид строки")
    role = spec["role"]
    replaces = spec.get("replaces")
    if "replaces" in spec:
        fields.add("replaces")
        text(replaces,"исправляемая строка",64)
    required = {"position","quantity","unit"}
    if role in PERIODIC:
        fields.update(("start","finish"))
        required.add("scope")
    if role=="estimate":
        required.add("rate")
        fields.add("currency")
    if set(spec)!=fields or not isinstance(spec["cells"],dict) or set(spec["cells"])!=required:
        raise ValueError("Проверьте реквизиты строки и выбранные ячейки")
    if role in PERIODIC and _date(spec["start"]) > _date(spec["finish"]):
        raise ValueError("Проверьте границы периода")
    if role=="estimate" and not re.fullmatch("[A-Z]{3}",text(spec["currency"],"валюта",3)):
        raise ValueError("Укажите валюту сметы, например RUB")
    number(spec["edition"],"редакция",1,1000000)
    number(spec["page_number"],"страница",1)
    doc_id = text(spec["doc_id"],"документ",100)
    if doc_id not in cache:
        cache[doc_id] = _source(ledger.ws,ledger.project,db,doc_id,spec["sha256"])
    doc = cache[doc_id]
    if doc["sha256"]!=spec["sha256"] or doc["parser_revision"]!=spec["parser_revision"]:
        raise ValueError("Редакция или разметка таблицы изменилась")
    page = db.execute("""select page_number,locator from pages where doc_id=? and sha256=?
                       and parser_revision=? and page_number=?""",
                      (doc_id,doc["sha256"],doc["parser_revision"],spec["page_number"])).fetchone()
    if not page:
        raise ValueError("Нет выбранной строки")
    line = _line(page)
    values = {k:_literal(line["cells"],a,k) for k,a in spec["cells"].items()}
    if len(set(spec["cells"].values())) != len(required):
        raise ValueError("Для каждого поля выберите отдельную ячейку")
    for key in ("quantity","rate"):
        if key in values:
            values[key] = _amount(values[key])
    docno = text(spec["document_number"],"номер документа",100).strip()
    key = fingerprint([role,docno.casefold(),values["position"].casefold()])
    if replaces and replaces!=key:
        raise ValueError("Для исправления выберите ту же позицию и номер документа")
    address = (line["sheet"]+" · " if line["sheet"] else "")+"строка "+str(line["row_number"])
    return dict(spec, **values, document_number=docno, key=key, path=doc["relative_path"],
                sheet=line["sheet"], row_number=line["row_number"], locator=address)


def apply_selection(ledger, db, rows, statements, selection):
    if not isinstance(selection,dict) or set(selection)!={"work_id","volumes_on","lines","remove"}:
        raise ValueError("Укажите работу, дату сверки, строки и список исключений")
    uid = identifier(selection["work_id"],"работа")
    work = rows.get(uid)
    if not work or work["kind"]!="work" or not work.get("unit"):
        raise ValueError("Выберите работу с единицей измерения")
    lines, remove = selection["lines"], selection["remove"]
    if (not isinstance(lines,list) or not isinstance(remove,list) or len(lines)+len(remove)>60
            or not (lines or remove)):
        raise ValueError("Выберите от одной до 60 строк")
    current = {i["key"]:i for i in statements.get(uid,[])}
    seen, cache = set(), {}
    for key in remove:
        if not isinstance(key,str) or key not in current:
            raise ValueError("Исключаемая строка не найдена")
        del current[key]
        seen.add(key)
    for spec in lines:
        item = _extract(ledger,db,spec,cache)
        key = item["key"]
        if key in seen:
            raise ValueError("Позиция указана дважды")
        seen.add(key)
        if item.get("replaces") and key not in current:
            raise ValueError("Исходная позиция для исправления не найдена")
        if key in current and item["edition"]<=current[key]["edition"]:
            raise ValueError("Для исправления той же позиции укажите следующую редакцию")
        current[key] = item
    if current:
        statements[uid] = sorted(current.values(),key=lambda i:(i.get("finish",""),i["role"],i["key"]))
    else:
        statements.pop(uid,None)
    used, assigned = set(), set()
    for entries in statements.values():
        for item in entries:
            address = item["doc_id"],item["sheet"],item["row_number"]
            if address in used or item["key"] in assigned:
                raise ValueError("Эта строка или позиция уже учтена в плане")
            used.add(address)
            assigned.add(item["key"])
    return dict(work,volumes_on=_date(selection["volumes_on"]))


def verify_sources(ledger, db, entries, cache):
    errors = []
    for line in entries:
        ref = line["doc_id"],line["sha256"],line["parser_revision"]
        if ref not in cache:
            try:
                doc = _source(ledger.ws,ledger.project,db,*ref[:2])
                cache[ref] = doc["parser_revision"]==ref[2]
            except (ValueError,OSError):
                cache[ref] = False
        if not cache[ref]:
            errors.append(line["path"]+" · "+line["locator"])
    return errors


def summarize(work, entries):
    """Only period increments whose end is on or before the cutoff belong to the total."""
    cutoff = work.get("volumes_on")
    groups, problems = defaultdict(list), []
    for line in entries:
        groups[line["role"]].append(line)
    totals, amounts, breakdown, sections = {}, {}, None, []
    scopes = defaultdict(lambda: defaultdict(list))
    with localcontext() as ctx:
        ctx.prec = 48
        for role, lines in groups.items():
            applicable = [i for i in lines if role not in PERIODIC or (cutoff and i["finish"]<=cutoff)]
            incompatible = [i for i in applicable if i["unit"]!=work.get("unit")]
            for item in incompatible:
                problems.append(f'{ROLES[role]} {item["document_number"]} · сверить единицы {item["unit"]} и {work.get("unit","—")}')
            if role in PERIODIC:
                for i in applicable:
                    scopes[i["scope"].casefold()][role].append(i)
                if any(cutoff and i["start"]<=cutoff<i["finish"] for i in lines):
                    problems.append(ROLES[role]+" · дата сверки внутри периода, весь период исключён")
            if not applicable or incompatible:
                totals[role] = None
                continue
            total = sum(Decimal(i["quantity"]) for i in applicable)
            totals[role] = format(total,"f")
            if role=="estimate":
                for i in applicable:
                    cur = i["currency"]
                    amounts[cur] = amounts.get(cur,Decimal(0))+Decimal(i["quantity"])*Decimal(i["rate"])
                if len(amounts)>1:
                    problems.append("В смете несколько валют, проверить условия расчёта")
            elif role in work and Decimal(work[role]) != total:
                problems.append(f'{ROLES[role]} · по строкам {totals[role]}, в карточке {work[role]}')
        for group in scopes.values():
            key = (group["claimed"] or group["actual"])[0]["scope"]
            section = dict(scope=key)
            for role in PERIODIC:
                available = group[role] and all(i["unit"]==work["unit"] for i in group[role])
                section[role] = (format(sum(Decimal(i["quantity"]) for i in group[role]),"f")
                                 if available else None)
                if len(group[role])>1:
                    refs = ", ".join(i["document_number"]+" / "+i["position"] for i in group[role])
                    problems.append(("Возможное повторное предъявление" if role=="claimed" else "Повтор обмера")+
                                    " · "+key+" · "+refs)
            section["difference"] = None
            if section["claimed"] is not None and section["actual"] is not None:
                section["difference"] = format(Decimal(section["claimed"])-Decimal(section["actual"]),"f")
            sections.append(section)
            if group["claimed"] and not group["actual"]:
                problems.append("Нет обмера предъявленного участка · "+key)
            elif group["claimed"] and not any(i["unit"]!=work.get("unit") for i in group["claimed"]+group["actual"]):
                for day in sorted({i["finish"] for i in group["claimed"]}):
                    if not any(i["finish"]<=day for i in group["actual"]):
                        problems.append(f"На {day} нет обмера предъявленного участка · {key}")
                        break
                    def accumulated(role):
                        return sum(Decimal(i["quantity"]) for i in group[role] if i["finish"]<=day)
                    excess = accumulated("claimed")-accumulated("actual")
                    if excess>0:
                        problems.append(f'На {day} по участку {key} предъявлено сверх обмера · {excess:f} {work["unit"]}')
                        break
    if totals.get("estimate") is not None:
        project = totals.get("quantity",work.get("quantity"))
        if project is not None and Decimal(project)!=Decimal(totals["estimate"]):
            problems.append("Объём по смете отличается от ВОР")
        if project is not None and len(amounts)==1 and work.get("currency") in amounts and "rate" in work:
            with localcontext() as ctx:
                ctx.prec = 48
                price, qty = Decimal(work["rate"]), Decimal(totals["estimate"])
                by_quantity = (Decimal(project)-qty)*price
                by_rate = qty*price - amounts[work["currency"]]
                breakdown = dict(currency=work["currency"],by_quantity=format(by_quantity,"f"),
                                 by_rate=format(by_rate,"f"),total=format(by_quantity+by_rate,"f"))
    return dict(totals=totals,sections=sections,estimate_cost={k:format(v,"f") for k,v in amounts.items()},
                project_minus_estimate=breakdown,problems=list(dict.fromkeys(problems)))
