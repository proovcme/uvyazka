"""Private, immutable package configuration and repeatable impact assessments."""
from datetime import date
from decimal import Decimal,InvalidOperation
import json

from . import cde_publish as pub
from .core import connection,encode,now
from .document_tables import fingerprint
from .lifecycle import _table,_head,_snapshot
from .review_work import text


def plans(db):
    if not _table(db,"lifecycle_plan_versions"):
        return []
    return [dict(r) for r in db.execute("""select p.plan_id,p.name,p.stage,max(v.revision) revision
        from lifecycle_plans p join lifecycle_plan_versions v using(plan_id)
        group by p.plan_id order by p.name""")]


def lifecycle(db,plan_id,revision):
    if not plan_id:
        return None
    if not isinstance(plan_id,str) or not _table(db,"lifecycle_plan_versions"):
        raise ValueError("Выберите план жизненного цикла")
    head=_head(db,plan_id)
    if not head or type(revision)!=int or head!=revision:
        raise ValueError("Версия плана изменилась. Обновите опись")
    s=_snapshot(db,head,plan_id)
    name=db.execute("select name from lifecycle_plans where plan_id=?",(plan_id,)).fetchone()[0]
    risks=[]
    for uid,r in s["rows"].items():
        if r["kind"]=="risk_case":
            scale=next((k for k in r.get("depends",[]) if s["rows"].get(k,{}).get("kind")=="risk_scale"),None)
            labels={k:v for k,v in s["rows"].get(scale,{}).items() if k.startswith(("chance_","effect_"))}
            risks.append(dict(id=uid,scale=scale,labels=labels,**{k:r.get(k) for k in
                ("title","event","consequence","owner","finish","response","indicator","likelihood","impact",
                 "residual_likelihood","residual_impact","assessment")}))
    decisions=[]
    for row in db.execute("""select decision_id,payload from lifecycle_plan_decisions
                             where plan_id=? and revision=? order by decision_id""",(plan_id,head)):
        d=json.loads(row["payload"])
        decisions.append(dict(id=row[0],protocol=d.get("protocol"),outcome=d.get("outcome")))
    return dict(plan_id=plan_id,revision=head,name=name,stage=s["stage"],point=s["point"],
                cycle=s.get("cycle"),risks=risks,decisions=decisions,stamp=s["assessment"]["stamp"],
                status=s["assessment"]["status"],rows={k:dict(title=v["title"],kind=v["kind"],
                revision=s["pins"][k]["revision"],parents=v.get("depends",[])) for k,v in s["rows"].items()})


def context(db,key):
    from .cde_coordinates import records,_history
    from .cde_survey import listing
    regs=records(db,{key})
    return _history(db,{key}),regs,listing(db,regs,detail=True)


