"""Run an isolated synthetic lifecycle dashboard. The temporary project disappears on exit."""
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf

from uvyazka.core import Workspace
from uvyazka.dashboard import serve
from uvyazka.equipment_kit import EquipmentKit
from uvyazka.ingest import scan
from uvyazka.lifecycle import Lifecycle
from uvyazka.lifecycle_sources import search_sources
from uvyazka.meeting_work import MeetingWork
from uvyazka.project_registers import ProjectRegisters
from uvyazka.review_work import ReviewWork


def example(root):
    source = root / "sources"
    source.mkdir()
    documents = {
        "pd": "Насосная группа. 2 насоса рабочие, 1 насос резервный.",
        "rd": "Спецификация оборудования\n1\nЦиркуляционный насос\nTEST-12\nшт.\n3\nРезервных насосов не предусмотрено.",
        "tz": "Установка насосов в количестве не менее 2 рабочих и 1 резервного.",
    }
    for role, content in documents.items():
        with pymupdf.open() as pdf:
            page = pdf.new_page()
            writer = pymupdf.TextWriter(page.rect)
            for index, line in enumerate(content.splitlines()):
                writer.append((48, 65 + index * 24), line)
            writer.write_text(page)
            pdf.save(source / f"{role}.pdf")
    (source / "pumps.txt").write_text("Учебная насосная. Требуется один резервный насос.", encoding="utf-8")
    ws = Workspace(root / "state")
    ws.create_project("example", "Учебная насосная", source)
    scan(ws, "example")
    registers = ProjectRegisters(ws, "example")
    registers.save("objects", "Объекты", [dict(id="object", label="Объект")],
                   [dict(id="station", cells=["Учебная насосная"])])
    registers.save("documents", "Архив", [dict(id="file", label="Документ"), dict(id="object_id", label="Объект")],
                   [dict(id=k, cells=[k+".pdf","station"], source_path=k+".pdf") for k in documents])
    service = EquipmentKit(ws, "example")
    sources = {d["name"][:-4]: dict(doc_id=d["doc_id"], sha256=d["sha256"], pages=[1])
               for d in service.get("station")["documents"]}
    kit = service.run("station", "pumps", sources)
    doc = next(d for d in ws.find_documents("example")["documents"] if d["relative_path"] == "pumps.txt")
    anchor = {k: doc[k] for k in ("doc_id", "sha256")}
    work = ReviewWork(ws, "example")
    for task, title, outcome in [("fields", "Состав атрибутов", "match"), ("reserve", "Резервирование", "question")]:
        work.create(task, title, "Синтетический пример", [dict(id="pump", title=title, sources=[anchor])],
                    "create-" + task, object_id="station")
        work.conclude(task, "pump", outcome, "Учебный вывод", 1, "check-" + task)
    ledger = Lifecycle(ws, "example")
    records = [
        dict(id="need", kind="need", title="Непрерывная подача воды", basis="Задание заказчика", owner="Заказчик"),
        dict(id="req", kind="requirement", title="Резервирование насосов", basis="Учебное задание, пункт 1",
             depends=["need"], criterion="Не менее одного резервного насоса", method="Сверка схемы и спецификации",
             owner="ГИП", reviewer="Технический заказчик", document=dict(anchor, locator="Строка 1")),
        dict(id="scheme", kind="design", title="Схема насосной группы", basis="Учебная РД", owner="Проектировщик", depends=["req"]),
        dict(id="pump", kind="equipment", title="Насос Н-1", tag="Н-1", basis="Учебная спецификация",
             frame="Площадка", box=[2,2,0,4,4,2], owner="Поставщик", depends=["scheme"]),
        dict(id="order", kind="contract", title="Поставка и монтаж", basis="Учебный договор", owner="Подрядчик"),
        dict(id="install", kind="work", title="Монтаж насосной группы", basis="Учебная ведомость",
             owner="Подрядчик", quantity="3", actual="2", rate="12500.25", paid="20000", currency="RUB", unit="шт.",
             start="2026-03-01", finish="2026-03-12", contracted="2026-02-04", delivered="2026-02-26",
             box=[5,2,0,9,6,2], frame="Площадка", depends=["pump","order"]),
        dict(id="zone", kind="zone", title="Проезд техники", basis="Схема проездов", owner="Генподрядчик",
             frame="Площадка", box=[8,0,0,10,9,1]),
        dict(id="verify", kind="check", title="Состав атрибутов", basis="Учебная проверка",
             role="verification", task_id="fields", owner="Координатор", depends=["pump"]),
        dict(id="validate", kind="check", title="Наличие резерва", basis="Учебная проверка",
             role="validation", task_id="reserve", owner="ГИП", depends=["pump"]),
        dict(id="gate1", kind="step", title="Проверка комплекта", rule="tests", basis="Учебный план",
             owner="ГИП", depends=["verify", "validate"]),
        dict(id="gate2", kind="step", title="Готовность к монтажу", rule="supply", basis="Учебный план",
             owner="Подрядчик", depends=["gate1", "install"]),
    ]
    ledger.save(title="Проектная документация", stage="Проектирование", point="TPR", actor="Автор примера",
                reason="Первый разбор", expected_revision=0, request_id="first", records=records)
    ledger.save(title="Рабочая документация", stage="Подготовка монтажа", point="TPKR", actor="Автор примера",
                reason="Уточнение резервирования", expected_revision=1, request_id="second",
                records=[dict(records[1], criterion="Резервный насос с автоматическим пуском")])
    scope = dict(stage="Проектирование", point="TPR")
    ledger.create_plan(plan_id="reserve", object_id="station", name="Резерв насосной группы", owner="ГИП", **scope)
    plan = Lifecycle(ws, "example", "reserve")
    plan.save(title="Схема и задание", **scope, actor="Автор примера", reason="Состав проверки",
              expected_revision=0, request_id="first", records=records[:4]+records[7:10])
    plan.save(title="Сверка трёх документов", **scope, actor="Автор примера", reason="Сопоставление резерва",
              expected_revision=1, request_id="second", records=[], kit_selection=dict(
                  run_id=kit["run_id"], requirement_id="req",
                  conditions=["pd.rd.quantity", "rd.tz.reserve", "rd.tz.working"]))
    return ws


def discussions(root):
    ws = example(root)
    source = root / "sources"
    (source / "telemost.srt").write_text(
        "1\n00:03:15,000 --> 00:03:20,000\nНа схеме резервный насос есть. Проверить состав поставки.",
        encoding="utf-8")
    (source / "teams.vtt").write_text(
        "WEBVTT\n\n1\n00:08:10.000 --> 00:08:15.000\n<v Координатор>В поставку включены три рабочих насоса.</v>",
        encoding="utf-8")
    (source / "message.txt").write_text(
        "Замену производителя не согласовывали. Запросите обновлённую спецификацию.", encoding="utf-8")
    scan(ws, "example")
    docs = {d["relative_path"]: d for d in ws.find_documents("example")["documents"]}
    work = MeetingWork(ws, "example")
    for path, kind in [("telemost.srt","Телемост"), ("teams.vtt","Teams")]:
        doc = docs[path]
        work.register_source(doc["doc_id"], doc["sha256"], "Комплектация насосной", "2026-03-03", kind)
    mail = dict(path="message.txt", sha256=docs["message.txt"]["sha256"], format="TXT",
                sender="Учебный заказчик", subject="Замена производителя", received_at="2026-03-04",
                message_id="demo-letter", outlook_reference="demo-ref")
    ProjectRegisters(ws,"example").save("correspondence", "Переписка", [dict(id="subject",label="Тема")],
        [dict(id="letter", cells=[mail["subject"]], source_path="message.txt", sources=[mail])])
    links = {item["anchor"]["channel"]: item["anchor"] for item in search_sources(ws,"example")["items"]}
    plan = Lifecycle(ws, "example")
    plan.create_plan(plan_id="recheck", object_id="station", name="Повторная проверка поставки", owner="ГИП",
                     stage="Комплектация", point="TPR", cycle=dict(phase="Реализация", object_stage="Строительство",
                     model_cycle="Уточнение состава поставки", previous_plan="reserve", previous_revision=2))
    defect = dict(kind="defect", owner="ГИП", confirmed=True, visibility="obvious", remedy="removable",
                  basis="Учебный акт проверки № 1")
    Lifecycle(ws, "example", "recheck").save(
        title="Рассмотрение замечаний", stage="Комплектация", point="TPR", actor="Учебный эксперт",
        reason="Повторная сверка по акту", expected_revision=0, request_id="first", records=[
            dict(id="evidence",kind="communication",title="Что обсуждали и что ответил заказчик",
                 owner="Координатор",basis="Учебная переписка и две встречи",communications=list(links.values())),
            dict(defect,id="reserve",title="Отсутствует резерв",communications=[links["teams"]],
                 assessment="В ведомости поставки нет резервного насоса.",depends=["evidence"]),
            dict(defect,id="approval",title="Не приложено согласование замены",communications=[links["outlook"]],
                 assessment="В комплекте нет документа о согласовании.",depends=["evidence"]),
            dict(id="impact",kind="defect_group",title="Готовность поставки",owner="ГИП",severity="critical",
                 basis="Заключение учебного эксперта", depends=["reserve","approval"],
                 assessment="До проверки резерва и согласования замены нельзя подтвердить комплектность поставки."),
        ])
    return ws


