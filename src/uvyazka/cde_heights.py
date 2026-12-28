"""Height controls are independent of planar registration and never infer a datum."""
from collections import defaultdict, Counter

from .cde_coordinates import MM
from .review_work import text


def resolve(rows,layers,choices):
    if not isinstance(choices,dict):
        raise ValueError("Проверьте выбор вставок")
    requests=[]
    paths=[]
    for layer in layers:
        lookup=defaultdict(list)
        for e in layer["entities"]:
            if e.get("blocks"):
                lookup[e["id"].split("/")[-1]].append(e)
        paths.append(lookup)
    total=0
    for row in rows:
        for i,h in enumerate(row["handles"]):
            matches=paths[i].get(h)
            if not matches:
                continue
            key=f"{row['line']}-{i}"
            total+=len(matches)
            if total>10000:
                raise ValueError("Уточните полные пути вставок в CSV")
            if key not in choices:
                requests.append(dict(key=key,line=row["line"],side=i,id=row["id"],
                    options=[dict(path=e["id"],xy=e["points"][0],z=e["z"],blocks=e["blocks"],
                                  arrays=e.get("arrays",[])) for e in matches]))
            else:
                if choices[key] not in {e["id"] for e in matches}:
                    raise ValueError("Выбранная вставка недоступна")
                row.setdefault("original_handles",list(row["handles"]))
                row["handles"][i]=choices[key]
    return requests


def control(rows,reg,layers,unit,settings):
    from .cde_survey import number
    if not isinstance(settings,dict) or settings.get("confirmed") is not True:
        raise ValueError("Подтвердите смысл Z и исходные реперы")
    datum=text(settings.get("datum"),"система высот",180).strip()
    marks=[text(settings.get(k),"репер",160).strip() for k in ("benchmark","before","after")]
    default=number(settings.get("limit"),optional=True,limit=True)
    systems=[s["heights"].strip().casefold() for s in reg["sources"]]+[datum.casefold()]
    def unknown(label):
        return label.casefold() in ("нет","—","-","?","не задана","не задан","не указан","неизвестна","неизвестен",
                                    "неизвестно","не установлена","не подтверждена","нет подтверждения")
    if len(set(systems))!=1 or unknown(datum):
        raise ValueError("Нужна единая подтверждённая система высот у каталога и двух редакций")
    if len({s.casefold() for s in marks})!=1 or any(unknown(s) for s in marks):
        raise ValueError("Разные реперы. Приведите отметки к единому реперу")
    points=[{e["id"]:e.get("z") for e in l["entities"] if e["kind"]=="POINT"} for l in layers]
    for r in rows:
        limit=number(r.pop("height_limit",None),optional=True,limit=True)
        if limit is None:
            limit=default
        target=r.get("height")
        if target is not None:
            target*=MM[unit]
        pair=[]
        for i,h in enumerate(r["handles"]):
            z=points[i].get(h)
            pair.append(None if z is None else z*MM[reg["sources"][i]["unit"]])
        delta=[None if z is None or target is None else z-target for z in pair]
        status="invalid" if r["status"]=="invalid" else "missing" if None in delta else (
            "unknown" if limit is None else "exceeded" if abs(delta[1])>limit else "within")
        r["vertical"]=dict(target=target,z=pair,delta=delta,limit=limit,status=status)
    return dict(datum=datum,benchmark=marks[0],before=marks[1],after=marks[2],limit=default,
                counts=dict(Counter(r["vertical"]["status"] for r in rows)))
