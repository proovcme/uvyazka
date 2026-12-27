"""Link a returned document to its replacement. Publication and approval remain separate."""
from .review_work import text


def prepare(db,key,data,request,package):
    from .cde_packages import listing
    if not isinstance(request,dict) or type(request.get("package"))!=int:
        raise ValueError("Укажите комплект с возвратом")
    parent=next((p for p in listing(db,{key}) if p["id"]==request["package"]),None)
    if not parent or parent["state"]!="published" or parent["id"]>=package:
        raise ValueError("Укажите ранее опубликованный комплект")
    if parent["recipient"]!=data["recipient"]:
        raise ValueError("Повторная выдача предназначена исходному получателю")
    basis=text(request.get("basis"),"основание повторной выдачи",500).strip()
    links=request.get("links")
    if not isinstance(links,list) or not links:
        raise ValueError("Выберите хотя бы один возврат")
    old={l["code"]:l for l in parent["lines"] if l.get("review",{}).get("status")=="returned"}
    new={l["code"]:l for l in data["lines"]}
    bound=[]
    for link in links:
        if not isinstance(link,dict) or any(not isinstance(link.get(k),str) for k in ("before","after")):
            raise ValueError("Проверьте обозначения")
        a=old.pop(link["before"],None)
        b=new.pop(link["after"],None)
        if not a or not b or type(link.get("event"))!=int or a["review"]["event"]!=link["event"]:
            raise ValueError("Возврат изменён, недоступен или указан дважды")
        if a.get("successor"):
            raise ValueError("Исправление уже включено в другой выпуск")
        if not b.get("sha256") or b["sha256"]==a["sha256"] or b["version"]<=a["version"]:
            raise ValueError("Нужна новая редакция с изменённым содержимым · "+a["code"])
        if a["code"]!=b["code"] and link.get("confirm") is not True:
            raise ValueError("Подтвердите смену обозначения · "+a["code"])
        if a["code"].casefold()!=b["code"].casefold() and (
            any(l["code"].casefold()==b["code"].casefold() for l in parent["lines"]) or
            any(l["code"].casefold()==a["code"].casefold() for l in data["lines"])):
            raise ValueError("При смене обозначения возникает неоднозначность")
        bound.append(dict(before=a["code"],after=b["code"],event=link["event"],reason=a["review"]["reason"],
                          version=a["version"],sha256=a["sha256"],replacement=b["version"],confirm=a["code"]!=b["code"]))
    return dict(package=parent["id"],revision=parent["revision"],issue=parent["issue"],basis=basis,links=bound)


def annotate(packs):
    index={p["id"]:p for p in packs}
    for child in packs:
        origin=child.get("reissue")
        if not origin or not child["issue"] or child["state"]=="withdrawn":
            continue
        parent=index.get(origin["package"])
        if not parent:
            continue
        before={l["code"]:l for l in parent["lines"]}
        after={l["code"]:l for l in child["lines"]}
        for link in origin["links"]:
            target=after[link["after"]]
            before[link["before"]]["successor"]=dict(package=child["id"],code=target["code"],
                version=target["version"],state=child["state"],decision=target.get("review",{}).get("status"))