def decisions_demo(root):
    """Two independent decisions. A later source change affects only the second one."""
    from uvyazka.project_participants import ProjectParticipants

    ws = discussions(root)
    source = root / "sources"
    files = {
        "minutes.txt": "Учебный протокол № 3. Вернуть комплект на проверку согласования замены.",
        "mandate.txt": "Учебный приказ № 4. Представитель заказчика рассматривает состав исходных данных.",
        "decision.txt": "Учебный протокол № 5. Передать опросный лист в работу.",
        "brief.txt": "Учебное задание на опросный лист. Указать расчётный расход.",
    }
    for name, body in files.items():
        (source / name).write_text(body, encoding="utf-8")
    scan(ws, "example")
    docs = {d["relative_path"]: d for d in ws.find_documents("example")["documents"]}

    def anchor(name):
        return {key:docs[name][key] for key in ("doc_id","sha256")}

    actor = "Представитель заказчика"
    person = ProjectParticipants(ws, "example").save("Подготовка исходных данных","person",actor,"Заказчик")
    participant = dict(id=person["id"], revision=person["revision"])
    plan = Lifecycle(ws, "example", "recheck")
    data = plan.read()
    plan.record_decision(revision=1, stamp=data["report"]["stamp"], request_id="decision",
        actor=actor, protocol="Протокол № 3", outcome="return", reason="Не приложено согласование замены",
        details=dict(decided_on="2026-03-05", result="Сверен состав поставки", model_state="Два открытых дефекта",
                     document=dict(anchor("minutes.txt"), edition="1", locator="Пункт 1"),
                     options=[dict(name="Уточнить спецификацию",selected=True),
                              dict(name="Запросить согласование",selected=True),
                              dict(name="Принять комплект",selected=False)],
                     communications=data["snapshot"]["rows"]["evidence"]["communications"]))
    plan.create_plan(plan_id="brief", name="Выдача исходных данных", stage="Опросный лист",
                     point="TPKR", object_id="station", owner="Заказчик",
                     cycle=dict(phase="Подготовка",object_stage="Проектирование",model_cycle="Проверка задания"))
    plan = Lifecycle(ws,"example","brief")
    records = [
        dict(id="brief",kind="requirement",title="Расчётный расход",owner="Заказчик",basis="Учебное задание",
             criterion="Расход указан",method="Проверить поле опросного листа",
             document=dict(anchor("brief.txt"),locator="Строка 1")),
        dict(id="form",kind="design",title="Опросный лист",owner="ГИП",basis="Учебный лист",depends=["brief"]),
    ]
    for role, name in [("verification","Наличие поля"),("validation","Соответствие заданию")]:
        plan.work.create(role,name,"Учебный пример",[dict(id="item", title=name, sources=[anchor("brief.txt")])],
                         "create-"+role, object_id="station")
        plan.work.conclude(role,"item","match","Учебная проверка · "+name,1,"review-"+role)
        records.append(dict(id=role,kind="check",role=role,task_id=role,owner="ГИП",basis="Учебный лист",
                            title=name,depends=["form"]))
    plan.save(title="Проверка задания",stage="Опросный лист",point="TPKR",actor="ГИП",reason="Учебная выдача",
              records=records,request_id="initial",expected_revision=0)
    plan.record_decision(revision=1,stamp=plan.read()["report"]["stamp"],request_id="decision",actor=actor,
        protocol="Протокол № 5",outcome="proceed",reason="Проверены оба условия",risks="Риск изменения задания рассмотрен",
        details=dict(decided_on="2026-03-06",result="Опросный лист подготовлен",model_state="Проверены два условия",
                     options=[dict(name="Передать исходные данные в работу",selected=True)],participant=participant,
                     risk_review=dict(event="Изменятся требования к расходу",consequence="Пересмотр опросного листа",
                                      method="Экспертный разбор сценария",response="Сверить новую редакцию",owner="ГИП"),
                     document=dict(anchor("decision.txt"),edition="1",locator="Пункт 1"),
                     authority=dict(anchor("mandate.txt"),edition="1",locator="Пункт 2"),verified_by="Учебный секретарь"))
    (source / "brief.txt").write_text("Новая учебная редакция. Указать расход и напор.",encoding="utf-8")
    return ws


def delivery_demo(root):
    ws = decisions_demo(root)
    chain = [
        ("pd", "requirement", "ПД · участок напорной линии", "Длина участка 12 м", []),
        ("rd", "design", "РД · ведомость объёмов", "Трубопровод 12 м", ["pd"]),
        ("agreement", "contract", "Договор · приложение 1", "Монтаж 10 м", ["rd"]),
        ("measurement", "evidence", "Журнал обмеров", "Смонтировано 8 м", ["rd"]),
        ("act", "evidence", "Акт № 1", "Предъявлено 10 м", ["measurement", "agreement"]),
    ]
    for key, _, name, body, _ in chain:
        (root / "sources" / (key+".txt")).write_text(name+"\n"+body, encoding="utf-8")
    scan(ws, "example")
    docs = {d["relative_path"]: d for d in ws.find_documents("example")["documents"]}
    plan = Lifecycle(ws, "example")
    plan.create_plan(plan_id="volumes", name="Приёмка напорной линии", stage="Монтаж", point="TPR",
                     object_id="station", owner="Заказчик")
    records = []
    for key, kind, name, body, refs in chain:
        doc = docs[key+".txt"]
        records.append(dict(id=key, kind=kind, title=name, basis=body, owner="Инженер ПТО", depends=refs,
                            document=dict(doc_id=doc["doc_id"], sha256=doc["sha256"], locator="Строка 2")))
    records[0].update(method="Сверка с ведомостью",criterion="Протяжённость 12 м")
    records.extend([
        dict(id="pipe", kind="work", title="Монтаж трубопровода", basis="Нарастающим итогом на 31.03.2026",
             owner="Инженер ПТО", depends=["rd","agreement","measurement","act"], finish="2026-03-31",
             unit="м", volumes_on="2026-03-31", quantity="12", contract_quantity="10", actual="8", claimed="10",
             quantity_source="rd", contract_quantity_source="agreement", actual_source="measurement",
             claimed_source="act", currency="RUB", rate="500", paid="3000"),
        dict(id="audit", kind="step", title="Проверка акта", basis="Ведомость и обмер", rule="reconcile",
             depends=["pipe"], owner="Заказчик")])
    Lifecycle(ws, "example", "volumes").save(title="Объёмы за март", stage="Монтаж", point="TPR",
        actor="Инженер ПТО", reason="Получен акт", expected_revision=0, request_id="first", records=records)
    return ws