def capture(db,key,data,plan_id=None,plan_revision=None,ctx=None,references=None):
    history,regs,surveys=ctx or context(db,key)
    chosen={l["version"] for l in data["lines"] if l["version"]}
    references={} if references is None else references
    codes={l["code"] for l in data["lines"] if l["kind"]=="reference"}
    if (not isinstance(references,dict) or not codes.issuperset(references)
            or any(type(v)!=int or v not in history for v in references.values())):
        raise ValueError("Проверьте обозначения и редакции ссылочных документов")
    if ctx is None and any(r["previous"] in references.values() for r in history.values()):
        raise ValueError("Ссылочная редакция заменена. Обновите опись")
    inputs=chosen|set(references.values())
    versions=set(inputs)
    lines=[{k:l.get(k) for k in ("code","name","kind","path","version","sha256")} for l in data["lines"]]
    bindings=[]
    gaps=[f"Ссылочный документ без версии · {l['code']}" for l in lines if l["kind"]=="reference" and l["code"] not in references]
    seen=set()
    for r in regs:
        pair=(r["previous"],r["version"])
        if pair in seen or not inputs.intersection(pair):
            continue
        seen.add(pair)
        versions.update(pair)
        versions.update(v["version"] for v in r.get("xref",{}).values())
        refs=r.get("refs",[])
        for ref in refs:
            if not ref.get("source") and not (ref.get("stop") or "").startswith("Вложение типа Overlay"):
                gaps.append("Не подключена Xref · "+ref["name"]+" · "+ref["key"])
        if r.get("outdated"):
            gaps.append("Привязка № "+str(r["id"])+" · "+r["outdated"])
        bindings.append({k:r.get(k) for k in ("id","previous","version","sources","refs","result","basis","outdated")})
    ids={b["id"] for b in bindings}
    checks=[]
    for s in surveys:
        if s["registration"] not in ids:
            continue
        v=s.get("vertical") or {}
        repeat=s.get("recheck") or {}
        decisions=[]
        for row in s["rows"]:
            for axis,reading in (("xy",row),("h",row.get("vertical") or {})):
                if reading.get("decision"):
                    decisions.append(dict(line=row["line"],point=row["id"],axis=axis,decision=reading["decision"]))
        checks.append(dict(id=s["id"],file=s["filename"],registration=s["registration"],sha256=s["sha256"],
                           counts=s["counts"],heights=v.get("counts"),passport=v.get("passport"),
                           benchmark=v.get("benchmark"),outdated=s["outdated"] or v.get("outdated"),
                           xref_lines=s.get("xref_lines",{}),pending=s["pending"],decisions=decisions,
                           pairs=repeat.get("history",[]),previous=repeat.get("previous")))
    sources=[]
    for version in sorted(versions):
        r=history.get(version)
        if not r:
            gaps.append(f"Нет редакции № {version}")
            continue
        snapshot=(r.get("snapshot") or {}).get("dataset_id")
        if r.get("format") and not snapshot:
            gaps.append("Нет снимка · "+r["path"])
        sources.append(dict(version=version,sha256=r["sha256"],path=r["path"],doc_id=r["doc_id"],
                            dataset=snapshot,in_package=version in chosen))
    return dict(lines=lines,sources=sources,bindings=bindings,checks=checks,gaps=gaps,references=references,
                plan=lifecycle(db,plan_id,plan_revision))


def freeze(db,key,package,revision,issue,reason,configuration):
    db.execute("""create table if not exists cde_baselines(package integer primary key,
                  source_id text, revision integer, issue integer, payload text)""")
    record=dict(configuration=configuration,stamp=fingerprint(configuration),reason=reason,
                actor=pub.principal(),created_at=now())
    db.execute("insert into cde_baselines values(?,?,?,?,?)",(package,key,revision,issue,encode(record)))


def plan_links(db,plan_id,revision):
    if not _table(db,"cde_baselines"):
        return []
    result=[]
    for row in db.execute("select source_id,package,payload from cde_baselines order by package desc"):
        if pub.role(db,row["source_id"])=="blocked":
            continue
        plan=json.loads(row["payload"])["configuration"]["plan"]
        if plan and plan["plan_id"]==plan_id and plan["revision"]<=revision:
            result.append(dict(source_id=row["source_id"],package=row["package"],revision=plan["revision"]))
    return result


def line_delta(before,after):
    a={r["code"]:r for r in before}
    b={r["code"]:r for r in after}
    fields=("name","kind","version","sha256")
    return [dict(code=k,before=(a.get(k) or {}).get("version"),after=(b.get(k) or {}).get("version"),
                 state="added" if k not in a else "removed" if k not in b else "changed")
            for k in sorted(a.keys()|b.keys()) if k not in a or k not in b or any(a[k].get(f)!=b[k].get(f) for f in fields)]


