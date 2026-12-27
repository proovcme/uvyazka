"""Revision ledger and repeatable review of a selected lifecycle configuration."""
import json
from datetime import date

from .core import connection, encode, now
from .decision_readiness import decision_readiness
from .document_tables import bounded, fingerprint, number
from .engineering_work import EngineeringWork
from .lifecycle_model import KINDS, EXTRA, COMMON, OPTIONS, analyse, compare, graph, paths, validate
from .lifecycle_decisions import capture, inspect_decision, missing
from .review_work import ReviewWork, identifier, text

SQL = """
begin immediate;
create table if not exists lifecycle_plans(
 plan_id text primary key, object_id text, name text not null, stage text not null,
 point text not null, owner text not null, created_at text not null);
create table if not exists lifecycle_plan_versions(
 plan_id text not null references lifecycle_plans(plan_id), revision integer not null,
 created_at text not null, title text not null, actor text not null, reason text not null,
 request_id text not null, signature text not null, payload text not null,
 primary key(plan_id,revision), unique(plan_id,request_id));
create table if not exists lifecycle_plan_decisions(
 decision_id integer primary key, plan_id text not null, revision integer not null,
 request_id text not null, signature text not null, payload text not null,
 foreign key(plan_id,revision) references lifecycle_plan_versions(plan_id,revision),
 unique(plan_id,request_id));
create table if not exists lifecycle_cycles(
 plan_id text primary key references lifecycle_plans(plan_id),
 phase text not null, object_stage text not null, model_cycle text not null,
 previous_plan text, previous_revision integer,
 foreign key(previous_plan,previous_revision) references lifecycle_plan_versions(plan_id,revision));
"""
WARNING = ("Проверен только выбранный состав. Основания и роли задаёт автор. "
           "Сводка и запись протокола не удостоверяют подпись или соответствие проекта.")


def schema():
    from . import lifecycle_supply as supply
    from . import lifecycle_quality as quality
    from . import lifecycle_appraisal as appraisal
    return dict(kinds=KINDS, common=sorted(COMMON), extra={k: sorted(v) for k, v in EXTRA.items()},
                appraisal=dict(kinds=appraisal.KINDS, labels=appraisal.LABELS,
                               required=appraisal.REQUIRED, hints=appraisal.HINTS),
                quality=dict(kinds=quality.KINDS,labels=quality.LABELS,required=quality.REQUIRED,hints=quality.HINTS),
                supply=dict(kinds=supply.KINDS,labels=supply.LABELS,required=supply.REQUIRED,hints=supply.HINTS),
                options=OPTIONS, required=["id", "kind", "title", "basis"],
                examples=[
                    dict(id="r1", kind="requirement", title="Резервирование", basis="Учебное ТЗ, п. 2",
                         criterion="Минимум один резервный насос", method="Сверка спецификации", owner="ГИП"),
                    dict(id="d1", kind="design", title="Резервный насос", depends=["r1"],
                         basis="Учебная схема", owner="Проектировщик")],
                anchors=dict(document=["doc_id", "sha256", "locator"], register=["register_id", "row_id"]),
                warning=WARNING)


def _table(db, name):
    return db.execute("select 1 from sqlite_master where type='table' and name=?", (name,)).fetchone()


def _initialize(db):
    if _table(db, "lifecycle_cycles"):
        return
    db.executescript(SQL)
    if db.execute("select 1 from lifecycle_plans where plan_id='main'").fetchone():
        return
    db.execute("insert into lifecycle_plans values ('main',null,'Общий план проекта','','TPR','',?)", (now(),))
    # Copy the old ledger once, in the same transaction. Keep original payloads and receipts intact.
    if _table(db, "lifecycle_revisions"):
        db.execute("""insert into lifecycle_plan_versions
            select 'main',revision,created_at,title,actor,reason,request_id,signature,payload
            from lifecycle_revisions""")
        db.execute("""insert into lifecycle_plan_decisions
            select decision_id,'main',revision,request_id,signature,payload from lifecycle_decisions""")


