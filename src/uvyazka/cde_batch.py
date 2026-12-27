"""Separate addressed copies of a common manifest. The mailing list stays private."""
from collections import defaultdict
from .core import encode
from .lifecycle import _table
from .review_work import text


def grouped(db,package):
    return _table(db,"cde_batch") and db.execute(
        "select 1 from cde_batch where package=?",(package,)).fetchone() is not None


def create(db,key,package,data,additional):
    if (not isinstance(additional,list) or not 1<=len(additional)<=99 or
            data.get("full") or data.get("reissue")):
        raise ValueError("Для новой рассылки укажите до 99 дополнительных получателей")
    names=[data["recipient"]]+[text(n,"получатель",250).strip() for n in additional]
    if len({" ".join(n.casefold().split()) for n in names})!=len(names):
        raise ValueError("В списке есть повторяющиеся получатели")
    if any(not l["version"] for l in data["lines"] if l["kind"]!="reference"):
        raise ValueError("Перед рассылкой заполните все позиции описи")
    db.execute("""create table if not exists cde_batch(
                  package integer primary key, batch integer not null)""")
    ids=[package]
    for name in names[1:]:
        pid=db.execute("insert into cde_packages(source_id) values(?)",(key,)).lastrowid
        db.execute("insert into cde_manifests values(?,?,?)",(pid,1,encode(dict(data,recipient=name))))
        ids.append(pid)
    db.executemany("insert into cde_batch values(?,?)",[(pid,package) for pid in ids])
    return ids


def attach(db,packs):
    if not packs or not _table(db,"cde_batch"):
        return
    by_id={p["id"]:p for p in packs}
    groups=defaultdict(list)
    for pid,batch in db.execute("select package,batch from cde_batch order by package"):
        if pid in by_id:
            groups[batch].append(by_id[pid])
    for batch,members in groups.items():
        rows=[]
        for p in members:
            status=("withdrawn" if p.get("annulled") else p["delivery"]["status"]
                    if p["state"]=="published" else p["state"])
            rows.append(dict(package=p["id"],recipient=p["recipient"],status=status,
                             attempts=p["delivery"]["attempts"],received=bool(p["receipt"]),
                             retry=status in ("failed","delayed","retry_pending")))
        count=sum(r["received"] for r in rows)
        group=dict(id=batch,rows=rows,received=count,total=len(rows),retry=sum(r["retry"] for r in rows),
                   status="received" if count==len(rows) else "partial" if count else "waiting")
        group["audit"]=audit(db,batch,rows,roster(db))
        for p in members:
            p["batch"]=group


