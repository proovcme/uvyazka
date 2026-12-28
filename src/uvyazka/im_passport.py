"""Versioned, non-geometric trace of one selected lifecycle configuration."""
from collections import defaultdict
import json

from .core import connection, digest, encode, now
from .document_tables import bounded, fingerprint, number
from .lifecycle import Lifecycle, _head, _register, _snapshot, _table
from .lifecycle_decisions import _document
from .lifecycle_model import KINDS, SOURCES, paths
from .review_work import text

RELATIONS = dict(includes="В составе", depends="Основание", document="Источник",
                 message="Фрагмент обсуждения", register="Строка реестра", model="Элемент модели",
                 calculation="Выполненный расчёт", task="Результат проверки", decision="Рассмотрено",
                 authority="Полномочия", kit="Сверка оборудования")


def validate_passport(data):
    broken, unknown = [], []
    for edge in data["edges"]:
        if edge["kind"] not in RELATIONS:
            unknown.append(edge)
        if any(edge[k] not in data["nodes"] for k in ("source", "target")):
            broken.append(edge)
    return dict(broken=broken, unknown=unknown)


def _build(ledger, db, revision):
    plan = ledger.plan_id
    snap = _snapshot(db, _head(db, plan) if revision is None else revision, plan)
    revision = snap["revision"]
    nodes, edges, warnings = {}, [], []
    root = "object"
    obj = ledger.plan["object_id"]
    title = ledger.plan["name"]
    if obj:
        try:
            values = _register(db, dict(register_id="objects", row_id=obj))["values"]
            title = values.get("object") or next(iter(values.values()), title)
        except ValueError:
            warnings.append("Объект отсутствует в реестре")
    nodes[root] = dict(kind="Объект" if obj else "План", title=title, object_id=obj)

    def edge(source, target, kind, **metadata):
        edges.append(dict(source=source, target=target, kind=kind, **metadata))

    def source(ref, target, kind="document", **metadata):
        doc, sha = ref["doc_id"], ref["sha256"]
        key = f"doc:{doc}:{sha}"
        if key not in nodes:
            row = db.execute("select relative_path from documents where doc_id=?", (doc,)).fetchone()
            if row:
                nodes[key] = dict(kind="Документ", title=row[0], doc_id=doc, sha256=sha)
        info = {k:ref[k] for k in ("locator","page_number","pages","table_id","row_number","parser_revision",
                                   "channel","block","offset","edition") if k in ref}
        edge(key, target, kind, **info, **metadata)

    def evidence(key, item):
        for role in ("document", "authority"):
            if item.get(role):
                source(item[role], key, role)
        for ref in item.get("communications", []):
            source(ref.get("anchor", ref), key, "message")

    parents = set()
    for uid, row in snap["rows"].items():
        key = "card:" + uid
        pin = snap["pins"][uid]
        anchors = pin["anchors"]
        state = snap["assessment"]["external"][uid]
        nodes[key] = dict(kind=KINDS[row["kind"]], title=row["title"], card=uid, revision=pin["revision"],
                          **{k:row[k] for k in ("owner","unit","currency","frame","model_id","element_id") if k in row})
        edge(root, key, "includes")
        for parent in row.get("depends", []):
            parents.add(parent)
            amounts = [v for k,v in SOURCES.items() if row.get(k)==parent]
            edge("card:"+parent, key, "depends", revision=pin["links"][parent], quantities=amounts)
            if pin["links"][parent] != snap["pins"][parent]["revision"]:
                warnings.append(row["title"]+" · перепроверить связь с "+snap["rows"][parent]["title"])
        evidence(key, row)
        for line in snap.get("statements",{}).get(uid,[]):
            source(line,key,role=line["role"],position=line["position"],cells=line["cells"],
                   document_number=line["document_number"])
        for role, ref in state.get("kit", {}).get("sources", {}).items():
            source(ref, key, "kit", role=role, run=row["kit_run"])
        if row.get("register"):
            ref = row["register"]
            stamp = anchors.get("register")
            rid = "register:"+fingerprint([ref,stamp])
            nodes[rid] = dict(kind="Строка реестра", title=row["title"], **ref, stamp=stamp)
            edge(rid, key, "register")
            try:
                if _register(db, ref)["stamp"] != stamp:
                    warnings.append(row["title"]+" · строка реестра изменилась")
            except ValueError:
                warnings.append(row["title"]+" · нет строки реестра")
        if row.get("model_id"):
            mid = "model:"+fingerprint([row["model_id"], row["element_id"]])
            nodes[mid] = dict(kind="Элемент модели", title=row["title"], model_id=row["model_id"],
                              element_id=row["element_id"])
            edge(mid, key, "model")
        for role, table, column in (("calculation","engineering_records","item_id"),("task","review_tasks","task_id")):
            item = row.get(role+"_id")
            if not item:
                continue
            rev = anchors.get(role+"_revision")
            ref = f"{role}:{item}:{rev}"
            edge(ref, key, role)
            if ref in nodes or not _table(db, table):
                continue
            extra = " and kind='calculation'" if role=="calculation" else ""
            saved = db.execute(f"select payload from {table} where {column}=? and revision=?"+extra,
                               (item,rev)).fetchone()
            if not saved:
                continue
            work = json.loads(saved[0])
            nodes[ref] = dict(kind="Расчётное дело" if role=="calculation" else "Задача проверки",
                              title=work["title"], revision=rev, item_id=item)
            if role=="calculation":
                result = work["data"]
                nodes[ref].update({k:result[k] for k in ("method","method_revision","solver") if k in result})
                for anchor in work["sources"]:
                    source(anchor, ref)
            else:
                for unit in work["units"]:
                    for anchor in unit["sources"]:
                        source(anchor, ref, unit_id=unit["id"])
    for seq, payload in db.execute("""select decision_id,payload from lifecycle_plan_decisions
                                      where plan_id=? and revision=? order by decision_id""", (plan,revision)):
        item = json.loads(payload)
        key = f"decision:{seq}"
        nodes[key] = dict(kind="Протокол", title=item["protocol"], decision_id=seq)
        evidence(key, item.get("details") or {})
        for uid in sorted(snap["rows"].keys()-parents):
            edge("card:"+uid, key, "decision")
    result = dict(schema="uvyazka.passport/1", project_id=ledger.project, plan_id=plan, revision=revision,
                  nodes=nodes, edges=edges, relations=RELATIONS, warnings=warnings)
    return dict(result, **validate_passport(result))