def recent_plans(workspace, project):
    """Homepage preview of saved assessments. Never initialize or rescan a project here."""
    items = []
    with connection(workspace.db_path(project), readonly=True) as db:
        if _table(db,"lifecycle_plan_versions"):
            versions = db.execute("""select v.plan_id, v.revision, p.name, v.payload
                from lifecycle_plan_versions v join lifecycle_plans p on v.plan_id=p.plan_id
                where v.revision=(select max(h.revision) from lifecycle_plan_versions h
                    where h.plan_id=v.plan_id)
                order by v.created_at desc, v.rowid desc limit 3""")
            for plan, revision, name, payload in versions:
                snap = json.loads(payload)
                report = snap["assessment"]
                tab = next((k for k in ("supply","appraisal","quality") if k in report), None)
                if not tab:
                    tab = "work" if report.get("balances") else "control"
                items.append(dict(plan_id=plan, revision=revision, title=snap["title"], name=name,
                                  stage=snap["stage"], issues=len(report["issues"]), tab=tab))
    return dict(project_id=project,items=items)


def _head(db, plan_id):
    return db.execute("select coalesce(max(revision),0) from lifecycle_plan_versions where plan_id=?",
                      (plan_id,)).fetchone()[0]


def _snapshot(db, revision, plan_id):
    number(revision, "revision", 0)
    if revision == 0:
        return dict(revision=0, rows={}, pins={}, title="Начало", point="TPR", stage="", assessment=None)
    row = db.execute("select payload from lifecycle_plan_versions where plan_id=? and revision=?",
                     (plan_id, revision)).fetchone()
    if not row:
        raise ValueError("Нет такой версии в выбранном проекте")
    return json.loads(row[0])


def _compare_versions(before, after):
    def cards(snap):
        return {key:dict(row,statements=snap["statements"][key]) if key in snap.get("statements",{}) else row
                for key,row in snap["rows"].items()}
    return compare(cards(before), cards(after))


def _register(db, anchor):
    if not _table(db, "project_register_rows"):
        raise ValueError("Нет реестров проекта")
    item = db.execute("""select r.fields,d.cells,d.sources,d.source_path from project_register_rows d
                        join project_registers r on r.id=d.register_id where d.register_id=? and d.row_id=?""",
                      (anchor["register_id"], anchor["row_id"])).fetchone()
    if not item:
        raise ValueError("Строка реестра не найдена")
    keys = [field["id"] for field in json.loads(item["fields"])]
    return dict(stamp=fingerprint(list(item)), values=dict(zip(keys, json.loads(item["cells"]))))


def _cycle(db, plan_id):
    row = db.execute("""select phase,object_stage,model_cycle,previous_plan,previous_revision
                        from lifecycle_cycles where plan_id=?""", (plan_id,)).fetchone()
    return dict(row) if row else None