def render(ws,project,key,batch):
    from datetime import date,datetime
    from html import escape
    from .cde import inventory
    packs={p["id"]:p for p in inventory(ws,project,key)["packages"]}
    root=packs.get(batch)
    if not root or root.get("batch",{}).get("id")!=batch:
        raise ValueError("Лист рассылки недоступен")
    group=root["batch"]
    labels={"planning":"Опись","shared":"К выдаче","sending":"Публикация","uncertain":"Проверить публикацию",
            "conflict":"Конфликт","waiting":"Ждём отправку","sent":"Ждём квитанцию","failed":"Недоставка",
            "delayed":"Задержка","retry_pending":"Повтор подготовлен","resent":"Повтор отправлен",
            "received":"Получено","withdrawn":"Отозван"}
    def day(d):
        return date.fromisoformat(d).strftime("%d.%m.%Y")
    rows=[]
    for r in group["rows"]:
        p=packs[r["package"]]
        receipt=p["receipt"]
        proof=(day(receipt["received_on"])+" · "+escape(receipt.get("incoming") or receipt["evidence"])) if receipt else "—"
        history=[]
        for l in reversed(p.get("letters",[])):
            send=l["dispatch"]
            status=day(send["sent_on"]) if send else "не подтверждено"
            error=l.get("failure") or {}
            history.append(f'№ {escape(l["number"])} · {status} {escape(error.get("code",""))}')
        rows.append(f"""<tr><td>{p["id"]}</td><td>{escape(r["recipient"])}</td>
          <td>{"<br>".join(history) or "—"}</td><td>{labels.get(r["status"],"Проверить")}</td><td>{proof}</td></tr>""")
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Лист рассылки № {batch}</title><style>
body{{margin:5% auto;max-width:970px;padding:0 16px;font:15px/1.5 'Segoe UI',sans-serif;color:#193644;overflow-wrap:anywhere}}
header{{border-top:4px solid #08786d;padding:16px 0}}h1{{font-size:24px;margin:6px 0}}
table{{width:100%;border-collapse:collapse;table-layout:fixed}}th,td{{padding:9px 5px;text-align:left;border-bottom:1px solid #c1d5d6;vertical-align:top}}
th:first-child{{width:7%}}tr{{break-inside:avoid}}small{{color:#426371}}@page{{size:A4 landscape;margin:15mm}}
@media print{{body{{margin:0;max-width:none;padding:0;font-size:10pt}}}}@media(max-width:600px){{body{{font-size:12px;padding:0 6px}}}}
</style><header><small>Внутренний лист рассылки № {batch} · {datetime.now():%d.%m.%Y %H:%M}</small>
<h1>{escape(root["title"])}</h1>Подтвердили получение {group["received"]} из {group["total"]} ·
Контроль повтора {group["retry"]}</header>
<table><thead><tr><th>№ СОД</th><th>Адресат</th><th>Письмо и отправка</th><th>Состояние</th><th>Получение</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table><p><small>Сведения на момент формирования. Квитанция подтверждает получение комплекта.
Решения по документам ведутся отдельно.</small></p></html>"""


def roster(db):
    if not _table(db,"file_register_participants"):
        return []
    return [dict(r) for r in db.execute("select * from file_register_participants order by name,id")]


def audit(db,batch,rows,people):
    import json
    from .document_tables import fingerprint
    log=[]
    if _table(db,"cde_recipient_checks"):
        log=[dict(id=r[0],**json.loads(r[1])) for r in db.execute(
            "select id,payload from cde_recipient_checks where batch=? order by id desc",(batch,))]
    prior=log[0] if log else {}
    names={r["recipient"] for r in rows}
    keys={r["id"]:r for r in people}
    norm=lambda s:" ".join(s.casefold().split())
    items=[]
    for name in sorted(names):
        saved=prior.get("bindings",{}).get(name)
        matches=[p for p in people if norm(p["name"])==norm(name)]
        current=keys.get(saved["id"]) if saved else matches[0] if len(matches)==1 else None
        status=("confirmed" if saved and saved==current else "changed" if saved else
                "match" if current else "ambiguous" if matches else "missing")
        items.append(dict(name=name,status=status,current=current,saved=saved))
    return dict(items=items,expected=prior.get("id",0),stamp=fingerprint([sorted(names),people]),
                state="changed" if prior and any(x["status"]!="confirmed" for x in items)
                else "approved" if prior else "open",history=log)


def check_recipients(ws,project,key,*,batch,expected,stamp,bindings,reason):
    from .core import connection,now
    from . import cde_publish as pub
    from .cde_packages import listing
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"publisher")
        if type(batch)!=int or not grouped(db,batch) or type(expected)!=int:
            raise ValueError("Выберите рассылку")
        ids={r[0] for r in db.execute("select package from cde_batch where batch=?",(batch,))}
        rows=[p for p in listing(db,{key}) if p["id"] in ids]
        people=roster(db)
        state=audit(db,batch,rows,people)
        if not rows or state["expected"]!=expected or state["stamp"]!=stamp or state["state"]=="approved":
            raise ValueError("Рассылка или реестр изменились. Обновите список")
        index={p["id"]:p for p in people}
        if (not isinstance(bindings,dict) or set(bindings)!={r["recipient"] for r in rows}
                or any(not isinstance(i,str) or i not in index for i in bindings.values())
                or len(set(bindings.values()))!=len(rows)):
            raise ValueError("Назначьте отдельного участника каждому получателю")
        entry=dict(actor=pub.principal(),at=now(),reason=text(reason,"основание",500),
                   bindings={k:index[v] for k,v in bindings.items()})
        db.execute("""create table if not exists cde_recipient_checks(
            id integer primary key,batch integer,payload text)""")
        db.execute("insert into cde_recipient_checks(batch,payload) values(?,?)",(batch,encode(entry)))
    return dict(batch=batch)


def guard(db,package):
    if not grouped(db,package) or not _table(db,"cde_recipient_checks"):
        return
    batch=db.execute("select batch from cde_batch where package=?",(package,)).fetchone()[0]
    import json
    row=db.execute("select payload from cde_recipient_checks where batch=? order by id desc limit 1",(batch,)).fetchone()
    if row:
        people={p["id"]:p for p in roster(db)}
        if any(people.get(p["id"])!=p for p in json.loads(row[0])["bindings"].values()):
            raise ValueError("Реестр участников изменился. Повторите сверку рассылки")