def periods_demo(root):
    """Synthetic register with matching totals and a repeated claim on one segment."""
    from openpyxl import Workbook
    from uvyazka.volume_rows import browse_rows

    ws = delivery_demo(root)
    book = Workbook()
    sheet = book.active
    sheet.title = "Линия"
    sheet.append(["Позиция","Ед.","Количество","Участок","Цена","Вид"])
    rows = [
        ["В-1","м",12,None,None,"ВОР"], ["С-1","м",12,None,480,"Смета"],
        ["Д-1","м",12,None,None,"Договор"], ["М-1","м",4,"ПК 1–2",None,"Обмер за март"],
        ["А-1","м",4,"ПК 1–2",None,"Акт за март"], ["М-2","м",4,"ПК 2–3",None,"Обмер за апрель"],
        ["А-2","м",6,"ПК 1–2",None,"Акт за апрель, редакция 1"],
        ["А-2","м",4,"ПК 1–2",None,"Акт за апрель, редакция 2"],
        ["А-2","м",4,"ПК 2–3",None,"Акт за апрель, редакция 3"],
    ]
    for row in rows:
        sheet.append(row)
    path = root / "sources" / "Ведомости.xlsx"
    book.save(path)
    book.close()
    scan(ws,"example")
    doc = ws.find_documents("example",path.name)["documents"][0]
    source = browse_rows(ws,"example",doc["doc_id"],doc["sha256"])
    plan = Lifecycle(ws,"example")
    plan.create_plan(plan_id="periods",name="Акты по участкам",stage="Монтаж",point="TPR",
                     object_id="station",owner="Заказчик")
    plan = Lifecycle(ws,"example","periods")
    def save(n,title,records,selection=None):
        plan.save(title=title,stage="Монтаж",point="TPR",actor="Инженер ПТО",reason=title,
                  request_id=f"issue-{n}",expected_revision=n-1,records=records,volume_selection=selection)

    base = dict(basis="Учебный пример",owner="Инженер ПТО")
    save(1,"Состав работ",[
        dict(base,id="target",kind="requirement",title="Напорная линия",criterion="12 м",method="Обмер"),
        dict(base,id="contract",kind="contract",title="Договор № 7"),
        dict(base,id="pipe",kind="work",title="Монтаж линии",depends=["target","contract"],unit="м",
             rate="500",currency="RUB",paid="2000",finish="2026-04-30"),
        dict(base,id="check",kind="step",title="Сверить акт",rule="reconcile",depends=["pipe"])])

    def line(n,role,docno,month=None,edition=1):
        spec = {k:source[k] for k in ("doc_id","sha256","parser_revision")}
        cells = dict(position=f"A{n}",unit=f"B{n}",quantity=f"C{n}")
        if month:
            cells["scope"] = f"D{n}"
            spec.update(start=f"2026-{month}-01",finish="2026-03-31" if month=="03" else "2026-04-30")
        if role=="estimate":
            cells["rate"] = f"E{n}"
            spec.update(currency="RUB")
        return dict(spec,page_number=n,role=role,document_number=docno,edition=edition,cells=cells)

    def transfer(n,title,lines):
        save(n,title,[],dict(work_id="pipe",volumes_on="2026-04-30",lines=lines,remove=[]))

    transfer(2,"Первичная сверка",[
        line(2,"quantity","ВОР-1"),line(3,"estimate","ЛС-1"),line(4,"contract_quantity","Д-7"),
        line(5,"actual","Ж-3","03"),line(6,"claimed","Акт № 3","03"),
        line(7,"actual","Ж-4","04"),line(8,"claimed","Акт № 4","04")])
    transfer(3,"Исправлен объём за апрель",[line(9,"claimed","Акт № 4","04",2)])
    return ws


def assurance_demo(root):
    """Fictitious equipment, thresholds, records and risk scales, for local testing only."""
    ws = periods_demo(root)
    source = root/"sources"
    sources = {
        "spec.txt": "Спецификация НС.СО. Позиция Н1. Пять насосов У-5. Давление не более 550 кПа.",
        "purchase.txt": "Договор № 7. Поставка 5 насосов по двум лотам. Л-1 — 3 шт., Л-2 — 2 шт.",
        "brief-pump.txt": "Задание. Для стендового режима требуется не менее 0,60 МПа.",
        "batch.txt": "Поставка Б-11 и Б-12. Поставщик Учебный завод. Вторая партия требует проверки марки.",
        "receipt.txt": "Сопроводительные документы. Партия Б-11. Паспорт У-5. Проба П-11.",
        "control.txt": "Проверка маркировки Б-11. Решение о передаче. Движение по учебному складу.",
        "list.txt": "Учебный перечень № 1. Контроль маркировки У-5. Проверяется один образец каждой партии.",
        "test.txt": "Стендовый протокол. Партия Б-12. Результат 580 кПа.",
        "catalog.txt": "Учебный завод. Каталог 2026. Насос У-5. Исполнение 1. Чистая вода.",
        "passport.txt": "Паспорт насоса У-5 № 014. Учебный завод. Исполнение 1. Чистая вода. Б-11.",
        "assembly.txt": "Исполнительная схема. Станция. Позиция Н1. Установлен насос № 014 8 апреля.",
        "trial.txt": "Протокол пробного пуска насоса № 014 на позиции Н1.",
        "rules.txt": "План обмена. Партии должны иметь обозначение модели и первичный документ.",
        "risk.txt": "Локальная учебная шкала. Срыв срока из-за замены оборудования. Два варианта.",
    }
    for name,value in sources.items():
        (source/name).write_text(value,encoding="utf-8")
    scan(ws,"example")
    docs = {d["relative_path"]: d for d in ws.find_documents("example",limit=50)["documents"]}
    def card(uid,kind,title,doc,parents=(),**kwargs):
        link = {k:docs[doc+".txt"][k] for k in ("doc_id","sha256")}
        return dict(id=uid,kind=kind,title=title,document=dict(link,locator="Строка 1"),
                    depends=list(parents),basis="Учебный пример · "+title,owner="Координатор",**kwargs)
    unit = dict(unit="шт.")
    incoming = dict(unit="шт.",supplier="Учебный завод",location="Центральный склад")
    criteria = dict(parameter="Давление",condition="Стендовый режим",method="Сверить показание",
                    proof_type="Протокол испытания")
    risk = dict(event="Требования к давлению несовместимы",consequence="Сдвиг срока монтажа",
                uncertainty="Срок ответа изготовителя",method="Сравнение по учебной матрице",
                indicator="Дата подтверждения параметров",assessment="Оценка проектной группы")
    product = dict(manufacturer="Учебный завод",model="У-5",execution="1",condition="Чистая вода")
    records = [
        card("req","requirement","ТЗ · режим работы","brief-pump",criterion="От 0,60 МПа",method="Стенд"),
        card("design","design","Решение насосной","spec",["req"]),
        card("req-rd","requirement","РД · ограничение","spec",criterion="До 550 кПа",method="Стенд"),
        card("pump","equipment","Насосная группа","spec",["design","req-rd"],model="У-5",tag="Н1"),
        card("spec","spec_item","Насос У-5","spec",["pump"],spec_no="НС.СО",section="Оборудование",
             position="Н1",quantity="5",model="У-5",manufacture="standard",**unit),
        card("contract","contract","Договор № 7","purchase"),
        card("line1","purchase","Первая очередь","spec",["spec","contract"],lot_no="Л-1",quantity="3",due_on="2026-04-04",**unit),
        card("line2","purchase","Резерв","spec",["spec","contract"],lot_no="Л-2",quantity="2",due_on="2026-04-10",**unit),
        card("b1","delivery","Первая партия","batch",["line1"],batch_no="Б-11",received_on="2026-04-03",quantity="3",model="У-5",**incoming),
        card("b2","delivery","Вторая партия","batch",["line2"],batch_no="Б-12",received_on="2026-04-12",quantity="1",**incoming),
        card("cert","supply_doc","Паспорт У-5","receipt",["b1"],purpose="quality",event_on="2026-04-02"),
        card("sample","supply_doc","Отбор образца","receipt",["b1"],purpose="sample",sample_id="П-11",event_on="2026-04-03"),
        card("list","verification_plan","Перечень № 1","list",["spec"],control_mode="sampling",
             method="Визуальная проверка",check_point="Маркировка на корпусе",sample_count="1",
             event_on="2026-04-01",reviewer="Учебный заказчик",instrument="Визуально",
             norm_ref="Учебные ТУ",marking="Идентификатор партии",resource_limit="Без расхода",
             decision_rule="Сверить обозначение с паспортом"),
        card("inspect","inspection","Сверка маркировки","control",["b1","cert","sample","list"],event_on="2026-04-04",
             control_mode="sampling",finding="conforms",method="По учебному перечню",assessment="Маркировка совпала"),
        card("release","supply_doc","Передача по решению № 1","control",["inspect"],purpose="release",
             event_on="2026-04-05",reviewer="Учебный инспектор"),
        card("transfer","stock","Передача на площадку","control",["b1"],location="Центральный склад",destination="Участок А",
             operation="transfer",quantity="2",event_on="2026-04-05",sequence="1",**unit),
        card("issue","stock","Выдача в монтаж","control",["b1","release","transfer"],location="Участок А",
             operation="issue",quantity="2",event_on="2026-04-06",sequence="1",**unit),
        card("return","stock","Возврат на склад","control",["b1","issue"],location="Участок А",
             operation="return",quantity="1",event_on="2026-04-07",sequence="1",**unit),
        card("catalog","catalog_item","Серия У-5","catalog",["spec"],edition="2026",**product),
        card("serial","serial_item","Паспорт № 014","passport",["catalog","b1"],serial_no="014",**product),
        card("assembly","work","Монтаж насоса","assembly",["issue","contract","pump"],finish="2026-04-08"),
        card("mounted","installation","Насос Н1","assembly",["serial","issue","assembly"],
             tag="Н1",location="Станция",event_on="2026-04-08"),
        card("trial","test","Пробный пуск","trial",["mounted"]),
        card("documents","exchange_rule","Комплект данных о партиях","rules",target_kind="delivery",min_count="2",
             required_fields="document,model,batch_no,quantity"),
        card("min","limit","Нижняя граница по ТЗ","brief-pump",["req","b2"],role="validation",unit="МПа",minimum="0.60",**criteria),
        card("max","limit","Предел по РД","spec",["req-rd","b2"],role="verification",unit="кПа",maximum="550",**criteria),
        card("test","reading","Испытание Б-12","test",["min","max"],measured="580",unit="кПа",proof_type="Протокол испытания",event_on="2026-04-13"),
        card("scale","risk_scale","Срок поставки","risk",chance_low="Редко",chance_medium="Возможно",chance_high="Ожидается",
             effect_low="До смены",effect_medium="До недели",effect_high="Свыше недели"),
        card("risk1","risk_case","Замена насоса","risk",["scale","min","test"],variant="Запросить аналог",
             likelihood="high",impact="high",residual_likelihood="medium",residual_impact="medium",
             response="Получить характеристику аналога",finish="2026-04-18",**risk),
        card("risk2","risk_case","Пересмотр решения","risk",["scale","design"],variant="Уточнить режим",
             likelihood="medium",impact="high",residual_likelihood="low",residual_impact="medium",
             response="Рассмотреть редакцию задания",finish="2026-04-20",**risk)]
    Lifecycle(ws,"example").create_plan(plan_id="supply",name="Закупка насосов",stage="Комплектация",point="TPKR",
                                       object_id="station",owner="Заказчик")
    plan = Lifecycle(ws,"example","supply")
    plan.save(title="Поставка и проверка",stage="Комплектация",point="TPKR",actor="Координатор",
              reason="Учебный состав поставки",expected_revision=0,request_id="initial",records=records)
    return ws