class Lifecycle:
    def __init__(self, workspace, project_id, plan_id="main"):
        self.ws, self.project = workspace, project_id
        self.plan_id = identifier(plan_id, "plan_id")
        self.path = workspace.db_path(project_id)
        self.work = ReviewWork(workspace, project_id)
        with connection(self.path) as db:
            _initialize(db)
            row = db.execute("select * from lifecycle_plans where plan_id=?", (plan_id,)).fetchone()
            if not row:
                raise ValueError("План проверки не найден в выбранном проекте")
            self.plan = dict(row, cycle=_cycle(db, plan_id))

    def create_plan(self, *, plan_id, object_id, name, stage, point, owner, cycle=None):
        identifier(plan_id, "plan_id")
        for value in (name, stage, owner):
            text(value, "реквизиты плана", 200)
        text(object_id, "объект", 250)
        if point not in ("TPR", "TPKR") or plan_id == "main":
            raise ValueError("Выберите отдельный план и тип точки решения")
        plan = dict(plan_id=plan_id, object_id=object_id, name=name, stage=stage, point=point, owner=owner)
        if cycle is not None:
            if not isinstance(cycle, dict) or set(cycle) - {
                    "phase","object_stage","model_cycle","previous_plan","previous_revision"}:
                raise ValueError("Уточните реквизиты цикла")
            cycle = {"previous_plan": None, "previous_revision": None, **cycle}
            for key in ("phase", "object_stage", "model_cycle"):
                text(cycle.get(key), key, 200)
            if cycle["previous_plan"] is not None or cycle["previous_revision"] is not None:
                identifier(cycle["previous_plan"], "previous_plan")
                number(cycle["previous_revision"], "previous_revision", 1)
        with connection(self.path) as db:
            db.execute("begin immediate")
            if cycle and cycle["previous_plan"]:
                prior_version = db.execute("""select 1 from lifecycle_plans p
                    join lifecycle_plan_versions v using(plan_id)
                    where p.object_id=? and p.plan_id=? and v.revision=?""",
                    (object_id, cycle["previous_plan"], cycle["previous_revision"])).fetchone()
                if not prior_version or cycle["previous_plan"] == plan_id:
                    raise ValueError("Выберите сохранённую версию другого плана этого объекта")
            prior = db.execute("select * from lifecycle_plans where plan_id=?", (plan_id,)).fetchone()
            if prior:
                if _cycle(db, plan_id) != cycle or any(prior[k] != v for k, v in plan.items()):
                    raise ValueError("Такой идентификатор плана уже занят")
                return dict(prior, cycle=cycle)
            _register(db, dict(register_id="objects", row_id=object_id))
            plan["created_at"] = now()
            db.execute("""insert into lifecycle_plans values
                        (:plan_id,:object_id,:name,:stage,:point,:owner,:created_at)""", plan)
            if cycle:
                db.execute("""insert into lifecycle_cycles values
                    (:plan_id,:phase,:object_stage,:model_cycle,:previous_plan,:previous_revision)""",
                    dict(cycle, plan_id=plan_id))
        return dict(plan, cycle=cycle)

    def plans(self, object_id=None):
        with connection(self.path, readonly=True) as db:
            rows = db.execute("""select p.*,coalesce(max(v.revision),0) head from lifecycle_plans p
                left join lifecycle_plan_versions v using(plan_id)
                where (? is null or p.object_id=?) group by p.plan_id order by p.created_at,p.plan_id""",
                              (object_id, object_id))
            items = [dict(row) for row in rows]
            names = {}
            for item in items:
                item["cycle"] = _cycle(db, item["plan_id"])
                key = item["object_id"]
                if key and key not in names:
                    try:
                        values = _register(db, dict(register_id="objects", row_id=key))["values"]
                        names[key] = values.get("object") or next(iter(values.values()), "")
                    except ValueError:
                        names[key] = "Объект отсутствует в реестре"
                item["object_name"] = names.get(key)
            return bounded(dict(project_id=self.project, items=items))

    def _spatial(self, row, models):
        from .construction.planning import Planning
        model_id = row["model_id"]
        if model_id not in models:
            planner = Planning(self.ws)
            model = planner.model(self.project, model_id)
            models[model_id] = (model["source"], {str(e["id"]): e for e in model["elements"]})
        source, elements = models[model_id]
        element = elements.get(row["element_id"])
        if not element or not element.get("mesh"):
            raise ValueError("У выбранного элемента нет доступной геометрии")
        mesh = element["mesh"]
        bounds = [*mesh["bbox_min_m"], *mesh["bbox_max_m"]]
        if "box" in row and row["box"] != bounds:
            raise ValueError("Габариты отличаются от модели. Уберите ручные координаты для загрузки из модели")
        anchors = source.get("sources", []) + (element.get("source") or {}).get("sources", [])
        if anchors:
            Planning(self.ws).validate_sources(self.project, anchors)
        return bounds

    def _anchor(self, db, row, state, models, kit_cache):
        if row.get("model_id"):
            self._spatial(row, models)
        if "document" in row:
            doc = row["document"]
            rec, _ = self.ws.source_record(self.project, doc["doc_id"], _db=db)
            live = self.ws.source_state(self.project, doc["doc_id"], full_hash=True, _db=db)
            if not doc["sha256"] or rec["sha256"] != doc["sha256"] or live["status"] != "content_hash_matches":
                raise ValueError("Документ изменён или недоступен")
            state["document"] = rec["relative_path"]
        if "register" in row:
            reg = _register(db, row["register"])
            state["register"] = reg["stamp"]
            if row["kind"] == "work":
                state["schedule"] = {k: reg["values"][k] for k in ("start", "finish", "actual_finish")
                                     if reg["values"].get(k)}
        if row.get("calculation_id"):
            result = EngineeringWork(self.ws, self.project).get("calculation", row["calculation_id"])["items"][0]
            state["calculation_revision"] = result["revision"]
            if not result["method_current"] or not result["current_sources"]:
                raise ValueError("Проверить расчёт и его исходные данные")
        if row.get("kit_run"):
            from .lifecycle_kit import evaluate_kit
            evaluate_kit(self.ws, self.project, db, row, state, kit_cache)

    def _evaluate(self, db, snap, edited=(), previous=None):
        rows, pins = snap["rows"], snap["pins"]
        groups = {role: [r["task_id"] for r in rows.values() if r.get("role") == role and r.get("task_id")]
                  for role in OPTIONS["role"]}
        readiness = decision_readiness(self.ws, self.project, **groups, _db=db, _work=self.work)
        tasks = {t["task_id"]: t for group in readiness["groups"].values() for t in group["tasks"]}
        external, models, kit_cache, volume_cache = {}, {}, {}, {}
        for key, row in rows.items():
            state = external[key] = {}
            if row["kind"] == "attachment_check":
                from .lifecycle_records import mail_files
                state["mail_files"] = mail_files(self.ws, self.project, db, rows, row)
                state["attachment_stamp"] = fingerprint(state["mail_files"])
            lines = snap.get("statements",{}).get(key)
            if lines:
                from .volume_rows import summarize, verify_sources
                state["statement"] = summarize(row,lines)
                changed = verify_sources(self,db,lines,volume_cache)
                if changed:
                    state.update(stale=True, problem="Перепроверить строки · "+", ".join(changed))
            if row.get("communications"):
                from .lifecycle_sources import resolve_source
                links = []
                prior_report = snap.get("assessment") or (previous or {}).get("assessment") or {}
                prior_items = prior_report.get("external", {}).get(key, {}).get("communications", [])
                for anchor in row["communications"]:
                    try:
                        links.append(resolve_source(self.ws, self.project, db, anchor))
                    except (ValueError, OSError) as exc:
                        if key in edited:
                            raise ValueError(f"{row['title']} — {exc}") from exc
                        prior_item = next((i for i in prior_items if i["anchor"] == anchor), {})
                        links.append(dict(prior_item, anchor=anchor, stale=True))
                        state.update(stale=True, problem=str(exc))
                state["communications"] = links
            scope = self.plan["object_id"]
            if scope and row.get("object_id", scope) != scope:
                raise ValueError("В плане есть запись другого объекта")
            if scope and row.get("register", {}).get("register_id") == "objects" and row["register"]["row_id"] != scope:
                raise ValueError("В плане есть ссылка на другой объект")
            if row.get("task_id"):
                t = tasks[row["task_id"]]
                if (scope or row.get("object_id")) and (scope or row["object_id"]) != t["object_id"]:
                    raise ValueError("У задачи другой объект")
                state.update(task_revision=t["revision"], matched=not t["issues"])
                if key in edited:
                    saved = db.execute("select payload from review_tasks where task_id=? and revision=?",
                                       (row["task_id"], t["revision"])).fetchone()
                    proof = fingerprint([unit.get("result") for unit in json.loads(saved[0])["units"]])
                    pins[key]["proof"] = proof
                    prior = previous["pins"].get(key, {})
                    if prior.get("proof") == proof and (prior.get("repeat") or
                            pins[key]["links"] != prior.get("links") or
                            key in (previous.get("assessment") or {}).get("stale", {})):
                        pins[key]["repeat"] = True
                if pins[key].get("repeat"):
                    state.update(stale=True, problem="После изменения оснований нужен новый вывод проверки")
            try:
                self._anchor(db, row, state, models, kit_cache)
            except (ValueError, OSError) as exc:
                if key in edited:
                    raise ValueError(f"{row['title']} — {exc}") from exc
                state.update(stale=True, problem=str(exc))
            anchors = {k: v for k, v in state.items() if k in ("task_revision", "calculation_revision", "register", "attachment_stamp")}
            if key in edited:
                pins[key]["anchors"] = anchors
            elif pins[key]["anchors"] != anchors:
                state.update(stale=True, problem="Обновлена задача, строка реестра или расчёт")
            if row.get("task_id") and tasks[row["task_id"]]["counts"]["needs_recheck"]:
                state["stale"] = True
        report = analyse(rows, pins, external)
        readiness.pop("generated_at")
        report.update(external=external, readiness=readiness, accepted=False)
        scope_key = [] if self.plan_id == "main" else [self.project, self.plan_id]
        report["stamp"] = fingerprint([*scope_key, snap["revision"], report])
        return report

    def save(self, *, title, stage, point, actor, reason, request_id, expected_revision, records, remove=None,
             kit_selection=None, volume_selection=None):
        """Apply complete replacement rows atomically. Omitted rows keep their dependency pins."""
        for value in (title, stage, actor, request_id):
            text(value, "реквизиты версии", 200)
        text(reason, "причина изменения")
        number(expected_revision, "expected_revision", 0)
        if point not in ("TPR", "TPKR"):
            raise ValueError("Выберите ТПР или ТПКР")
        if self.plan_id != "main" and (point != self.plan["point"] or stage != self.plan["stage"]):
            raise ValueError("Для другого этапа или типа точки создайте отдельный план")
        if remove is None:
            remove = []
        if not isinstance(remove, list) or not isinstance(records, list):
            raise ValueError("Ожидается список записей")
        request = [title, stage, point, actor, reason, expected_revision, records, remove]
        if volume_selection is not None:
            if records or remove or kit_selection is not None:
                raise ValueError("Перенос строк выполняется отдельной версией")
            request.append({"volume_selection":volume_selection})
        if kit_selection is not None:
            if records or remove:
                raise ValueError("Перенос сверки выполняется отдельной версией")
            request.append(kit_selection)
        signature = fingerprint(request)
        with connection(self.path) as db:
            db.execute("begin immediate")
            retry = db.execute("select signature,revision from lifecycle_plan_versions where plan_id=? and request_id=?",
                               (self.plan_id, request_id)).fetchone()
            if retry:
                if retry[0] != signature:
                    raise ValueError("Повтор запроса с другим содержанием")
                return dict(project_id=self.project, plan_id=self.plan_id, revision=retry[1])
            if _head(db, self.plan_id) != expected_revision:
                raise ValueError("Конфигурация изменилась. Обновите страницу")
            old = _snapshot(db, expected_revision, self.plan_id)
            rows, pins = old["rows"].copy(), old["pins"].copy()
            statements = old.get("statements",{}).copy()
            if volume_selection is not None:
                from .volume_rows import apply_selection
                records = [apply_selection(self,db,rows,statements,volume_selection)]
            if kit_selection is not None:
                from .lifecycle_kit import import_cards
                records = import_cards(db, self.plan, rows, kit_selection)
                if not records:
                    return dict(project_id=self.project, plan_id=self.plan_id, revision=expected_revision, unchanged=True)
            revision = expected_revision + 1
            for key in remove:
                if identifier(key, "remove") not in rows:
                    raise ValueError("Запись не найдена")
                del rows[key], pins[key]
                statements.pop(key,None)
            edited, models = set(), {}
            for card in records:
                validate(card)
                row = card.copy()
                if row.get("model_id"):
                    row["box"] = self._spatial(row, models)
                if row["kind"] == "work" and row.get("register"):
                    values = _register(db, row["register"])["values"]
                    for column, key in (("start", "start"), ("finish", "finish"), ("actual_finish", "completed")):
                        raw = str(values.get(column, ""))[:10]
                        if raw and key not in row:
                            try:
                                row[key] = date.fromisoformat(raw).isoformat()
                            except ValueError:
                                pass  # The comparison reports an unrecognised date as a discrepancy.
                validate(row)
                key = row["id"]
                if key in edited or key in remove or (key in rows and row["kind"] != rows[key]["kind"]):
                    raise ValueError("Повтор записи или изменение её типа")
                edited.add(key)
                if key in statements and not (row.get("unit") and row.get("volumes_on")):
                    raise ValueError("Для работы с ведомостями укажите единицу и дату сверки")
                rows[key] = row
            if not rows or len(rows) > 400:
                raise ValueError("Выберите от 1 до 400 записей")
            # Canonical order keeps paths, coverage lists and the review stamp stable after JSON reload.
            rows = dict(sorted(rows.items()))
            parents, _, _ = graph(rows)
            for key in edited:
                pins[key] = dict(revision=revision)
                if rows[key]["kind"] in {"defect", "defect_group", "lesson_use", "master_item", "document_event",
                                         "complaint", "complaint_event", "claim_share", "attachment_check",
                                         "instruction", "instruction_action", "filing"}:
                    pins[key]["assessed_by"] = actor
            for key in edited:
                pins[key]["links"] = {ref: pins[ref]["revision"] for ref in parents[key]}
            snap = dict(project_id=self.project, plan_id=self.plan_id, revision=revision, title=title, stage=stage, point=point,
                        actor=actor, reason=reason, created_at=now(), rows=rows, pins=pins)
            if statements:
                snap["statements"] = statements
            if self.plan["cycle"]:
                snap["cycle"] = self.plan["cycle"]
            if self.plan["owner"]:
                snap["plan_owner"] = self.plan["owner"]
            snap["assessment"] = self._evaluate(db, snap, edited, old)
            if len(encode(snap).encode()) > 360*1024:
                raise ValueError("Состав превышает 360 КиБ. Уменьшите объём выбранных данных")
            db.execute("insert into lifecycle_plan_versions values(?,?,?,?,?,?,?,?,?)",
                       (self.plan_id, revision, snap["created_at"], title, actor, reason, request_id, signature, encode(snap)))
        return dict(project_id=self.project, plan_id=self.plan_id, revision=revision)

    def read(self, revision=None, compare_to=None, focus=None):
        with connection(self.path, readonly=True) as db:
            db.execute("begin")
            head = _head(db, self.plan_id)
            snap = _snapshot(db, head if revision is None else revision, self.plan_id)
            snap.setdefault("plan_id", self.plan_id)
            if not snap["revision"]:
                snap.update(stage=self.plan["stage"], point=self.plan["point"], plan_id=self.plan_id)
            versions = [dict(r) for r in db.execute(
                "select revision,title,created_at,actor,reason from lifecycle_plan_versions where plan_id=? order by revision desc",
                (self.plan_id,))]
            report = self._evaluate(db, snap) if snap["revision"] == head else snap["assessment"]
            result = dict(project_id=self.project, plan=self.plan, head=head, versions=versions, historical=head != snap["revision"],
                          snapshot=snap, report=report, warning=WARNING)
            from .cde_baseline import plan_links
            from .lifecycle_handover import view as handover
            result["handover"]=handover(db,self.plan_id,snap["revision"])
            result["deliveries"]=plan_links(db,self.plan_id,snap["revision"])
            if compare_to is not None:
                before = _snapshot(db, compare_to, self.plan_id)
                result["comparison"] = _compare_versions(before,snap)
                result["comparison"]["pins_changed"] = sorted(
                    k for k in before["pins"].keys() & snap["pins"].keys() if before["pins"][k] != snap["pins"][k])
            if focus is not None:
                if identifier(focus, "focus") not in snap["rows"]:
                    raise ValueError("Выбранная запись не найдена")
                parents, children, _ = graph(snap["rows"])
                result["trace"] = dict(upstream=paths(parents, [focus]), downstream=paths(children, [focus]))
            result["decisions"] = []
            live = report
            audited = not result["historical"]
            for item in db.execute("select payload,decision_id from lifecycle_plan_decisions where plan_id=? and revision=? order by decision_id desc",
                                   (self.plan_id, snap["revision"])):
                entry = json.loads(item[0])
                entry["decision_id"] = item["decision_id"]
                if not audited:
                    try:
                        live = self._evaluate(db, snap)
                    except (ValueError, OSError):
                        live = None
                    audited = True
                result["decisions"].append(inspect_decision(self, db, entry, snap, head, live))
            result["workflow"] = self._workflow(db, snap, report, result["decisions"])
            return bounded(result)

    def _workflow(self, db, snap, report, decisions):
        if not snap["revision"]:
            return dict(step="define", actions=[])
        prev = _snapshot(db, snap["revision"] - 1, self.plan_id)
        delta = _compare_versions(prev,snap)
        actions = []
        for issue in report["issues"]:
            key = issue["id"]
            scope = [self.project] if self.plan_id == "main" else [self.project, self.plan_id]
            token = "lc-" + fingerprint([*scope, snap["revision"], issue])[:40]
            proposal = None
            if _table(db, "meeting_proposals"):
                proposal = db.execute("select state from meeting_proposals where id=?", (token,)).fetchone()
            sources = snap["rows"][key].get("communications", [])
            source = {"communications": sources} if sources and key not in report["stale"] else None
            actions.append(dict(request_id=token, state=proposal[0] if proposal else None, source=source,
                                task=dict(name=snap["rows"][key]["title"], owner=issue["owner"] or "",
                                          topic=snap["title"], next_action=issue["message"]),
                                reason=f"Проверка состава № {snap['revision']} · {key} · {snap['stage']}"))
        step = "resolve" if report["status"] == "needs_attention" else "consider"
        if decisions:
            if decisions[0]["needs_review"]:
                step = "resolve"
            elif not decisions[0]["complete"] and decisions[0]["outcome"] == "proceed":
                step = "incomplete"
            else:
                step = "returned" if decisions[0]["outcome"] == "return" else "recorded"
        return dict(step=step, changed=len(delta["changes"]), affected=len(delta["affected"]),
                    recheck=len(report["stale"]), actions=actions)

    def record_decision(self, *, revision, stamp, request_id, actor, outcome, reason, protocol, risks="", details=None):
        """Record a human-reported protocol. Never sign, grant access or issue an instruction."""
        for value in (stamp, request_id, actor):
            text(value, "реквизиты протокола", 200)
        text(reason, "обоснование")
        text(protocol, "документ", 500)
        number(revision, "revision", 1)
        if outcome not in ("return", "proceed"):
            raise ValueError("Укажите возврат или переход")
        entry = dict(revision=revision, actor=actor, outcome=outcome, reason=reason,
                     protocol=protocol, risks=risks, stamp=stamp, project_id=self.project)
        sig = fingerprint(entry if details is None else [entry, details])
        with connection(self.path) as db:
            db.execute("begin immediate")
            retry = db.execute("select signature,payload from lifecycle_plan_decisions where plan_id=? and request_id=?",
                               (self.plan_id, request_id)).fetchone()
            if retry:
                if sig != retry[0]:
                    raise ValueError("Повтор запроса с другим содержанием")
                return json.loads(retry[1])
            if revision != _head(db, self.plan_id):
                raise ValueError("Обновите версию перед записью протокола")
            snap = _snapshot(db, revision, self.plan_id)
            if not isinstance(risks, str):
                raise ValueError("Укажите оценку рисков текстом")
            if (snap["point"] == "TPKR" and outcome == "proceed") or risks:
                text(risks, "оценка риска")
            report = self._evaluate(db, snap)
            if stamp != report["stamp"] or stamp != snap["assessment"]["stamp"]:
                raise ValueError("Основания изменились. Сохраните новую версию проверки")
            if outcome == "proceed" and report["status"] != "ready_for_consideration":
                raise ValueError("Разберите замечания или зафиксируйте возврат")
            if details is not None:
                entry["details"] = capture(self, db, snap, entry, details)
            gaps = missing(entry, snap["point"])
            if gaps and outcome == "proceed":
                raise ValueError("Для перехода дополните протокол. " + ", ".join(gaps))
            entry.update(recorded_at=now(), accepted=False, plan_id=self.plan_id)
            db.execute("insert into lifecycle_plan_decisions(plan_id,revision,request_id,signature,payload) values(?,?,?,?,?)",
                       (self.plan_id, revision, request_id, sig, encode(entry)))
            return entry


