"""Validate complete replacement against the prior issues of one designation."""
from .review_work import text


def prepare(db,key,data,request,package,*,check=False):
    from .cde_packages import listing
    if not isinstance(request,dict) or type(request.get("package"))!=int or not data.get("series"):
        raise ValueError("Укажите шифр и исходный комплект")
    basis=text(request.get("basis"),"основание перевыпуска",500).strip()
    packs=listing(db,{key})
    parent=next((p for p in packs if p["id"]==request["package"]),None)
    if not parent or parent["state"]!="published" or parent["id"]>=package or parent["recipient"]!=data["recipient"]:
        raise ValueError("Для перевыпуска выберите опубликованный комплект того же получателя")
    code=data["series"].casefold()
    if parent.get("series") and parent["series"].casefold()!=code:
        raise ValueError("Шифр не совпадает с исходной описью")
    candidates=[]
    for p in packs:
        if p["id"]==package or p["recipient"]!=data["recipient"]:
            continue
        if p!=parent and (p.get("series") or "").casefold()!=code:
            continue
        if p["state"] in ("sending","uncertain"):
            raise ValueError("Завершите запись другого выпуска этого шифра")
        if p["state"]=="published":
            candidates.append(p)
    candidates.sort(key=lambda p:(p["published_at"],p["issue"]))
    required={}
    prior={}
    for p in candidates:
        for link in p.get("reissue",{}).get("links",[]):
            required.pop(link["before"].casefold(),None)
        for l in p["lines"]:
            required[l["code"].casefold()]=l
        prior[p["id"]]=p["issue"]
        for old in p.get("full",{}).get("previous",[]):
            prior[old["package"]]=old["issue"]
    actual={l["code"].casefold():l for l in data["lines"]}
    missing=[l["code"] for k,l in required.items() if k not in actual or
             (l["kind"]!="reference" and (not actual[k].get("version") or actual[k]["kind"]=="reference"))]
    if missing:
        raise ValueError("В полном комплекте не хватает позиций · "+", ".join(missing))
    for k,l in required.items():
        new=actual[k]
        if l.get("version") and new["version"]<l["version"]:
            raise ValueError("Нельзя вернуть более раннюю редакцию · "+l["code"])
    previous=[dict(package=k,issue=v) for k,v in sorted(prior.items())]
    if check and request["previous"]!=previous:
        raise ValueError("Появилась другая выдача. Пересоберите полный комплект")
    return dict(package=parent["id"],basis=basis,previous=previous,
                retained=sum(l.get("sha256")==actual[k].get("sha256") for k,l in required.items()),
                required=len(required))