def appraisal_demo(root):
    """Fictitious industrial pump alternatives and document history."""
    ws = assurance_demo(root)
    samples = {
        "target": "Перекачать 10 000 м³ воды за апрель при напоре 40 м.",
        "directory": "Справочник 4. Позиции 01 и 02. Учебная насосная.",
        "old-pump": "Вариант А. Насос А-1. 40 м. За апрель 2000 кВт·ч на 10 000 м³.",
        "new-pump": "Вариант Б. Насос Б-2. 40 м. За апрель 1,6 МВт·ч на 10 000 м³.",
        "offer": "Предложение завода для варианта Б. Марка Б-2М.",
        "other-mode": "Вариант В. Насос Б-2. 30 м. За апрель 1200 кВт·ч на 10 000 м³.",
        "comparison": "ТЭО. Сравнение вариантов А, Б и В по энергии за апрель.",
        "past": "Ранее сопоставили разные напоры. При пересчёте вывод изменился.",
        "minutes": "Решение рабочей группы. Сравнивать только при одинаковом напоре.",
        "dispatch": "Журнал отправки. 12 мая отправлена таблица ТЭО-1 редакции 2.",
        "ack": "Ответ заказчика. Таблица ТЭО-1 редакции 2 получена 13 мая.",
    }
    for key, body in samples.items():
        (root/"sources"/(key+".txt")).write_text(body, encoding="utf-8")
    scan(ws, "example")
    docs = {d["relative_path"]: d for d in ws.find_documents("example", limit=100)["documents"]}

    def card(uid, kind, title, source, depends=(), **kw):
        doc = docs[source+".txt"]
        return dict(id=uid, kind=kind, title=title, basis=samples[source], owner="ГИП", depends=list(depends),
                    document=dict(doc_id=doc["doc_id"], sha256=doc["sha256"], locator="Строка 1"), **kw)

    period = dict(start="2026-04-01", finish="2026-04-30", mode="Подача воды", estimate_type="forecast",
                  assumption="Стабильный режим", output_volume="10000", volume_unit="м3")
    event = dict(designation="ТЭО-1", edition="2", process="Передача заказчику")
    records = [
        card("target","requirement","Подача воды","target",criterion="Объём и напор",method="Проверка расчёта"),
        card("pump-a","equipment","Расчёт А","old-pump",["target"],model="А-1"),
        card("pump-b","equipment","Расчёт Б","new-pump",["target"],model="Б-2"),
        card("offer","equipment","Предложение завода","offer",["target"],model="Б-2М"),
        card("code-a","master_item","Насос А","directory",["pump-a"],dictionary="Насосы, ред. 4",item_code="01"),
        card("code-b","master_item","Насос Б","directory",["pump-b","offer"],dictionary="Насосы, ред. 4",
             item_code="02", selected_source="pump-b", reviewer="ГИП", resolution="В расчёте рассматриваем Б-2. Замена не согласована."),
        card("a","energy_option","А · базовый","old-pump",["target","code-a"],head_m="40",model="А-1",
             energy="2000",energy_unit="кВт·ч",**period),
        card("b","energy_option","Б · новый насос","new-pump",["target","code-b"],head_m="40",model="Б-2",
             energy="1.6",energy_unit="МВт·ч",**period),
        card("c","energy_option","В · другой напор","other-mode",["target","code-b"],head_m="30",model="Б-2",
             energy="1200",energy_unit="кВт·ч",**period),
        card("compare","option_comparison","Энергия на подачу воды","comparison",["a","b","c"],
             base_source="a",scope="Учебное ТЭО промышленной насосной. Апрель"),
        card("past","lesson","Сравнение режимов","past",context="Подбор при разном напоре"),
        card("reuse","lesson_use","Проверить напор","minutes",["past","b"],application="use_lesson",
             event_on="2026-05-10",reviewer="Технолог",assessment="Оба варианта рассчитаны при 40 м",
             context="Проверка варианта Б относительно А"),
        card("dispatch","document_event","Отправка таблицы","dispatch",["compare"],event_on="2026-05-12",
             action_type="sent",agent="Проектировщик",**event),
        card("ack","document_event","Ответ заказчика","ack",["compare","dispatch"],event_on="2026-05-13",
             action_type="received",agent="Заказчик",**event),
    ]
    Lifecycle(ws,"example").create_plan(plan_id="alternatives",name="Варианты насосной",stage="ТЭО",
                                       point="TPR",object_id="station",owner="ГИП")
    Lifecycle(ws,"example","alternatives").save(title="Сравнение насосов",stage="ТЭО",point="TPR",
          actor="Координатор",reason="Учебная проверка вариантов",expected_revision=0,request_id="initial",
          records=records)
    return ws


