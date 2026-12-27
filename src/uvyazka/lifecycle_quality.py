"""Numeric controls, delivery requirements and project-specific risk assessments."""
from collections import defaultdict
from decimal import Decimal
import re

from .units import UNIT_REVISION, convert_value, number_text, resolve_unit

KINDS = dict(limit="Проверяемый показатель", reading="Результат измерения",
             exchange_rule="Требование к составу данных", risk_scale="Шкала риска", risk_case="Риск варианта")
LEVELS = ("low","medium","high")
OPTIONS = {k:LEVELS for k in ("likelihood","impact","residual_likelihood","residual_impact")}
FIELDS = {
    "limit":{"parameter","condition","unit","minimum","maximum","method","proof_type","role"},
    "reading":{"measured","unit","event_on","proof_type"},
    "exchange_rule":{"target_kind","min_count","required_fields"},
    "risk_scale":{f"{axis}_{level}" for axis in ("chance","effect") for level in LEVELS},
    "risk_case":{"variant","event","consequence","uncertainty","method","likelihood","impact",
                 "response","indicator","finish","residual_likelihood","residual_impact","assessment"},
}
LABELS = dict(parameter="Показатель",condition="Условия сравнения",minimum="Не менее",maximum="Не более",
              measured="Значение",proof_type="Вид доказательного документа",target_kind="Вид записей",
              min_count="Минимум записей",required_fields="Необходимые поля",variant="Вариант решения",
              event="Событие",consequence="Последствия",uncertainty="Неопределённость",
              likelihood="Вероятность",impact="Тяжесть последствий",response="Мероприятие",
              indicator="Как проверить результат",residual_likelihood="Остаточная вероятность",
              residual_impact="Остаточная тяжесть",chance_low="Низкая вероятность",chance_medium="Средняя вероятность",
              chance_high="Высокая вероятность",effect_low="Малые последствия",effect_medium="Средние последствия",
              effect_high="Тяжёлые последствия")
REQUIRED = dict(limit=["parameter","condition","unit","role"],reading=["unit","event_on"],
                exchange_rule=["target_kind","min_count","required_fields"],risk_scale=sorted(FIELDS["risk_scale"]),
                risk_case=["variant","event","consequence","likelihood","impact"])
HINTS = dict(limit="Отметьте требование и один предмет проверки. Границы включаются. Укажите метод и ожидаемый документ.",
             reading="Выберите показатели одного предмета и режима. Привяжите документ измерения с адресом результата.",
             exchange_rule="Правило проверяет все записи выбранного вида в этой версии плана. Укажите основание в документе.",
             risk_scale="Опишите три уровня по каждой оси именно для этого проекта. Привяжите источник шкалы.",
             risk_case="Отметьте шкалу и исходные записи варианта. Срок окончания относится к мероприятию. Оценка задаётся автором.")


def norm(value):
    return " ".join(value.casefold().split())


def validate_card(row, kinds, fields, common):
    kind = row["kind"]
    if kind not in KINDS:
        return
    for key in REQUIRED[kind]:
        if not row.get(key):
            raise ValueError("Заполните поле «"+LABELS.get(key,{"unit":"Единица","role":"Вид проверки","event_on":"Дата"}.get(key,key))+"»")
    for key in ("measured","minimum","maximum"):
        if key in row and not re.fullmatch(r"-?[0-9]{1,14}(?:\.[0-9]{1,9})?",row[key]):
            raise ValueError("Используйте десятичную запись с точкой")
    if kind=="limit":
        if not ("minimum" in row or "maximum" in row):
            raise ValueError("Укажите хотя бы одну границу")
        if "minimum" in row and "maximum" in row and Decimal(row["minimum"])>Decimal(row["maximum"]):
            raise ValueError("Нижняя граница выше верхней")
    if kind=="exchange_rule":
        target = row["target_kind"]
        if target not in kinds or target=="exchange_rule" or not re.fullmatch("[1-9][0-9]{0,2}",row["min_count"]):
            raise ValueError("Выберите вид данных и положительное число записей")
        required = row["required_fields"].split(",")
        if len(set(required))!=len(required) or set(required)-(fields.get(target,set())|common-{"kind","id"}):
            raise ValueError("Проверьте обязательные поля выбранного вида")
    if kind=="risk_scale":
        for axis in ("chance","effect"):
            if len({norm(row[axis+"_"+v]) for v in LEVELS})!=3:
                raise ValueError("Опишите различия между тремя уровнями шкалы")


