"""Reconstruct registered evidence at an instant. Never call live engineering readers here."""
from collections import Counter,defaultdict
from datetime import date,datetime,time,timezone
import json

from .core import connection
from .lifecycle import _table
from . import cde_publish


def instant(value):
    if not isinstance(value,str):
        raise ValueError("Укажите дату или момент с часовым поясом")
    if len(value)==10:
        dt=datetime.combine(date.fromisoformat(value),time.max).astimezone()
    else:
        dt=datetime.fromisoformat(value)
        if not dt.tzinfo:
            raise ValueError("Для точного времени нужен часовой пояс")
    return dt.astimezone(timezone.utc)


def iso(dt):
    return dt.astimezone().isoformat(timespec="microseconds")


def events(db):
    """Only logged facts, never inferred from today's mutable status."""
    stream=[]
    def add(when,kind,key,item):
        if when:
            stream.append((instant(when),kind,key,item))
    def rows(table,fields="*"):
        return db.execute(f"select {fields} from {table}") if _table(db,table) else ()
    for r in rows("lifecycle_plan_versions","plan_id,revision,created_at"):
        add(r["created_at"],"plan",r["plan_id"],r["revision"])
    for r in rows("lifecycle_plan_decisions"):
        d=json.loads(r["payload"])
        add(d["recorded_at"],"decision",r["plan_id"],dict(id=r["decision_id"],revision=r["revision"],
            protocol=d["protocol"],outcome=d["outcome"],actor=d["actor"],reason=d["reason"]))
    for r in rows("lifecycle_transfers"):
        d=json.loads(r["payload"])
        add(d["at"],"transfer",r["transfer"] or r["id"],d)
    allowed={r["id"] for r in rows("cde_sources","id") if cde_publish.role(db,r["id"]) in ("reader","editor","publisher","owner","legacy")}
    docs=set()
    for r in rows("cde_versions"):
        docs.add(r["doc_id"])
        if r["source_id"] in allowed:
            add(r["received_at"],"file",(r["source_id"],r["path"]),dict(
                source=r["source_id"],name=r["path"],version=r["version"],sha256=r["sha256"],doc_id=r["doc_id"]))
    if _table(db,"document_versions"):
        for r in db.execute("""select v.*,d.relative_path from document_versions v
                                left join documents d using(doc_id) order by v.rowid"""):
            if r["doc_id"] not in docs:
                add(r["recorded_at"],"document",r["doc_id"],dict(name=r["relative_path"] or r["doc_id"],
                    doc_id=r["doc_id"],sha256=r["sha256"],parser=r["parser_revision"]))
    visible_docs={x[3]["doc_id"] for x in stream if x[1]=="file"}
    models=set()
    for r in rows("model_datasets"):
        m=json.loads(r["payload"])
        src=m["source"]
        if src.get("doc_id") in docs and src["doc_id"] not in visible_docs:
            continue
        models.add(r["dataset_id"])
        add(m.get("created_at"),"model",r["dataset_id"],dict(dataset=r["dataset_id"],format=src.get("format"),
            name=src.get("relative_path") or src.get("model_id") or "Модель",doc_id=src.get("doc_id"),
            sha256=src["sha256"],counts=m["counts"],coverage=(m.get("coverage") or {}).get("warnings",[])[:5]))
    for r in rows("im_model_checks"):
        if r["dataset"] in models:
            add(r["at"],"check",r["dataset"],dict(id=r["id"],at=r["at"],**json.loads(r["payload"])))
    visible_profiles=set()
    for r in rows("delivery_profiles"):
        item=json.loads(r["payload"])
        if all(rule["dataset"] in models for rule in item["rules"]):
            visible_profiles.add(r["id"])
            add(r["at"],"profile",item["profile"],dict(id=r["id"],revision=r["revision"],**item))
    for r in rows("delivery_runs"):
        run=json.loads(r["payload"])
        if r["dataset"] in models and run["uid"] in visible_profiles:
            add(r["at"],"run",(r["profile"],r["dataset"]),dict(id=r["id"],profile=r["profile"],
                dataset=r["dataset"],**run))
    for r in rows("delivery_expectations"):
        item=json.loads(r["payload"])
        if item["uid"] in visible_profiles and (not item["dataset"] or item["dataset"] in models):
            add(r["at"],"expected",r["item"],dict(item=r["item"],id=r["id"],**item))
    for r in rows("im_element_links"):
        item=json.loads(r["payload"])
        if (item["document"]["source"] in allowed and all(item[k]["dataset"] in models for k in ("left","right"))
                and (not item.get("review") or item["review"]["dataset"] in models)):
            add(r["at"],"link",r["link"],dict(link=r["link"],revision=r["revision"],**item))
    packs={r["id"]:r for r in rows("cde_packages") if r["source_id"] in allowed}
    for r in rows("cde_verifications"):
        if r["package"] in packs:
            add(r["at"],"verification",r["package"],dict(id=r["id"],**json.loads(r["payload"])))
    for r in rows("cde_manifests"):
        if r["package"] in packs:
            m=json.loads(r["data"])
            add(m["created_at"],"package",r["package"],dict(id=r["package"],revision=r["revision"],
                title=m["title"],recipient=m["recipient"],source=packs[r["package"]]["source_id"],
                lines=[dict(code=l["code"],name=l["name"],version=l["version"]) for l in m["lines"]]))
    by_issue={r["issue"]:k for k,r in packs.items() if r["issue"]}
    for r in rows("cde_log"):
        if r["issue"] in by_issue and r["source_id"] in allowed and r["state"] in (
                "draft","shared","sending","published","withdrawn","uncertain","conflict"):
            add(r["recorded_at"],"issue",by_issue[r["issue"]],r["state"])
    for pid,r in packs.items():
        if r["receipt"]:
            d=json.loads(r["receipt"])
            add(d["recorded_at"],"receipt",pid,dict(d,recorded_at=iso(instant(d["recorded_at"]))))
    for r in rows("cde_baselines"):
        if r["package"] in packs:
            b=json.loads(r["payload"])
            cfg=b["configuration"]
            plan=cfg.get("plan") or {}
            add(b["created_at"],"baseline",r["package"],dict(stamp=b["stamp"],gaps=cfg["gaps"],
                plan=plan.get("plan_id"),revision=plan.get("revision"),sources=cfg["sources"]))
    for r in rows("cde_baseline_events"):
        if r["package"] in packs:
            d=json.loads(r["payload"])
            add(d["at"],"measure" if d.get("risk") else "control",r["package"],d)
    for r in rows("cde_letters"):
        if r["package"] in packs:
            d=json.loads(r["payload"])
            add(d["recorded_at"],"letter",r["package"],dict(number=d["number"],issued=d["issued_on"]))
            if r["dispatch"]:
                sent=json.loads(r["dispatch"])
                add(sent["recorded_at"],"dispatch",r["package"],dict(number=d["number"],sent=sent["sent_on"]))
    for r in rows("cde_responses"):
        if r["package"] in packs:
            d=json.loads(r["payload"])
            add(d["recorded_at"],"response",r["package"],d)
    for r in rows("cde_recipient_checks"):
        if r["batch"] in packs:
            d=json.loads(r["payload"])
            add(d["at"],"roster",r["batch"],dict(reason=d["reason"],actor=d["actor"]))
    return sorted(stream,key=lambda e:e[0])