def incoming_demo(root):
    ws = appraisal_demo(root)
    samples = {
        "order": "Насосы У-8. Заказ 24 шт. Три очереди по 8 шт. Договор 12.",
        "receipt-log": "Поступили П-21, П-22, П-23 и П-24. Учебный журнал склада.",
        "qa": "Перечень контроля маркировки. Паспорта, осмотр и решения по партиям П-21, П-23 и П-24.",
        "hold": "П-21. Два насоса с повреждением покрытия на складе. Ярлык Н-14. Изолятор № 2.",
        "ban": "Запрет № 14. Два насоса, ярлык Н-14. К монтажу не выдавать.",
        "claim": "П-21. Претензия 42, сохранная расписка, акт отбора.",
        "repair": "П-21. Исправление покрытия по решению поставщика. Объём 2 шт.",
        "retest": "П-21. Повторный осмотр двух насосов. Дефект покрытия устранён.",
        "sendback": "П-23. Один насос возвращён поставщику при разгрузке. Трещина корпуса.",
    }
    for name,value in samples.items():
        (root/"sources"/(name+".txt")).write_text(value,encoding="utf-8")
    scan(ws,"example")
    docs = {d["relative_path"]: d for d in ws.find_documents("example",limit=100)["documents"]}
    records = []
    def add(key,kind,title,source,links=(),**kwargs):
        d = docs[source+".txt"]
        records.append(dict(id=key,kind=kind,title=title,owner="Служба качества",basis=samples[source],
            document=dict(doc_id=d["doc_id"],sha256=d["sha256"],locator="Строка 1"),depends=list(links),**kwargs))
    add("spec","spec_item","Насос У-8","order",model="У-8",spec_no="НС.СО",position="Н2",unit="шт.",quantity="24")
    add("contract","contract","Договор № 12","order")
    add("list","verification_plan","Проверка маркировки","qa",["spec"],control_mode="full",
        norm_ref="Учебные ТУ",check_point="Корпус",method="Осмотр",marking="Этикетка",
        decision_rule="Сверить с паспортом",instrument="Визуально",resource_limit="Без расхода",
        event_on="2026-04-01",reviewer="Заказчик")
    for n in range(1,4):
        add(f"lot{n}","purchase",f"Очередь {n}","order",["spec","contract"],unit="шт.",quantity="8",
            lot_no=f"Л-0{n}",due_on=f"2026-04-{10+n:02}")
    for n,lot,qty in ((21,1,8),(22,2,5),(23,3,4),(24,2,3)):
        day = f"2026-04-{n-17:02}"
        batch = f"b{n}"
        add(batch,"delivery",f"Насосы · П-{n}","receipt-log",[f"lot{lot}"],batch_no=f"П-{n}",
            supplier="Завод «Контур»" if n in (21,23) else "Завод «Поток»",
            model="У-8",quantity=str(qty),unit="шт.",location="Склад № 1",received_on=day)
        if n == 22:
            continue
        add(f"cert{n}","supply_doc",f"Паспорт П-{n}","qa",[batch],purpose="quality",event_on=day)
        add(f"check{n}","inspection",f"Осмотр П-{n}","qa",[batch,"list",f"cert{n}"],event_on=day,
            control_mode="full",finding="conforms",assessment="Маркировка совпала",method="Осмотр")
        add(f"release{n}","supply_doc",f"Решение по П-{n}","qa",[f"check{n}"],purpose="release",
            event_on=day,reviewer="Инспектор")
    add("issue","stock","Выдача в монтаж","receipt-log",["b24","release24"],sequence="1",event_on="2026-04-08",
        location="Склад № 1",operation="issue",quantity="2",unit="шт.")
    add("hold","batch_hold","Повреждение покрытия","hold",["b21"],event_on="2026-04-08",sequence="1",
        route="segregate",location="Склад № 1",isolation="Изолятор № 2",label_no="Н-14",quantity="2",
        unit="шт.",assessment="Повреждение покрытия двух корпусов")
    add("back","batch_hold","Трещина корпуса","sendback",["b23"],event_on="2026-04-06",sequence="1",
        route="direct_return",location="Склад № 1",quantity="1",unit="шт.",assessment="Трещина корпуса",
        reviewer="Инспектор")
    for i,(name,measure,source) in enumerate([("Запрет № 14","prohibit","ban"),("Расписка","custody","claim"),
          ("Акт отбора","sample_record","claim"),("Претензия № 42","claim","claim"),
          ("Покрытие восстановлено","correction","repair"),("Повторный осмотр","retest","retest")],2):
        links = ["hold","correction"] if measure=="retest" else ["hold"]
        extra = dict(finding="conforms",method="Осмотр") if measure=="retest" else {}
        add(measure,"hold_action",name,source,links,sequence=str(i),measure=measure,assessment=name,
            event_on=f"2026-04-{max(8,i+4):02}",reviewer="Инспектор",**extra)
    Lifecycle(ws,"example").create_plan(plan_id="incoming",name="Входной контроль",stage="Комплектация",
                                      point="TPR",object_id="station",owner="Служба качества")
    Lifecycle(ws,"example","incoming").save(title="Поставка насосов",stage="Комплектация",point="TPR",
          actor="Координатор",reason="Учебная поставка",expected_revision=0,request_id="initial",records=records)
    return ws


def claims_demo(root):
    ws = incoming_demo(root)
    rows = Lifecycle(ws,"example","incoming").read()["snapshot"]["rows"]
    rows["back"]["cause_code"] = "УП-02"
    samples = {
        "mount": "Насосная № 1. По договору № 12 смонтированы и испытаны два насоса У-8 № 140 и 141. Завод «Поток», исполнение А, для помещений.",
        "service": "14 апреля. Дефект корпуса насоса № 140. Повреждение при упаковке, УП-02. 15 апреля эксплуатация уведомлена.",
        "claim43": "Претензия № 43 по П-23. Замена до 10 апреля. Причина УП-02. С 8 апреля усилена упаковка. Проверка 20 апреля.",
        "receipt25": "11 апреля. По претензии № 43 поступил один насос У-8, партия П-25, Завод «Контур».",
    }
    for name,value in samples.items():
        (root/"sources"/(name+".txt")).write_text(value,encoding="utf-8")
    scan(ws,"example")
    docs = {d["relative_path"]: d for d in ws.find_documents("example",limit=100)["documents"]}
    def add(key,kind,title,source,links,**kwargs):
        d = docs[source+".txt"]
        rows[key] = dict(id=key,kind=kind,title=title,owner="Служба качества",basis=samples[source],
            document=dict(doc_id=d["doc_id"],sha256=d["sha256"],locator="Строка 1"),depends=links,**kwargs)
    item = dict(manufacturer="Завод «Поток»",model="У-8",execution="А",condition="Для помещений")
    add("catalog","catalog_item","У-8 · исполнение А","mount",["spec"],edition="2026",**item)
    for i in ("140","141"):
        add("serial"+i,"serial_item","Паспорт № "+i,"mount",["catalog","b24"],serial_no=i,**item)
        add("work"+i,"work","Монтаж Н-"+i,"mount",["contract","issue"],finish="2026-04-09")
        add("mount"+i,"installation","Н-"+i,"mount",["serial"+i,"issue","work"+i],
            tag="Н-"+i,location="Насосная № 1",event_on="2026-04-09")
        add("test"+i,"test","Испытание Н-"+i,"mount",["mount"+i])
    add("fault","service_issue","Трещина корпуса Н-140","service",["serial140"],event_on="2026-04-14",
        assessment="Обнаружено повреждение корпуса",cause_code="УП-02",incident_ref="ДФ-140")
    add("notice","consumer_notice","Письмо от 15 апреля","service",["fault"],event_on="2026-04-15",
        recipient="Служба эксплуатации")
    for i,(key,measure,title) in enumerate([("claim43","claim","Претензия № 43"),("why","cause","Повреждение при упаковке"),
                                          ("prevent","prevention","Усиление упаковки")],1):
        options = dict(indicator="Нет повреждений корпуса",due_on="2026-04-20") if i==3 else {}
        add(key,"hold_action",title,"claim43",["back","why"] if i==3 else ["back"],
            event_on="2026-04-08",sequence=str(i),measure=measure,assessment=title,**options)
    add("b25","delivery","Насос · П-25","receipt25",["lot3"],batch_no="П-25",supplier="Завод «Контур»",
        model="У-8",quantity="1",unit="шт.",location="Склад № 1",received_on="2026-04-11")
    add("replace","replacement","Замена насоса","claim43",["claim43","b25"],claim_no="43",
        due_on="2026-04-10",event_on="2026-04-15")
    Lifecycle(ws,"example").create_plan(plan_id="claims",name="Претензии и монтаж",stage="Комплектация",
                                      point="TPR",object_id="station",owner="Служба качества")
    Lifecycle(ws,"example","claims").save(title="Проверка замены",stage="Комплектация",point="TPR",
          actor="Координатор",reason="Учебный пример",expected_revision=0,request_id="initial",records=list(rows.values()))
    return ws