def impact(db,base,p,ctx):
    history,regs,surveys=ctx
    plan=base["plan"]
    pid=plan and plan["plan_id"]
    head=_head(db,pid) if pid else None
    current=capture(db,p["source_id"],p,pid,head,ctx,base.get("references"))
    changes=[]
    def change(kind,name,reason,**links):
        changes.append(dict(kind=kind,name=name,reason=reason,**links))
    versions={s["version"] for s in base["sources"]}
    covered=set(versions)
    for version in versions:
        cursor=history.get(version,{}).get("previous")
        while cursor and cursor not in covered:
            covered.add(cursor)
            cursor=history.get(cursor,{}).get("previous")
    affected_lines=set()
    changed=set()
    for s in base["sources"]:
        v=s["version"]
        current_file=history.get(v)
        replacements=[r["version"] for r in history.values() if r["version"] not in covered and
                      (r.get("previous")==v or (r["path"]==s["path"] and r["version"]>v))]
        if replacements:
            change("source",s["path"],f"№ {v} → № {max(replacements)}",version=v,after=max(replacements))
            changed.add(v)
        if not current_file or (current_file.get("snapshot") or {}).get("dataset_id")!=s["dataset"]:
            change("source",s["path"],"Снимок обновлён или недоступен",version=v)
            changed.add(v)
    affected_lines.update(changed)
    affected=set()
    affected_refs={}
    for b in base["bindings"]:
        refids={r["source"]["version"] for r in b["refs"] or [] if r.get("source")}
        if changed.intersection({b["previous"],b["version"]}|refids) or not any(
                n["id"]==b["id"] for n in current["bindings"]):
            affected.add(b["id"])
            affected_lines.update((b["previous"],b["version"]))
            affected_refs[b["id"]]={r["key"] for r in b["refs"] or []
                if r.get("source") and r["source"]["version"] in changed}
            change("binding",f'Привязка № {b["id"]}',"Изменились источники или привязка",
                   previous=b["previous"],version=b["version"])
    for group,kind,label in (("bindings","binding","Привязка"),("checks","check","Каталог")):
        old={i["id"] for i in base[group]}
        for n in current[group]:
            if n["id"] not in old:
                change(kind,f'{label} № {n["id"]}',"Добавлено после сборки")
    for s in base["checks"]:
        live=next((x for x in current["checks"] if x["id"]==s["id"]),None)
        if s["registration"] in affected or s!=live:
            source=next(b for b in base["bindings"] if b["id"]==s["registration"])
            affected_lines.update((source["previous"],source["version"]))
            lines=sorted({n for k in affected_refs.get(s["registration"],()) for n in s["xref_lines"].get(k,[])})
            change("check",s["file"],(live or {}).get("outdated") or "Изменились проверки, решения или привязка",
                   survey=s["id"],previous=source["previous"],version=source["version"],lines=lines,
                   decisions=len(s["decisions"])+len(s["pairs"]))
    if plan and plan!=current["plan"]:
        new=current["plan"]
        change("plan",plan["name"],f'Версия {plan["revision"]} → {head}' if head!=plan["revision"]
               else "Обновлены решения плана")
        diff={k for k in new["rows"].keys()|plan["rows"].keys() if new["rows"].get(k)!=plan["rows"].get(k)}
        nodes={**plan["rows"],**new["rows"]}
        while True:
            more={k for k,v in nodes.items() if set(v["parents"])&diff}-diff
            if not more:
                break
            diff.update(more)
        for k in sorted(diff):
            change("risk" if nodes[k]["kind"]=="risk_case" else "record",nodes[k]["title"],
                   "Изменение в цепочке плана",item=k)
    if changes:
        for d in (plan or {}).get("decisions",[]):
            change("decision",d["protocol"],"Проверьте основание протокола",decision=d["id"])
        for l in p["lines"]:
            review=l.get("review") or {}
            if review.get("event") and l["version"] in affected_lines:
                change("review",l["code"],"Проверьте решение по позиции",event=review["event"])
    return changes,fingerprint([current,changes])