def cut(stream,end):
    result=defaultdict(dict)
    for at,kind,key,value in stream:
        if at>end:
            break
        if kind in ("link","check","profile","run","expected","verification"):
            value=dict(value,at=iso(at))
            result[kind+"_history"].setdefault(key,[]).append(value)
        if kind=="transfer":
            previous=result[kind].get(key,{})
            value={**previous,**value,"id":key}
        if kind in ("file","document","model","decision","package","transfer","check"):
            value=dict(value,at=iso(at))
        if kind in ("issue","receipt","control","measure","baseline","letter","dispatch","response","roster"):
            if key in result["package"]:
                p=result["package"][key]
                if kind=="measure":
                    p.setdefault("measures",{})[value["risk"]]=value
                elif kind=="response":
                    p.setdefault("reviews",{}).update({i["code"]:i["status"] for i in value["items"]})
                elif kind=="dispatch":
                    p.setdefault("attempts",[]).append(value)
                else:
                    p[kind]=value
        else:
            result[kind][key]=value
    for k,run in list(result["run"].items()):
        if run["profile"] not in result["profile"]:
            del result["run"][k]
            continue
        result["run"][k]=dict(run,stale=result["profile"][run["profile"]]["id"]!=run["uid"])
    for k,item in list(result["expected"].items()):
        profile=result["profile"].get(item["profile"])
        if not profile:
            del result["expected"][k]
            continue
        run=result["run"].get((item["profile"],item["dataset"]))
        if item["run"] and not run:
            del result["expected"][k]
            continue
        received=iso(instant(item["presented"]))[:10] if item["presented"] else None
        overdue=not received and item["due"]<iso(end)[:10]
        status=("overdue" if overdue else "waiting") if not received else (
            "stale" if run["stale"] or run["id"]!=item["run"] else "passed" if run["passed"] else "failed")
        result["expected"][k]=dict(item,status=status,overdue=overdue,received=received,
            late=bool(received and received>item["due"]),profile_title=profile["title"],active=profile["id"])
    index={(m["doc_id"],m["sha256"]):m["dataset"] for m in result["model"].values()}
    latest={f["doc_id"]:f for f in [*result["document"].values(),*result["file"].values()]}
    for k,item in list(result["link"].items()):
        doc=item["document"]
        newer=result["file"].get((doc["source"],doc["name"]),{}).get("version")
        reasons=[]
        replacements=[]
        if newer!=doc["version"]:
            reasons.append("Изменилась редакция документа")
        for side in ("left","right"):
            ref=item[side]
            if side=="left" and ref["doc_id"] and ref["doc_id"]==item["right"]["doc_id"]:
                continue
            current=latest.get(ref["doc_id"])
            if current and current["sha256"]!=ref["sha256"]:
                reasons.append("Изменилась модель · "+ref["model"])
                replacements.append(dict(side=side,dataset=index.get((ref["doc_id"],current["sha256"])),
                    version=current.get("version"),name=current["name"]))
        result["link"][k]=dict(item,reasons=reasons,replacements=replacements)
    for p in result["package"].values():
        b=p.get("baseline") or {}
        p["changed"]=[s["path"] for s in b.get("sources",[]) if
                      result["file"].get((p["source"],s["path"]),{}).get("version",0)>s["version"]
                      and not any(n["path"]==s["path"] and n["version"]==result["file"][p["source"],s["path"]]["version"]
                                  for n in b["sources"])]
        p["plan_changed"]=bool(b.get("plan") and result["plan"].get(b["plan"])!=b["revision"])
    for t in result["transfer"].values():
        if t["action"] not in ("returned","retired","replaced") and (result["plan"].get(t["source"])!=t["revision"]
                or result["decision"].get(t["source"],{}).get("id")!=t["decision"]):
            t["action"]="stale"
    return result


