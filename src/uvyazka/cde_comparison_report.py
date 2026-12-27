"""Printable offline copy of the metadata comparison, no active content."""
from html import escape
from datetime import datetime
import json

from .cde_models import compare

def render(ws,project,source_id,version,previous=None,match="native"):
    data=compare(ws,project,source_id,version,previous,match,limit=500)
    from .cde_cad_plot import render as plot
    def esc(v):
        return escape(str(v))
    def val(v):
        if v is None:
            return "Нет поля"
        try:
            s=json.loads(v)
        except ValueError:
            return esc(v)+"…"
        if isinstance(s,str):
            return esc(s) or "Пустая строка"
        return esc(v)
    def source(meta):
        return f'<strong>{esc(meta["path"])}</strong> · СОД № {meta["version"]}<details><summary>Контрольная сумма</summary><small>SHA-256 {esc(meta["sha256"])}</small></details>'
    names={"same":"Без изменений","changed":"Изменились","removed":"Только в прежней","added":"Только в новой"}
    ids={"handle":"CAD Handle","global_id":"IFC GlobalId","unique_id":"Revit UniqueId","native_guid":"Navisworks GUID","tag":"IFC Tag"}
    labels={"startPoint":"Начало","endPoint":"Конец","start":"Начало","end":"Конец","name":"Имя","layer":"Слой","radius":"Радиус"}
    summary="".join(f'<div>{title}<b>{data["counts"][key]}</b></div>' for key,title in names.items())
    units=[{"mm":"мм","cm":"см","m":"м","km":"км"}.get(u,"не заданы") for u in data["units"]]
    note=("INSUNITS · "+" → ".join(units)+". Поля «Было» и «Стало» содержат исходные числа. Δ рассчитана по единицам вставки. Перед оценкой смещения проверьте единицы координат и систему отсчёта по проекту."
          if data["identifier"]=="handle" else "Значения приведены в единицах исходных снимков.")
    delta_header="Δ по INSUNITS, мм" if data["identifier"]=="handle" else "Δ"
    details=[]
    for row in data["examples"]:
        pair=f'<b>{esc(row["identity"])}</b><small>{esc(row["label"])}</small>'
        fields=row.get("fields")
        if not fields:
            details.append(f'<tr><td>{pair}</td><td colspan="4">{names[row["state"]]}</td></tr>')
            continue
        for n,f in enumerate(fields):
            path=" / ".join(labels.get(k,k) for k in f["path"] if k!="properties")
            delta=" / ".join(f.get("delta_mm") or ["—"])
            before,after=val(f["before"]),val(f["after"])
            if m:=f.get("measurement"):
                before+=" "+esc(m["before_unit"])
                after+=" "+esc(m["after_unit"])
                delta=m["label"]
                path=path.replace("measures / ","Величины / ",1)
            details.append(f'<tr><td>{pair if not n else ""}</td><td>{esc(path)}</td><td>{before}</td><td>{after}</td><td>{esc(delta)}</td></tr>')
    total=sum(data["counts"].values())-data["counts"]["same"]
    style="""*{box-sizing:border-box}body{max-width:1070px;margin:32px auto;padding:0 22px 40px;color:#15323a;font:15px/1.5 Segoe UI,Arial,sans-serif}
    header{color:#006d62;border-bottom:2px solid;padding:8px 0;font-weight:600}h1{font-size:28px;line-height:1.2}
    section{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:22px 0}
    section div{background:#edf5f4;border-radius:8px;padding:12px}section b{display:block;color:#07695e;font-size:26px}
    small{display:block;color:#506970;overflow-wrap:anywhere}table{width:100%;border-collapse:collapse;font-size:14px;table-layout:fixed;font-variant-numeric:tabular-nums}
    th,td{padding:9px 5px;text-align:left;overflow-wrap:anywhere;vertical-align:top;border-bottom:1px solid #d6e0e0}
    th{background:#eff4f5}tr{break-inside:avoid}td:last-child{color:#006d62;font-weight:600}
    @media(max-width:620px){section{grid-template-columns:1fr 1fr}body{padding:0 8px}table{font-size:12px}}
    @media print{body{margin:0;padding:0;font-size:11pt}table{font-size:9pt}}"""
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Сравнение редакций · {esc(data["format"])}</title><style>{style}</style></head><body>
    <header>Увязка · СОД　/　{datetime.now():%d.%m.%Y}</header><h1>Сравнение редакций · {esc(data["format"])}</h1>
    <p>Было · {source(data["sources"][0])}</p><p>Стало · {source(data["sources"][1])}</p>
    <section>{summary}</section>
    {plot(ws,project,data)}
    <p>Сопоставление по {ids[data["identifier"]]}. Без однозначного ID · {data["unmatched_before"]} / {data["unmatched_after"]}.
    Сравнивались прочитанные записи элементов. Совпадение ID не гарантирует идентичности объекта. Геометрия и соответствие проекту требуют отдельной проверки.</p>
    <p>{note}</p><h2>Различия · {len(data["examples"])} из {total}</h2>
    <table><thead><tr><th>Элемент</th><th>Поле</th><th>Было</th><th>Стало</th><th>{delta_header}</th></tr></thead><tbody>{"".join(details)}</tbody></table>
    <p>В отчёт включены до 500 различающихся записей и первые пять полей каждой записи. Длинные значения сокращены. Прочерк означает отсутствие расчёта.</p></body></html>"""