def responses_demo(root):
    from uvyazka.project_summary import ProjectSummary

    ws = claims_demo(root)
    rows = Lifecycle(ws, "example", "claims").read()["snapshot"]["rows"]
    sources = {
        "reply": "5 марта получение подтверждено. 7 марта направили ответ на № З-38 от 03.03.2026 и новую спецификацию.",
        "objection": "8 марта заказчик отклонил решение. Нужен расчёт резерва.",
        "split": "Партия П-25. Два насоса. По одному в счёт претензий 43 и 44. П-23, два возврата по одной штуке.",
    }
    for name, value in sources.items():
        (root / "sources" / (name+".txt")).write_text(value, encoding="utf-8")
    scan(ws, "example")
    docs = {d["relative_path"]: d for d in ws.find_documents("example", limit=100)["documents"]}

    def proof(name):
        doc = docs[name+".txt"]
        return dict(doc_id=doc["doc_id"], sha256=doc["sha256"], locator="Строка 1")

    anchors = {item["anchor"]["channel"]: item["anchor"] for item in search_sources(ws,"example")["items"]}
    owner = "Служба качества"
    rows["letter"] = dict(id="letter", kind="complaint", title="Замена производителя",
        claim_no="ВХ-17", owner=owner, applicant="Учебный заказчик", event_on="2026-03-04",
        due_on="2026-03-09", request_text="Представить уточнённую спецификацию",
        basis="Письмо заказчика № З-38 от 03.03.2026", letter_no="З-38", letter_on="2026-03-03",
        communications=[anchors["outlook"]])
    previous = []
    for index, (step, title, source) in enumerate([
            ("acknowledge", "Получение подтверждено", "reply"),
            ("investigate", "Сверили состав поставки с протоколами", None),
            ("reply_sent", "Направлена уточнённая спецификация", "reply"),
            ("decline", "Заказчику нужен расчёт резерва", "objection")], 5):
        extra = dict(document=proof(source)) if source else dict(communications=[anchors["teams"], anchors["telemost"]])
        if step == "decline":
            extra["next_step"] = "Приложить расчёт резервного насоса и повторно направить ответ"
        if step == "reply_sent":
            extra.update(reply_to_no="З-38", reply_to_on="2026-03-03")
        rows[step] = dict(id=step, kind="complaint_event", title=title, owner=owner, response_step=step,
                          reviewer="Координатор", basis=title, assessment=title, sequence="1",
                          event_on=f"2026-03-{index:02}", depends=["letter", *previous], **extra)
        previous = [step]
    rows["b25"].update(quantity="2", document=proof("split"), basis=sources["split"])
    rows["back2"] = dict(rows["back"], id="back2", sequence="2", title="Второй возврат П-23",
                         document=proof("split"), basis=sources["split"])
    rows["claim44"] = dict(rows["claim43"], id="claim44", title="Претензия № 44", sequence="4",
                           depends=["back2"], document=proof("split"), basis=sources["split"])
    for number in ("43","44"):
        part = "part"+number
        rows[part] = dict(id=part, kind="claim_share", title="Доля П-25 по № "+number,
                          owner=owner, quantity="1", unit="шт.", depends=["claim"+number,"b25"],
                          document=proof("split"), basis=sources["split"])
        key = "replace" if number == "43" else "replace2"
        rows[key] = dict(rows["replace"], id=key, title="Замена по № "+number, claim_no=number,
                         depends=["claim"+number,part], document=proof("split"), basis=sources["split"])
    Lifecycle(ws,"example").create_plan(plan_id="responses",name="Обращения и замены",stage="Комплектация",
                                      point="TPR",object_id="station",owner=owner)
    Lifecycle(ws,"example","responses").save(title="Ответ заказчику",stage="Комплектация",point="TPR",
          actor="Координатор",reason="Учебная переписка",expected_revision=0,request_id="initial",records=list(rows.values()))
    ProjectSummary(ws, "example").index()
    observations = []
    for key, name, value in (("measurement","Смонтировано по обмеру","8"), ("act","Предъявлено по акту","10")):
        doc = docs[key+".txt"]
        observations.append(dict(id=key, name=name, group="quantities", value=value, raw_value=value+" м",
            unit="m", basis="same_scope", entity="Напорная линия", property="Протяжённость",
            revision_set="2026-03", sources=[dict(doc_id=doc["doc_id"],sha256=doc["sha256"],page_number=2)]))
    ws.record_observations("example", observations, "volume-example")
    ws.compare_facts("example", "measurement", "act")
    return ws


def records_demo(root):
    import json
    from uvyazka.core import connection
    from uvyazka.project_registers import upsert_register_row
    ws = responses_demo(root)
    sample = "Входящее ВХ-17. Проверить расчёт резерва до 12 марта. Поставлено на контроль 9 марта."
    (root/"sources"/"instruction.txt").write_text(sample+"\n10 марта. Проверить паспорт и исполнение насоса до 15 марта.",encoding="utf-8")
    archive = ["ВХ-12. Передать паспорт насоса", "Получение подтверждено", "Направлен ответ о передаче",
               "Заявитель согласовал передачу", "Паспорт передан", "Обращение закрыто", "В дело 01-12 за 2026 г."]
    (root/"sources"/"archive.txt").write_text("\n".join(archive), encoding="utf-8")
    scan(ws,"example")
    docs = {name: next(d for d in ws.find_documents("example", query=name)["documents"] if d["relative_path"]==name)
            for name in ("spec.txt", "archive.txt", "instruction.txt")}
    def doc(name):
        return dict(doc_id=docs[name]["doc_id"],sha256=docs[name]["sha256"],locator="Строка 1")
    with connection(ws.db_path("example")) as db:
        item = db.execute("select cells,sources from project_register_rows where register_id='correspondence' and row_id='letter'").fetchone()
        sources = json.loads(item["sources"])
        sources.append(dict(sources[0], attachment="Спецификация.txt", path="spec.txt",sha256=docs["spec.txt"]["sha256"]))
        upsert_register_row(db,"correspondence","letter",json.loads(item["cells"]),"message.txt",sources,
                            reason="Учебный пример вложения")
    common = dict(owner="Инженер ПТО",basis=sample,document=doc("instruction.txt"))
    records = [
        dict(id="spec-file", kind="attachment_check", title="Спецификация к письму", owner="Служба качества",
             attachment_name="Спецификация.txt", depends=["letter"], basis="Учебная опись ВХ-17. Спецификация на 2 листах, один экземпляр.",
             mark_type="listed",mark_name="Спецификация",inventory_name="Спецификация",
             mark_sheets="3",inventory_sheets="2",mark_copies="1",inventory_copies="1",document=doc("spec.txt")),
        dict(id="missing-file",kind="attachment_check",title="Расчёт резерва",owner="Инженер ПТО",
             attachment_name="Резерв.pdf",depends=["letter"],basis="Запрошен расчёт"),
        dict(id="resolve",kind="instruction",title="Расчёт резервного насоса",issuer="Руководитель проекта",
             event_on="2026-03-09",due_on="2026-03-12",assessment="Проверить расчёт резерва",depends=["letter"],**common),
        dict(id="control",kind="instruction_action",title="Постановка на контроль",event_on="2026-03-09",
             instruction_step="supervise",depends=["resolve"],**common),
    ]
    def evidence(i):
        return dict(basis=archive[i], document={**doc("archive.txt"), "locator":f"Строка {i+1}"})
    records.append(dict(id="z-archive", kind="complaint", title="Паспорт насоса", claim_no="ВХ-12",
                        owner="Инженер ПТО", applicant="Учебный заказчик", event_on="2026-02-10",
                        due_on="2026-02-16", request_text="Передать паспорт насоса", **evidence(0)))
    previous = []
    for i,step in enumerate(("acknowledge","reply_sent","accept","implement","close_case"),1):
        key = "passport-" + step
        records.append(dict(id=key, kind="complaint_event", title=archive[i], assessment=archive[i],
                            owner="Инженер ПТО", reviewer="Координатор", event_on=f"2026-02-{10+i}",
                            response_step=step, sequence="1", depends=["z-archive",*previous], **evidence(i)))
        previous = [key]
    records.append(dict(id="file-passport", kind="filing", title="Паспорт и подтверждение передачи",
                        file_index="01-12", file_year="2026", position_title="Делопроизводитель",
                        owner="А. Петрова", event_on="2026-02-16", depends=["z-archive",*previous], **evidence(6)))
    Lifecycle(ws,"example","responses").save(title="Контроль исполнения",stage="Комплектация",point="TPR",
          actor="Координатор",reason="Резолюция по письму",expected_revision=1,request_id="registry",records=records)
    return ws