def summary(db,state):
    out=[]
    for pid,rev in state["plan"].items():
        row=db.execute("""select p.name,p.object_id,v.payload from lifecycle_plans p
            join lifecycle_plan_versions v using(plan_id) where p.plan_id=? and v.revision=?""",(pid,rev)).fetchone()
        s=json.loads(row["payload"])
        a=s["assessment"]
        dec=state["decision"].get(pid)
        if dec and dec["revision"]!=rev:
            dec=None
        transfers=[t for t in state["transfer"].values() if t["target"]==pid and t["action"] in ("sent","accepted","stale")]
        packs=[p for p in state["package"].values() if (p.get("baseline") or {}).get("plan")==pid and p.get("issue")!="withdrawn"]
        attention=sum(bool(p["changed"] or p["plan_changed"] or p["baseline"]["gaps"]) for p in packs)
        failed={src["dataset"] for p in packs for src in p["baseline"]["sources"]
                if src.get("dataset") and state["check"].get(src["dataset"],{}).get("passed") is False}
        datasets={src.get("dataset") for p in packs for src in p["baseline"]["sources"]}
        affected_profiles=[v for v in state["run"].values() if v["dataset"] in datasets
                           and (v["stale"] or not v["passed"])]
        breaches=sum(1 for p in packs for v in p.get("measures",{}).values() if v.get("breach"))
        reasons=[]
        if a["status"]!="ready_for_consideration":
            reasons.append("Не пройдены проверки плана")
        if failed:
            reasons.append(f"Не пройден входной контроль моделей · {len(failed)}")
        if affected_profiles:
            reasons.append(f"Проверить поставки по профилям · {len(affected_profiles)}")
        if breaches:
            reasons.append(f"Нарушены пороги рисков · {breaches}")
        if transfers:
            reasons.append(f"Открытых обязательств · {len(transfers)}")
        if attention:
            reasons.append(f"Проверить комплекты · {attention}")
        status="review" if reasons else "waiting"
        if dec:
            if dec["outcome"]=="return":
                status="returned"
                reasons.append("В протоколе зафиксирован возврат")
            elif not reasons:
                status="proceed"
        out.append(dict(id=pid,name=row["name"],object=row["object_id"],revision=rev,stage=s["stage"],title=s["title"],
            point=s["point"],at=iso(instant(s["created_at"])),actor=s["actor"],reason=s["reason"],decision=dec,status=status,
            reasons=reasons,issues=len(a["issues"]),stale=len(a["stale"]),metrics=a["metrics"],rows=len(s["rows"])))
    return sorted(out,key=lambda p:p["at"],reverse=True)