def describe(db,p,base,events,ctx):
    cfg=base["configuration"]
    changes,stamp=impact(db,cfg,p,ctx)
    last=next((e for e in events if e["action"] in ("verify","revise")),None)
    approved=next((e for e in events if e["action"]=="approve"),None)
    matched=last if last and last["stamp"]==stamp else None
    status=("revise" if matched and matched["action"]=="revise" else "verified" if matched else
            "changed" if changes else "incomplete" if cfg["gaps"] else "approved" if approved else "frozen")
    risks=[]
    for risk in (cfg["plan"] or {}).get("risks",[]):
        event=next((e for e in events if e.get("risk")==risk["id"]),None)
        active=event if event and event["stamp"]==stamp else None
        watch=active if active and active["action"] in ("watch","observe") else None
        assessment=(next((e for e in events if e["id"]==watch["assessment_id"]),None) if watch
                    else active if active and active["action"]=="evaluate" else None)
        done=bool(active and active["action"] in ("mitigated","evaluate"))
        accepted=bool(assessment and assessment["acceptable"])
        state=("breach" if watch and watch.get("breach") else "watch" if watch else "accepted" if accepted else "rework" if assessment else "evaluate" if done else
               "assigned" if active else "stale" if event else "open")
        due=event["due"] if event else risk["finish"]
        readings=[e for e in reversed(events) if watch and e.get("assessment_id")==watch["assessment_id"] and e["action"]=="observe"]
        risks.append(dict(**risk,control=event,done=done or bool(watch),due=due,evaluation=assessment,state=state,
                          watch=watch,readings=readings,
                          overdue=bool(not done and due and due<date.today().isoformat())))
    summary=dict(baseline=base["stamp"],current=stamp,status=status,changes=changes,risks=risks,approved=approved,
                 events=events,expected=events[0]["id"] if events else 0,created_at=base["created_at"],
                 actor=base["actor"],reason=base["reason"],configuration=cfg)
    return summary


def attach(db,packages,contexts):
    if not packages or not _table(db,"cde_baselines"):
        return
    index={p["id"]:p for p in packages}
    bases={}
    for row in db.execute("select package,payload from cde_baselines"):
        if row["package"] in index:
            bases[row["package"]]=json.loads(row["payload"])
    logs={}
    if _table(db,"cde_baseline_events"):
        for r in db.execute("select * from cde_baseline_events order by id desc"):
            if r["package"] in bases:
                logs.setdefault(r["package"],[]).append(dict(id=r["id"],**json.loads(r["payload"])))
    for p in packages:
        key=p["source_id"]
        parent=(p.get("full") or p.get("reissue") or {}).get("package")
        if parent in bases:
            prior=bases[parent]["configuration"]
            p["delta"]=dict(parent=parent,lines=line_delta(prior["lines"],p["lines"]),plan=prior["plan"] and prior["plan"]["plan_id"])
        if p["id"] in bases:
            p["baseline"]=describe(db,p,bases[p["id"]],logs.get(p["id"],[]),contexts[key])


def guard(db,key,package):
    from .cde_packages import listing
    if not _table(db,"cde_baselines"):
        return
    p=next(x for x in listing(db,{key}) if x["id"]==package)
    attach(db,[p],{key:context(db,key)})
    if p.get("baseline",{}).get("status") in ("changed","revise"):
        raise ValueError("Зависимости изменились. Проверьте влияние или перевыпустите комплект")