def bi_demo(root, *, full=False):
    """Two reporting dates, entirely synthetic and prepared before the HTTP server starts."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import patch
    first = datetime.now(timezone.utc) - timedelta(days=42 if full else 7)
    with patch("uvyazka.lifecycle.now", return_value=first.isoformat()):
        ws = records_demo(root)
    if full:
        seed_history(ws, root, first)
    plan = Lifecycle(ws, "example", "responses")
    rows = plan.read()["snapshot"]["rows"]
    corrected = dict(rows["spec-file"], mark_sheets="2", basis="Учебная опись и исправленная отметка ВХ-17")
    added = dict(rows["missing-file"], id="passport-file", title="Паспорт к письму", attachment_name="Паспорт.pdf")
    instruction = dict(rows["resolve"], id="verify-passport", title="Проверка паспорта",
                       event_on="2026-03-10", due_on="2026-03-15", assessment="Проверить паспорт и исполнение насоса",
                       document=dict(rows["resolve"]["document"],locator="Строка 2"),
                       basis="Учебная резолюция о проверке паспорта")
    plan.save(title="Сверка описи",stage="Комплектация",point="TPR",actor="Координатор",
              reason="Уточнено число листов и состав приложений",expected_revision=3 if full else 2,
              request_id="inventory",records=[corrected,added,instruction])
    plan.record_decision(revision=4 if full else 3, stamp=plan.read()["report"]["stamp"], request_id="review-file",
                         actor="Координатор", outcome="return", reason="Уточнить состав приложений",
                         protocol="Учебный протокол № 17")
    return ws


def seed_history(ws, root, first):
    from datetime import timedelta
    from unittest.mock import patch
    def week(i):
        return patch("uvyazka.lifecycle.now", return_value=(first+timedelta(weeks=i)).isoformat())
    def update(ledger, i, title, records, remove=None):
        snap = ledger.read()["snapshot"]
        with week(i):
            ledger.save(title=title,stage=snap["stage"],point=snap["point"],actor="Координатор",
                        reason=title,request_id="week-"+str(i),expected_revision=snap["revision"],
                        records=records,remove=remove)
    claims = Lifecycle(ws,"example","claims")
    (root/"sources"/"evaluation.txt").write_text("12 апреля. Упаковка усилена. На дату проверки повторов нет.",encoding="utf-8")
    scan(ws,"example")
    proof = ws.find_documents("example",query="evaluation.txt")["documents"][0]
    decision = dict(id="evaluation",kind="hold_action",title="Оценка упаковки",owner="Служба качества",
                    basis="Акт проверки тары",assessment="На дату проверки повторов нет",reviewer="Инженер контроля",
                    event_on="2026-04-12",sequence="1",measure="effectiveness",depends=["back","prevent"],
                    document=dict(doc_id=proof["doc_id"],sha256=proof["sha256"],locator="Строка 1"))
    update(claims,1,"Проверка меры",[decision])
    linked = Lifecycle(ws,"example","responses")
    cases = linked.read()["snapshot"]["rows"]
    update(linked,2,"Ссылка на меру по претензии",[dict(cases["fault"],prevention_ref="claims/prevent"),
                                                     cases["notice"]],["prevent"])
    with week(3):
        claims.create_plan(plan_id="start-up",name="Пусконаладка",stage="Испытания",point="TPR",
                           object_id="station",owner="Инженер ПНР")
        Lifecycle(ws,"example","start-up").save(title="Проверка насосов",stage="Испытания",point="TPR",
            actor="Инженер ПНР",reason="Начало испытаний",expected_revision=0,request_id="first",
            records=[dict(id="pump",kind="requirement",title="Запуск резерва",basis="Учебная программа испытаний")])
    work = Lifecycle(ws,"example","volumes")
    base = next(r for r in work.read()["snapshot"]["rows"].values() if r["kind"]=="work")
    update(work,4,"Получены сведения об оплате",[dict(base,paid="4000")])


def reporting_demo(root):
    from datetime import date, timedelta
    from uvyazka.project_reports import save_report
    ws = bi_demo(root,full=True)
    save_report(ws,"example",request_id="first",title="Учебная насосная · ход работ",author="Координатор",
                recipient="Технический заказчик",distribution="Учебный пример",as_of=date.today().isoformat(),
                compare_to=(date.today()-timedelta(days=35)).isoformat(),
                forecast="Срок испытаний зависит от проверки паспорта и согласования замены.")
    return ws


def control_demo(root):
    from datetime import date, datetime, timedelta, timezone
    from unittest.mock import patch
    from uvyazka.project_reports import save_report, reports
    from uvyazka.report_control import record_action
    ws = bi_demo(root,full=True)
    def day(delta):
        return (date.today()+timedelta(days=delta)).isoformat()
    def act(key,action,**fields):
        return record_action(ws,"example",request_id=key,actor="Координатор",action=action,fields=fields)["id"]
    rule=act("weekly","schedule",title="Ход работ по насосной",owner="Инженер ПТО",recipient="Технический заказчик",
             frequency="weekly",first=day(-14))
    for i,offset in enumerate((-14,-7,0),1):
        with patch("uvyazka.project_reports.now",return_value=(datetime.now(timezone.utc)+timedelta(days=offset)).isoformat()):
            save_report(ws,"example",request_id="weekly-"+str(i),title="Ход работ по насосной",author="Инженер ПТО",
                        recipient="Технический заказчик",distribution="Учебный пример",as_of=day(offset),
                        compare_to=day(offset-7),forecast="Срок испытаний зависит от проверки паспорта и согласования замены.",
                        target=dict(metric="review",date=day(offset+7),value=(73,68,65)[i-1]),
                        assumptions="Включены все планы насосной")
        act("ready-"+str(i),"attach",schedule=rule,due=day(offset),edition=i)
        if i!=3:
            act("sent-"+str(i),"delivered",schedule=rule,due=day(offset),sent_on=day(offset),
                evidence="Учебное письмо № "+str(i))
    for i,(label,person,recipient,offset) in enumerate((
            ("Сводка по поставкам","Служба снабжения","Руководитель проекта",-2),
            ("Объёмы и акты","Инженер ПТО","Генподрядчик",2),
            ("Готовность к испытаниям","Инженер ПНР","Технический заказчик",4))):
        act("plan-"+str(i),"schedule",title=label,owner=person,recipient=recipient,frequency="fortnight",first=day(offset))
    data=reports(ws,"example",3)["data"]
    for key,label,person,offset in [("passport-file","Согласовать состав паспорта","Служба качества",1),
                                    ("verify-passport","Уточнить срок проверки насоса","Главный инженер",3)]:
        line=next(j for j,r in enumerate(data["items"],1) if r["key"]==key)
        act("question-"+key,"request",edition=3,line=line,title=label,owner=person,due=day(offset))
    return ws


def demo_baseline(ws,key,files):
    from uvyazka import cde, cde_packages as packs, cde_baseline as baseline
    args=ws,"example",key
    name="Насосная · Поставка.csv"
    files[name]="Марка,Количество\nН1,2".encode()
    def pull():
        return cde.access(ws,"example",source_id=key,action="pull",paths=[name])["results"][0]["version"]
    package=packs.save(*args,title="Насосная · Поставка оборудования",recipient="ПТО",
                       lines=[dict(code="НС-7",name="Ведомость поставки",kind="main",version=pull())])
    sealed=packs.seal(*args,**package,reason="Ведомость по спецификации",plan_id="supply",plan_revision=1)
    def config():
        return cde.inventory(*args)["packages"][0]["baseline"]
    b=config()
    baseline.record(*args,package=package["package"],expected=0,stamp=b["current"],action="approve",
                    reason="Учебный протокол № 31 о составе комплекта")
    files[name]="Марка,Количество\nН1,3".encode()
    pull()
    return package,sealed,config()


def demo_continuity(ws,key):
    from datetime import date,timedelta
    from uvyazka import cde, cde_packages as packs, cde_letters, cde_baseline, lifecycle_handover
    args=ws,"example",key
    plan=Lifecycle(ws,"example","supply")
    plan.create_plan(plan_id="installation-ready",object_id="station",name="Подготовка к монтажу",owner="Начальник участка",
        stage="Монтаж",point="TPR",cycle=dict(phase="Реализация",object_stage="Строительство",
        model_cycle="Контроль готовности",previous_plan="supply",previous_revision=1))
    incoming=Lifecycle(ws,"example","installation-ready")
    today=date.today()
    for i,choice in enumerate(plan.read()["handover"]["choices"][:2]):
        hand=lifecycle_handover.record(plan,action="sent",revision=1,target="installation-ready",target_revision=0,
            decision=choice["decision"],item=choice["item"],actor="ГИП",reason="Условие готовности к монтажу",
            owner="ПТО",due=(today+timedelta(days=(4 if i else -2))).isoformat())
        if i:
            lifecycle_handover.record(incoming,revision=0,action="accepted",actor="ПТО",reason="Реестр № 4",**hand)
    def cfg():
        return cde.inventory(*args)["packages"][0]["baseline"]
    for i,r in enumerate(cfg()["risks"]):
        def step(action,reason,**kw):
            b=cfg()
            cde_baseline.record(*args,package=pid,action=action,reason=reason,risk=r["id"],expected=b["expected"],
                                stamp=b["current"],**kw)
        pid=cde.inventory(*args)["packages"][0]["id"]
        step("monitor",r["response"],owner="Служба комплектации",due=today.isoformat())
        step("mitigated","Ответ поставщика № 27")
        if not i:
            step("evaluate","Протокол испытаний № 11",evaluation=dict(observed="Параметры подтверждены частично",
                likelihood="medium",impact="high",effect="partial",acceptable=False))
    version=next(v["version"] for v in cde.inventory(*args)["versions"] if v["path"]=="Насосная · Поставка.csv")
    batch=packs.save(*args,title="Ведомость насосной",recipient="Заказчик",additional=["ПТО","Служба качества"],
        lines=[dict(code="НС-7",name="Ведомость поставки",kind="main",version=version)])
    for i,pid in enumerate(batch["batch"]):
        data=dict(package=pid,revision=1)
        issue=packs.seal(*args,**data,reason="Учебная рассылка")["issue"]
        name=["Заказчик","ПТО","Служба качества"][i]
        cde.access(ws,"example",source_id=key,action="publish",issue=issue,recipient=name,reason="Учебная рассылка")
        lid=cde_letters.record(*args,**data,expected=0,issued_on=today.isoformat(),number=f"У-3/{i+1}",
            sender="Проектный отдел",signer="ГИП",message="Направляем ведомость для контроля")["letter"]
        if i<2:
            cde_letters.record(*args,**data,expected=lid,sent_on=today.isoformat(),evidence="Учебный журнал")
        if not i:
            packs.receipt(*args,**data,received_on=today.isoformat(),evidence="Учебная квитанция")


if __name__ == "__main__":
    from cde_demo import webdav, seed, engineering_demo, demo_snapshots, demo_packages
    with TemporaryDirectory() as temp, webdav() as (url, files):
        project = control_demo(Path(temp))
        key=seed(project,url,files)
        engineering_demo(project,key,files)
        demo_snapshots(project,key,files)
        demo_packages(project,key)
        from cde_demo import demo_reviews
        _,last=demo_reviews(project,key,files)
        from cde_demo import demo_reissue,demo_alignment
        demo_reissue(project,key,files,last)
        demo_alignment(project,key,files,arrays=True,extended=True)
        from cde_demo import demo_control
        demo_control(project,key,extended=True)
        from cde_demo import demo_complete
        demo_complete(project,key)
        from uvyazka import cde, cde_packages as packs
        args=project,"example",key
        regs=cde.inventory(*args)["alignments"]
        if regs:
            packet=packs.save(*args,title="Насосная · Контроль геометрии",recipient="ПТО",lines=[
                dict(code="ГП-4",name="План насосной",kind="main",version=regs[0]["version"])])
            packs.seal(*args,**packet,reason="Контроль опор и внешних ссылок")
        supply=Lifecycle(project,"example","supply")
        supply.record_decision(revision=1,stamp=supply.read()["snapshot"]["assessment"]["stamp"],
            request_id="sample-return",actor="ГИП",outcome="return",reason="Уточнение",protocol="Протокол № 14")
        demo_baseline(project,key,files)
        demo_continuity(project,key)
        from uvyazka.project_participants import ProjectParticipants
        for recipient in ("ПТО","Заказчик","Служба качества"):
            ProjectParticipants(project,"example").save("Выдача","organization",recipient,"Получатель")
        from uvyazka.project_time import read
        assert read(project,"example",plan="volumes")["trace"]
        from uvyazka.model_lineage import register, choices
        from uvyazka.model_delivery import check
        history=read(project,"example")
        pair=[m for m in history["models"] if m["name"].endswith("/План насосной.dxf")]
        if len(pair)>=2:
            def element(m):
                ds=m["dataset"]
                return dict(dataset=ds,object=choices(project,"example",dataset=ds)["items"][0]["object"])
            item=dict(left=element(pair[-1]),right=element(pair[0]),title="Ось насосной",
                      standard="СТО учебного проекта",clause="4.1")
            documents=[f["version"] for f in history["editions"] if f["name"]=="План насосной.dxf"]
            first=register(project,"example",**item,version=documents[-1],edition="01",reason="Начальная привязка")
            register(project,"example",**item,version=documents[0],edition="02",reason="Уточнена длина оси",
                     link=first["link"],expected=1,suggested=True)
            rule=dict(dataset=pair[0]["dataset"],section="elements",fields=["native_id","layer"],minimum=1)
            old=check(project,"example",**rule,basis="Учебное ТЗ · 1",constraints={"classifier":{"path":"category","values":["ARC"]}})
            revised=check(project,"example",**rule,basis="Учебное ТЗ · 2",expected=old["id"],
                  constraints={"classifier":{"path":"category","values":["ARC","LINE"]}})
            from uvyazka.delivery_profiles import publish,apply
            scope=dict(discipline="Генплан",stage="РД")
            initial=publish(project,"example",**scope,reason="Первая поставка",rules=[old["id"]])
            apply(project,"example",uid=initial["id"],dataset=pair[-1]["dataset"])
            new=publish(project,"example",**scope,reason="Изменены допустимые типы",rules=[revised["id"]],
                        expected=initial["id"])
            passed=apply(project,"example",uid=new["id"],dataset=pair[0]["dataset"])
            from uvyazka.delivery_control import plan as expect,evidence
            from uvyazka import cde_archive,cde_publish
            from uvyazka.verify_configuration import make_receipt
            from datetime import date,timedelta
            def assignment(title,owner,days,protocol=None):
                params=dict(uid=new["id"],reason="Учебный график")
                event=expect(project,"example",**params,title=title,owner=owner,
                             due=(date.today()+timedelta(days=days)).isoformat())
                if protocol:
                    expect(project,"example",**params,item=event["item"],expected=event["id"],run=protocol["id"])
            assignment("Сводная разбивка","Геодезист",-3)
            assignment("Сети площадки","Группа НВК",4)
            assignment("План насосной","Группа ГП",1,passed)
            extra=next(m for m in history["models"] if m["name"].endswith("Реперы.dxf"))
            assignment("Реперы","Геодезист",0,apply(project,"example",uid=new["id"],dataset=extra["dataset"]))
            packet=next(p for p in history["packages"] if p.get("baseline"))
            manifest=cde_archive.manifest_bytes(cde_archive.catalogue(*args,packet["id"]))
            with cde_archive.export(*args,packet["id"]) as (stream,length):
                result=cde_archive.verify(*args,packet["id"],stream,length)
            evidence(project,"example",key=key,package=packet["id"],expected=0,action="import",
                     receipt=make_receipt(manifest,result["verified"]),reason="Учебная сверка")
            name="План насосной.dxf"
            files[name]=files[name].replace(b"1350",b"1450")
            next_version=cde.access(project,"example",source_id=key,action="pull",paths=[name])["results"][0]["version"]
            cde_publish.read_model(*args,next_version)
        serve(project, 8824)