def snapshot(db,pid,revision):
    if not revision:
        return {}
    return json.loads(db.execute("select payload from lifecycle_plan_versions where plan_id=? and revision=?",
                                 (pid,revision)).fetchone()[0])


def matrix(s,old):
    rows=s.get("rows",{})
    prior=old.get("rows",{})
    a=s.get("assessment",{})
    issues=defaultdict(list)
    for i in a.get("issues",[]):
        issues[i["id"]].append(i["message"])
    nodes=[]
    changed=set()
    for key in sorted(rows.keys()|prior.keys()):
        r=rows.get(key) or prior[key]
        def fields(snap):
            body=dict(snap.get("rows",{}).get(key,{}))
            if key in snap.get("statements",{}):
                body["statement"]=snap["statements"][key]
            return body
        after,before=fields(s),fields(old)
        delta=[dict(field=f,before=before.get(f),after=after.get(f)) for f in sorted(before.keys()|after.keys())
               if before.get(f)!=after.get(f)]
        change="removed" if key not in rows else "added" if key not in prior else "changed" if delta else "same"
        if change!="same":
            changed.add(key)
        nodes.append(dict(id=key,title=r["title"],kind=r["kind"],parents=r.get("depends",[]),
            owner=r.get("owner"),basis=r.get("basis"),document=r.get("document"),issues=issues[key],
            stale=a.get("stale",{}).get(key),change=change,delta=delta,
            data={k:v for k,v in r.items() if isinstance(v,(str,int,float)) and k not in
                  ("id","kind","title","owner","basis","request_id")}))
    children=defaultdict(set)
    current=defaultdict(set)
    for group in (prior,rows):
        for k,r in group.items():
            for parent in r.get("depends",[]):
                children[parent].add(k)
                if group is rows:
                    current[parent].add(k)
    def walk(start,links):
        seen=set(start)
        queue=list(start)
        for k in queue:
            for child in sorted(links[k]-seen):
                queue.append(child)
                seen.add(child)
        return queue
    affected=walk(sorted(changed),children)
    for node in nodes:
        node["affected"]=node["id"] in affected
        node["children"]=sorted(children[node["id"]])
        previous=prior.get(node["id"],{}).get("depends",[])
        node["parents"]=sorted(set(node["parents"])|set(previous))
    trace=[]
    for key,cov in a.get("coverage",{}).items():
        checks=cov["checks"]
        def verified(role):
            match=[k for k in checks if rows[k]["role"]==role]
            return dict(ids=match,passed=bool(match) and all(a["external"].get(k,{}).get("matched")
                        and k not in a["stale"] for k in match))
        chain=walk([key],current)
        trace.append(dict(id=key,title=rows[key]["title"],decisions=cov["implementations"],chain=chain,
            verification=verified("verification"),validation=verified("validation"),
            issues=[k for k in chain if issues[k] or k in a["stale"]]))
    return dict(nodes=nodes,trace=trace,affected=affected,missing=a.get("missing",[]),
                rules=(a.get("quality") or {}).get("exchange",{}))