def record(ws,project,key,*,package,expected,stamp,action,reason,risk=None,owner=None,due=None,evaluation=None,measurement=None):
    from .cde_packages import listing
    from .cde_distribution import annotate
    from .cde_review import _date
    if type(package)!=int or type(expected)!=int or action not in ("approve","verify","revise","monitor","mitigated","evaluate","watch","observe"):
        raise ValueError("Проверьте действие и номер комплекта")
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"publisher")
        packs=listing(db,{key})
        annotate(db,packs)
        p=next((x for x in packs if x["id"]==package and not x.get("annulled")),None)
        if not p or p["state"] not in ("shared","published"):
            raise ValueError("Нужен собранный действующий комплект")
        attach(db,[p],{key:context(db,key)})
        b=p.get("baseline")
        if not b or b["expected"]!=expected or b["current"]!=stamp:
            raise ValueError("Состав или журнал изменился. Обновите комплект")
        event=dict(action=action,actor=pub.principal(),at=now(),stamp=stamp,reason=text(reason,"основание",500))
        if action=="approve":
            if b["status"]!="frozen":
                raise ValueError("Можно утвердить только полный неизменённый состав")
        elif action in ("verify","revise"):
            if b["status"]!="changed":
                raise ValueError("Нет изменений для перепроверки")
            event["impact"]=b["changes"]
        else:
            item=next((r for r in b["risks"] if r["id"]==risk),None)
            if not item:
                raise ValueError("Риск отсутствует в этой конфигурации")
            if action in ("watch","observe"):
                if not isinstance(measurement,dict) or _date(due)<=date.today():
                    raise ValueError("Укажите дату следующего измерения после сегодняшней")
                def numeric(name):
                    raw=text(measurement.get(name),"числовое значение",48).strip().replace(",",".")
                    try:
                        val=Decimal(raw)
                    except InvalidOperation:
                        raise ValueError("Проверьте число") from None
                    if not val.is_finite() or abs(val.adjusted())>30:
                        raise ValueError("Проверьте диапазон числа")
                    return str(val)
                if action=="watch":
                    if item["state"]!="accepted" or measurement.get("limit") not in ("min","max"):
                        raise ValueError("Сначала примите остаточный риск и задайте границу")
                    event.update(assessment_id=item["evaluation"]["id"],threshold=numeric("threshold"),
                                 limit=measurement["limit"],unit=text(measurement.get("unit"),"единица",40))
                else:
                    if item["state"]!="watch":
                        raise ValueError("Сначала назначьте наблюдение")
                    prev=item["watch"]
                    event.update({k:prev[k] for k in ("assessment_id","unit","limit","threshold")})
                    value=numeric("value")
                    diff=Decimal(value)-Decimal(event["threshold"])
                    event.update(value=value,previous=prev["id"],breach=diff>0 if event["limit"]=="max" else diff<0,
                                 planned=prev["due"])
                event.update(risk=risk,owner=item["control"]["owner"],due=due)
            elif action=="evaluate":
                if item["state"]!="evaluate" or not isinstance(evaluation,dict):
                    raise ValueError("Сначала подтвердите выполнение меры для текущего состава")
                prior=item["control"]
                if (evaluation.get("effect") not in ("effective","partial","ineffective")
                        or type(evaluation.get("acceptable"))!=bool or
                        any(evaluation.get(k) not in ("low","medium","high") for k in ("likelihood","impact"))):
                    raise ValueError("Укажите эффективность, оценку риска и решение о приемлемости")
                event.update(risk=risk,owner=prior["owner"],due=prior["due"],completion=prior["id"],
                             assignment=prior["assignment"],indicator=item["indicator"],
                             observed=text(evaluation.get("observed"),"фактический показатель",500),
                             **{k:evaluation[k] for k in ("effect","acceptable","likelihood","impact")})
            elif action=="monitor":
                if item["state"] in ("evaluate","accepted","watch"):
                    raise ValueError("Проверьте решение по текущей мере")
                event.update(risk=risk,owner=text(owner,"ответственный",160),due=_date(due).isoformat())
            else:
                prior=item["control"]
                if not prior or prior["action"]!="monitor" or prior["stamp"]!=stamp:
                    raise ValueError("Сначала назначьте мероприятие для текущего состава")
                event.update(risk=risk,owner=prior["owner"],due=prior["due"],assignment=prior["id"])
        db.execute("""create table if not exists cde_baseline_events(id integer primary key,
                      package integer not null,payload text not null)""")
        db.execute("insert into cde_baseline_events(package,payload) values(?,?)",(package,encode(event)))
        pub.log(db,key,p["issue"],"baseline_"+action,event["reason"])
    return dict(package=package,event=event)