def analyse_quality(rows,parents,stale,flag):
    limits, readings, scales, rules = {}, defaultdict(list), {}, {}
    risk_ids = []
    subjects_allowed = {"delivery","equipment","spec_item","work","design","serial_item","installation","catalog_item"}
    def refs(uid, kinds):
        return [r for r in parents[uid] if rows[r]["kind"] in kinds]

    def one(uid,kinds,what):
        links = refs(uid,kinds)
        if len(links)!=1:
            raise ValueError(rows[uid]["title"]+" · выберите "+what)
        return links[0]

    for uid,r in rows.items():
        kind = r["kind"]
        if kind not in KINDS:
            continue
        if not r.get("document"):
            flag(uid,"Указать документ и адрес основания")
        if kind=="limit":
            req = one(uid,{"requirement"},"одно требование")
            subject = one(uid,subjects_allowed,"один предмет проверки")
            limits[uid] = dict(requirement=req,subject=subject,readings=[],conflicts=[])
            if not (r.get("method") and r.get("proof_type")):
                flag(uid,"Уточнить способ проверки и вид доказательного документа")
        elif kind=="reading":
            targets = refs(uid,{"limit"})
            if not targets:
                raise ValueError("Свяжите результат с проверяемым показателем")
            subjects = {(one(k,subjects_allowed,"один предмет проверки"),
                         norm(rows[k]["parameter"]),norm(rows[k]["condition"])) for k in targets}
            if len(subjects)!=1:
                raise ValueError("Общий результат требует одного предмета, показателя и условий")
            for k in targets:
                readings[k].append(uid)
        elif kind=="exchange_rule":
            target = r["target_kind"]
            ids = [k for k,v in rows.items() if v["kind"]==target]
            missing = {k:[name for name in r["required_fields"].split(",")
                          if rows[k].get(name) in (None,"",[])] for k in ids}
            gaps = {k:v for k,v in missing.items() if v}
            outdated = [k for k in ids if k in stale]
            rules[uid] = dict(count=len(ids),missing=gaps,outdated=outdated)
            if len(ids)<int(r["min_count"]):
                flag(uid,"Недостаточно записей · "+str(len(ids))+" из "+r["min_count"])
            if gaps or outdated:
                flag(uid,f"Неполных записей · {len(gaps)}, требуют перепроверки · {len(outdated)}")
        elif kind=="risk_scale":
            scales[uid] = []
        elif kind=="risk_case":
            risk_ids.append(uid)
    if not (limits or scales or risk_ids or rules):
        return None

    groups = defaultdict(list)
    for uid,entry in limits.items():
        r = rows[uid]
        group = (entry["subject"],norm(r["parameter"]),norm(r["condition"]))
        groups[group].append(uid)
        lo = Decimal(r["minimum"]) if "minimum" in r else None
        hi = Decimal(r["maximum"]) if "maximum" in r else None
        if not resolve_unit(r["unit"]):
            flag(uid,"Единица показателя отсутствует в справочнике")
        if not readings[uid]:
            flag(uid,"Нет результата измерения")
        for key in readings[uid]:
            obs = rows[key]
            result = dict(id=key,value=None,recheck=key in stale or not obs.get("document") or not r.get("document"))
            entry["readings"].append(result)
            if not r.get("proof_type") or norm(obs.get("proof_type",""))!=norm(r["proof_type"]):
                flag(key,"Уточнить вид доказательного документа")
                result["proof_mismatch"] = result["recheck"] = True
            if "measured" not in obs:
                flag(key,"Значение не установлено")
                result["state"] = "missing"
            else:
                try:
                    value = convert_value(obs["measured"],obs["unit"],r["unit"])
                except ValueError:
                    flag(key,"Единицы несопоставимы или неизвестны")
                    result["state"] = "units"
                    continue
                result["value"] = number_text(value)
                if (lo is not None and value<lo) or (hi is not None and value>hi):
                    flag(key,"За границами требования · "+result["value"]+" "+r["unit"])
                    result["state"] = "outside"
                else:
                    result["state"] = "inside"
    for keys in groups.values():
        for i,uid in enumerate(keys):
            a = rows[uid]
            for other in keys[i+1:]:
                b = rows[other]
                try:
                    if not resolve_unit(a["unit"]) or not resolve_unit(b["unit"]) or resolve_unit(a["unit"])[0]!=resolve_unit(b["unit"])[0]:
                        raise ValueError
                    conflict = any("minimum" in x and "maximum" in y and
                                   convert_value(x["minimum"],x["unit"],y["unit"])>Decimal(y["maximum"])
                                   for x,y in ((a,b),(b,a)))
                except ValueError:
                    for k in (uid,other):
                        flag(k,"Уточнить размерность одноимённых показателей")
                    continue
                if conflict:
                    for k,peer in ((uid,other),(other,uid)):
                        if not limits[k]["conflicts"]:
                            flag(k,"Нет общей допустимой области для требований к показателю")
                        limits[k]["conflicts"].append(peer)

    for uid in risk_ids:
        scale = one(uid,{"risk_scale"},"одну шкалу проекта")
        r = rows[uid]
        gaps = [k for k in ("method","uncertainty","response","indicator","finish","residual_likelihood",
                            "residual_impact","assessment") if not r.get(k)]
        if len(parents[uid])<2:
            flag(uid,"Связать вариант с исходными сведениями")
        if gaps:
            flag(uid,"Дополнить план обработки и оценку остаточного риска")
        scales[scale].append(dict(id=uid,missing=gaps,recheck=uid in stale or not r.get("document")
                                  or not rows[scale].get("document")))
    return dict(limits=limits,unit_revision=UNIT_REVISION,exchange=rules,risks=scales)