def event_label(kind,key,value,state,plans):
    labels={"expected":"План поставки","verification":"Сверка архива","profile":"Профиль поставки","run":"Проверка по профилю","link":"Связь элементов","plan":"План","decision":"Протокол","transfer":"Обязательство","file":"Файл СОД",
            "document":"Документ","model":"Снимок","check":"Проверка модели","package":"Опись",
            "baseline":"Состав зафиксирован","control":"Проверка комплекта","issue":"Выдача",
            "measure":"Мероприятие","receipt":"Квитанция","response":"Рассмотрение","roster":"Список рассылки",
            "letter":"Письмо","dispatch":"Отправка"}
    if kind=="plan":
        title=next((p["name"] for p in plans if p["id"]==key),key)+f" · № {value}"
    elif kind in ("profile","run","link"):
        title=value["title"]+f" · № {value['revision']}"
    elif kind=="expected":
        title=value["title"]
    elif kind=="decision":
        title=value["protocol"]
    elif kind=="check":
        title=state["model"].get(key,{}).get("name","")+" · "+value["section"]
    elif kind=="transfer":
        title=state[kind].get(key,{}).get("title","")
    elif kind in ("file","document","model"):
        title=value["name"]
    else:
        title=f"№ {key} · "+state["package"].get(key,{}).get("title","")
    return labels[kind]+" · "+title


def indicators(state):
    """Count registered exceptions in each domain, keeping missing data separate."""
    packs=[p for p in state["package"].values() if p.get("baseline")]
    checks=state["check"]
    links=state["link"]
    runs=list(state["run"].values())
    expected=list(state["expected"].values())
    verifications=list(state["verification"].values())
    return dict(
        verification=dict(total=len(verifications),attention=sum(v["action"]!="confirm" or
                          not v["receipt"]["verified"] for v in verifications)),
        expected=dict(total=len(expected),attention=sum(e["overdue"] for e in expected),
                      failed=sum(e["status"]=="failed" for e in expected)),
        profiles=dict(total=len(runs),attention=sum(r["stale"] or not r["passed"] for r in runs),
                      stale=sum(r["stale"] for r in runs)),
        archive=dict(total=len(packs),attention=sum(bool(p["baseline"]["gaps"]) for p in packs)),
        delivery=dict(total=len(state["model"]),attention=sum(not c["passed"] for c in checks.values()),
                      unchecked=len(state["model"])-len(checks)),
        links=dict(total=len(links),attention=sum(bool(v["reasons"]) for v in links.values())))


def package_mark(item):
    status="Получено" if item.get("receipt") else {
        "draft":"Черновик","shared":"На выдаче","sending":"Публикация","published":"Опубликовано",
        "withdrawn":"Отозван","uncertain":"Проверить отправку","conflict":"Конфликт"
    }.get(item.get("issue"),"Опись")
    details=[f"№ {item['revision']}",status]
    if item.get("changed") or item.get("plan_changed"):
        details.append("Смена оснований")
    if item.get("attempts"):
        details.append(f"Отправок {len(item['attempts'])}")
    if item.get("reviews"):
        details.append(f"Рассмотрено {len(item['reviews'])}")
    if any(v.get("breach") for v in item.get("measures",{}).values()):
        details.append("Нарушен порог")
    return " · ".join(details)