def passport(workspace, project_id, plan_id="main", revision=None):
    ledger = Lifecycle(workspace, project_id, plan_id)
    with connection(ledger.path, readonly=True) as db:
        db.execute("begin")
        return bounded(_build(ledger, db, revision))


def _impacts(ledger, db, revision):
    data = _build(ledger, db, revision)
    links = defaultdict(list)
    addresses = defaultdict(list)
    nodes = data["nodes"]
    for edge in data["edges"]:
        links[edge["source"]].append(edge["target"])
        if nodes.get(edge["source"], {}).get("doc_id"):
            label = nodes[edge["source"]]["title"]
            location = edge.get("locator") or edge.get("page_number") or edge.get("block")
            addresses[edge["target"]].append(label + (" · "+str(location) if location else ""))
    reviews = {}
    if _table(db, "im_impact_reviews"):
        for key, payload in db.execute("""select item,payload from im_impact_reviews
                                    where plan_id=? and revision=? order by seq""", (ledger.plan_id,revision)):
            reviews[key] = json.loads(payload)

    hashes = {}
    def actual(doc_id):
        if doc_id not in hashes:
            try:
                _, path = ledger.ws.source_record(ledger.project, doc_id, _db=db)
                hashes[doc_id] = digest(path) if path.is_file() else None
            except (OSError, ValueError):
                hashes[doc_id] = None
        return hashes[doc_id]

    items = []
    for origin, node in nodes.items():
        if not node.get("doc_id"):
            continue
        sha = actual(node["doc_id"])
        if sha == node["sha256"]:
            continue
        for target, route in paths(links,[origin]).items():
            if target == origin or target not in nodes:
                continue
            key = fingerprint([ledger.plan_id,revision,origin,sha,target])
            review = reviews.get(key)
            proof = review and review.get("document")
            stale = bool(proof and actual(proof["doc_id"]) != proof["sha256"])
            items.append(dict(key=key, source=node["title"], status="changed" if sha else "missing",
                              target=nodes[target]["title"], kind=nodes[target]["kind"],
                              path=[nodes[k]["title"] for k in route if k in nodes],
                              addresses=addresses[target], review=review, stale=stale))
    return dict(project_id=ledger.project,plan_id=ledger.plan_id,revision=revision,items=items,
                pending=sum(not r["review"] or r["stale"] for r in items),
                broken=data["broken"],warnings=data["warnings"])


def impacts(workspace, project_id, plan_id, revision):
    ledger = Lifecycle(workspace,project_id,plan_id)
    with connection(ledger.path,readonly=True) as db:
        db.execute("begin")
        return bounded(_impacts(ledger,db,revision))


def review_impact(ledger, *, revision, key, expected, outcome, actor, reason, document=None):
    """Append a human explanation only. Never change the disposition of a check or decision."""
    from .im_journal import mutation
    number(revision,"revision",1)
    number(expected,"expected",0)
    text(actor,"автор",300)
    text(reason,"обоснование")
    if outcome not in ("unaffected","corrected") or (document is not None) != (outcome=="corrected"):
        raise ValueError("Для исправления укажите документ, редакцию и пункт")
    with connection(ledger.path) as db:
        db.execute("begin immediate")
        current = _impacts(ledger,db,revision)
        row = next((r for r in current["items"] if r["key"]==key),None)
        if not row or (row["review"] or {}).get("version",0)!=expected:
            raise ValueError("Изменились основания или вывод. Обновите список")
        entry = dict(outcome=outcome,actor=actor,reason=reason,recorded_at=now(),version=expected+1)
        if document is not None:
            entry["document"] = _document(ledger,db,document)
        db.execute("""create table if not exists im_impact_reviews(
                    seq integer primary key,plan_id text, revision integer,item text,payload text)""")
        db.execute("insert into im_impact_reviews(plan_id,revision,item,payload) values(?,?,?,?)",
                   (ledger.plan_id,revision,key,encode(entry)))
        mutation(db,"impact",key,row["source"]+" → "+row["target"],row["review"] or {},entry,
                 actor=actor,reason=reason,revision=revision,plan_id=ledger.plan_id)
        return entry