def search_lessons(workspace, projects, query):
    """Only opt-in cards from explicitly named active projects; never copy attachments."""
    text(query, "поиск", 200)
    if not isinstance(projects, list) or not 1 <= len(projects) <= 20:
        raise ValueError("Выберите от 1 до 20 проектов")
    items = []
    for project in dict.fromkeys(projects):
        workspace.valid_id(project)
        with connection(workspace.registry, readonly=True) as db:
            if db.execute("select 1 from archived_projects where project_id=?", (project,)).fetchone():
                raise ValueError("Проект в архиве")
        with connection(workspace.db_path(project), readonly=True) as db:
            if _table(db, "lifecycle_plans"):
                heads = db.execute("""select plan_id,payload from lifecycle_plan_versions v where revision=(
                    select max(revision) from lifecycle_plan_versions where plan_id=v.plan_id)""")
            elif _table(db, "lifecycle_revisions"):
                heads = db.execute("select 'main',payload from lifecycle_revisions order by revision desc limit 1")
            else:
                continue
            for plan_id, payload in heads:
                snap = json.loads(payload)
                for row in snap["rows"].values():
                    if row["kind"] != "lesson" or not row.get("share"):
                        continue
                    if query.casefold() in " ".join(row.get(k, "") for k in ("title", "basis", "context")).casefold():
                        items.append(dict(project_id=project, plan_id=plan_id, revision=snap["revision"],
                                          **{k: row[k] for k in ("id", "title", "basis", "context") if k in row}))
    return bounded(dict(items=items, warning="Проверьте актуальность и применимость опыта в исходном проекте."))