def read(ws,project,*,at=None,compare=None,plan=None,other=None):
    now=datetime.now(timezone.utc)
    end=min(instant(at),now) if at else now
    with connection(ws.db_path(project),readonly=True) as db:
        db.execute("begin")
        stream=events(db)
        ticks=Counter(t for t,_,_,_ in stream if t<=now)
        kinds=defaultdict(set)
        for t,kind,_,_ in stream:
            if t<=now:
                kinds[t].add(kind)
        state=cut(stream,end)
        plans=summary(db,state)
        pid=plan or (plans[0]["id"] if plans else None)
        if pid and pid not in state["plan"]:
            if plan and plan not in {k for _,kind,k,_ in stream if kind=="plan"}:
                raise ValueError("План не найден")
            pid=None
        selection=state["plan"].get(pid)
        if compare:
            start=instant(compare)
            if start>end:
                raise ValueError("Начало сравнения позже выбранного момента")
        else:
            times=[t for t,kind,k,v in stream if t<=end and kind=="plan" and k==pid and v!=selection]
            start=max(times,default=min(ticks,default=end))
            if start>end:
                start=end
        prev=cut(stream,start)
        origin=other or pid
        b=state if other else prev
        if other and (not pid or other not in state["plan"]):
            raise ValueError("Второй план отсутствует в срезе")
        if other and other!=pid:
            objects={p["id"]:p["object"] for p in plans}
            if not objects[pid] or objects[pid]!=objects[other]:
                raise ValueError("Для сравнения выберите планы одного объекта")
        left_rev=b["plan"].get(origin)
        result=matrix(snapshot(db,pid,selection),snapshot(db,origin,left_rev))
        changes=[]
        for kind in ("plan","decision","file","document","package","transfer","model","check","link","profile","run","expected","verification"):
            first,last=prev[kind],state[kind]
            for k,v in last.items():
                if first.get(k)==v:
                    continue
                label=next((p["name"] for p in plans if p["id"]==k),str(k)) if kind in ("plan","decision") else (
                    v.get("name") or v.get("title") or v.get("section") or str(k))
                def mark(x):
                    if not x or kind=="plan":
                        return x
                    if kind=="verification":
                        status={"import":"На рассмотрении","confirm":"Подтверждена","reject":"Отклонена"}[x["action"]]
                        return status+(" · совпадает" if x["receipt"]["verified"] else " · ошибка")
                    if kind=="expected":
                        return x["due"]+" · "+dict(overdue="Просрочено",waiting="Ожидается",passed="Пройдено",
                              failed="Отклонения",stale="Повторить")[x["status"]]
                    if kind=="profile":
                        return x["revision"]
                    if kind=="run":
                        return f"№ {x['id']} · "+("перепроверить" if x["stale"] else
                              "пройдено" if x["passed"] else "отклонения")
                    if kind=="link":
                        return f"№ {x['revision']}" + (" · проверить" if x.get("reasons") else "")
                    return {"decision":x.get("protocol"),"file":x.get("version"),"document":(x.get("sha256") or "")[:10],
                        "package":package_mark(x) if kind=="package" else None,
                        "transfer":x.get("action"),"check":x.get("id"),"model":x.get("format")}.get(kind)
                changes.append(dict(kind=kind,title=label,before=mark(first.get(k)),after=mark(v)))
        versions={}
        for t,kind,k,v in stream:
            if t>end:
                break
            if kind=="file":
                versions[v["doc_id"],v["sha256"]]=v["version"]
        for key,m in state["model"].items():
            m["version"]=versions.get((m["doc_id"],m["sha256"]))
            m["check"]=state["check"].get(key)
            m["history"]=[{k:v for k,v in c.items() if k!="examples"}
                          for c in reversed(state["check_history"].get(key,[]))]
        for key,item in list(state["expected"].items()):
            state["expected"][key]=dict(item,history=list(reversed(state["expected_history"][key])))
        for key,package in state["package"].items():
            package["verifications"]=list(reversed(state["verification_history"].get(key,[])))
        for key,profile in list(state["profile"].items()):
            state["profile"][key]=dict(profile,history=list(reversed(state["profile_history"][key])),
                runs=[run for (pid,_),run in state["run"].items() if pid==key],
                journal=sorted((r for (pid,_),history in state["run_history"].items() if pid==key
                                for r in history),key=lambda v:v["id"],reverse=True))
        for key,item in state["link"].items():
            item["history"]=list(reversed(state["link_history"][key]))
        editions=[dict(version=v["version"],name=v["name"],source=v["source"]) for t,kind,k,v in
                  reversed(stream) if kind=="file" and t<=end]
        def values(kind):
            return sorted(state[kind].values(),key=lambda d:d["at"],reverse=True)
        log=[]
        for t,kind,k,v in reversed(stream):
            if t>end:
                continue
            if len(log)>=150:
                break
            log.append(dict(at=iso(t),kind=kind,title=event_label(kind,k,v,state,plans)))
        return dict(project=project,at=iso(end),compare=iso(start),today=iso(now)[:10],
            last_event=log[0]["title"] if log else None,index=sum(t<=end for t in ticks)-1,log=log,
            ticks=[dict(at=iso(t),count=ticks[t],kinds=sorted(kinds[t])) for t in sorted(ticks)],plans=plans,plan=pid,
            revision=selection,origin=origin,base_revision=left_rev,changes=changes,models=values("model"),
            indicators=dict(before=indicators(prev),after=indicators(state)),
            expected=values("expected"),profiles=values("profile"),links=values("link"),editions=editions,packages=values("package"),files=values("file"),documents=values("document"),transfers=values("transfer"),**result)
