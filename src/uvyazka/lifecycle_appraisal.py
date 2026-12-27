"""Local engineering alternatives. No ranking or automatic selection."""
from collections import defaultdict
from decimal import Decimal
import re

from .units import UNIT_REVISION, convert_value, number_text


KINDS = dict(master_item="Справочная позиция", energy_option="Вариант насосной",
             option_comparison="Сравнение вариантов", lesson_use="Применимость опыта",
             document_event="Событие документа")
FIELDS = {
    "master_item": {"dictionary", "item_code", "selected_source", "resolution"},
    "energy_option": {"energy", "energy_unit", "output_volume", "volume_unit", "head_m",
                      "start", "finish", "mode", "model", "estimate_type", "assumption", "calculation_id"},
    "option_comparison": {"base_source", "scope"},
    "lesson_use": {"context", "application", "assessment", "event_on"},
    "document_event": {"designation", "edition", "event_on", "action_type", "agent", "process"},
}
LABELS = dict(dictionary="Справочник и редакция", item_code="Код позиции", selected_source="Выбранный источник марки",
              resolution="Причина выбора", energy="Расход энергии", energy_unit="Единица энергии",
              output_volume="Объём перекачанной воды", volume_unit="Единица объёма", head_m="Напор, м",
              start="Начало периода", finish="Конец периода", mode="Режим работы", estimate_type="Вид оценки",
              assumption="Исходное допущение", model="Марка по расчёту", calculation_id="Номер расчётного дела в проекте",
              base_source="Базовый вариант", scope="Границы сравнения", context="Условия нового применения",
              application="Вывод о применимости", assessment="Обоснование вывода", event_on="Дата события",
              designation="Обозначение документа", edition="Редакция документа", action_type="Действие",
              agent="Участник по документу", process="Процесс")
OPTIONS = dict(application=("use_lesson", "adapt_lesson", "reject_lesson", "undecided"),
               estimate_type=("forecast", "design_value", "measured_value"),
               action_type=("registered", "sent", "received", "archived"))
REQUIRED = dict(master_item=["dictionary", "item_code"],
                energy_option=["mode", "estimate_type", "start", "finish"],
                option_comparison=["base_source", "scope"],
                lesson_use=["context", "event_on", "application"],
                document_event=["designation", "edition", "event_on", "action_type", "process", "agent"])
HINTS = dict(master_item="Отметьте источники марки. При расхождении укажите выбранный источник, причину и проверяющего.",
             energy_option="Свяжите с требованием и справочной позицией. Приложите исходный расчёт. Вводите итоги за период.",
             option_comparison="Отметьте варианты одной задачи. Базовый вариант добавится к основаниям автоматически.",
             lesson_use="Выберите карточку опыта и предмет применения. Опишите отличия, вывод и кто его проверил.",
             document_event="Выберите запись с исходным документом. Для ответа привяжите предыдущее событие той же редакции. В поле документа укажите подтверждение действия.")
PRODUCTS = {"spec_item", "equipment", "catalog_item", "serial_item", "delivery"}


def validate_card(row):
    kind = row["kind"]
    if kind not in KINDS:
        return
    for name in REQUIRED[kind]:
        if not row.get(name):
            raise ValueError("Заполните поле «" + LABELS[name] + "»")
    for name in ("energy", "output_volume", "head_m"):
        if name in row and not re.fullmatch(r"[0-9]{1,14}(?:\.[0-9]{1,9})?", row[name]):
            raise ValueError("Нужно неотрицательное число с десятичной точкой")
    for name in ("base_source", "selected_source"):
        if name in row and row[name] not in row.get("depends", []):
            raise ValueError("Добавьте выбранный источник в основания")


def norm(value):
    return " ".join(value.casefold().split())


def analyse_appraisal(rows, parents, order, stale, flag):
    ids = [k for k in order if rows[k]["kind"] in KINDS]
    if not ids:
        return None
    masters, options, comparisons, uses, events = {}, {}, {}, {}, {}
    codes, editions = defaultdict(list), defaultdict(list)
    problems = set(stale)
    intensities, subjects = {}, {}

    def issue(uid, message):
        problems.add(uid)
        flag(uid, message)

    def related(uid, kinds):
        return [k for k in parents[uid] if rows[k]["kind"] in kinds]

    def one(uid, kinds, label):
        keys = related(uid, kinds)
        if len(keys) != 1:
            raise ValueError(rows[uid]["title"] + " · выберите " + label)
        return keys[0]

    for uid in ids:
        r = rows[uid]
        if not r.get("owner"):
            problems.add(uid)
        if not r.get("document"):
            issue(uid, "Укажите документ и адрес основания")
        if r["kind"] == "master_item":
            codes[norm(r["dictionary"]), norm(r["item_code"])].append(uid)
        if r["kind"] == "document_event":
            targets = [k for k in parents[uid] if rows[k]["kind"] != "document_event"]
            if len(targets) != 1:
                raise ValueError("Для события выберите одну исходную запись документа")
            k = subjects[uid] = targets[0]
            doc = rows[k].get("document")
            if not doc:
                raise ValueError("У исходной записи нет документа")
            editions[norm(r["designation"]), norm(r["edition"])].append((uid, doc["sha256"]))

    for keys in codes.values():
        if len(keys) > 1:
            for uid in keys:
                issue(uid, "Повтор кода в одной редакции справочника")
    for group in editions.values():
        if len({sha for _, sha in group}) > 1:
            for uid, _ in group:
                issue(uid, "Разное содержимое при одном обозначении и редакции")

    for uid in ids:
        r = rows[uid]
        kind = r["kind"]
        if kind == "master_item":
            sources = related(uid, PRODUCTS)
            if not sources:
                raise ValueError("Выберите источники марки оборудования")
            selected = r.get("selected_source")
            if selected and selected not in sources:
                raise ValueError("Выберите источник марки из связанных позиций")
            models = {k: rows[k].get("model") for k in sources}
            conflict = len({v.strip() for v in models.values() if v}) > 1
            if any(not v or not rows[k].get("document") for k, v in models.items()):
                issue(uid, "Уточнить марку и документ каждого источника")
            if conflict and not selected:
                issue(uid, "Разные марки · нужен обоснованный выбор")
            if selected and not (r.get("reviewer") and r.get("resolution") and models[selected]):
                issue(uid, "Уточнить выбранную марку, проверяющего и причину выбора")
            masters[uid] = dict(models=models, conflict=conflict, selected=selected,
                                recheck=uid in problems)
        elif kind == "energy_option":
            master = one(uid, {"master_item"}, "одну справочную позицию")
            req = one(uid, {"requirement"}, "одно требование")
            if master in problems or not rows[req].get("document"):
                issue(uid, "Перепроверить позицию и документ требования")
            source = masters[master]
            models = source["models"]
            matching = ([models[source["selected"]]] if source["selected"] else list(models.values()))
            if not r.get("model") or any(not v or v.strip() != r["model"].strip() for v in matching):
                issue(uid, "Сверить марку в расчёте со справочной позицией")
            if not r.get("assumption") or "head_m" not in r:
                issue(uid, "Уточнить напор и допущения расчёта")
            value = None
            try:
                energy = convert_value(r["energy"], r["energy_unit"], "кВт·ч")
                volume = convert_value(r["output_volume"], r["volume_unit"], "м3")
                if volume == 0:
                    issue(uid, "Нулевой объём · удельный расход не определён")
                else:
                    value = energy / volume
            except KeyError:
                issue(uid, "Не хватает расхода энергии, объёма или единицы")
            except ValueError:
                issue(uid, "Проверьте размерности энергии и объёма")
            intensities[uid] = value
            options[uid] = dict(master=master, requirement=req, recheck=uid in problems,
                                kwh_per_m3=number_text(value) if value is not None else None)
        elif kind == "option_comparison":
            base = r["base_source"]
            keys = related(uid, {"energy_option"})
            if base not in keys or len(keys) < 2:
                raise ValueError("Для сравнения выберите базовый и ещё хотя бы один вариант")
            entries = []
            baseline = rows[base]
            for k in keys:
                if k == base:
                    continue
                other = rows[k]
                blockers = []
                if options[k]["requirement"] != options[base]["requirement"]:
                    blockers.append("Разные требования")
                if (other["start"], other["finish"]) != (baseline["start"], baseline["finish"]):
                    blockers.append("Разные периоды")
                if norm(other["mode"]) != norm(baseline["mode"]):
                    blockers.append("Разные режимы")
                if norm(other.get("assumption","")) != norm(baseline.get("assumption","")):
                    blockers.append("Сверить отличающиеся допущения")
                if other["estimate_type"] != baseline["estimate_type"]:
                    blockers.append("Разные виды оценки")
                if "head_m" in other and "head_m" in baseline and Decimal(other["head_m"]) != Decimal(baseline["head_m"]):
                    blockers.append("Разный напор")
                if any(key in problems for key in (k, base, uid)):
                    blockers.append("Перепроверить основания")
                if intensities[base] == 0:
                    blockers.append("Нулевой базовый расход")
                delta = None if blockers else number_text(100 * (intensities[k] / intensities[base] - 1))
                entries.append(dict(option=k, change_percent=delta, blockers=blockers))
            comparisons[uid] = dict(base=base, entries=entries)
            if any(item["blockers"] for item in entries):
                issue(uid, "Есть варианты без сопоставимого удельного расхода")
        elif kind == "lesson_use":
            lesson = one(uid, {"lesson"}, "одну карточку опыта")
            target = one(uid, PRODUCTS | {"work", "design", "energy_option", "master_item", "option_comparison"},
                         "один предмет применения")
            if not (rows[lesson].get("context") and rows[lesson].get("document")):
                issue(uid, "Уточнить исходные условия и источник опыта")
            if not r.get("assessment") or not r.get("reviewer") or r["application"] == "undecided":
                issue(uid, "Нужны вывод о применимости, обоснование и проверяющий")
            if target in problems:
                issue(uid, "Перепроверить условия нового применения")
            uses[uid] = dict(lesson=lesson, target=target, recheck=uid in problems)
        elif kind == "document_event":
            subject = subjects[uid]
            previous = related(uid, {"document_event"})
            for k in previous:
                p = rows[k]
                if (rows[subject]["document"]["sha256"] != rows[events[k]["subject"]]["document"]["sha256"]
                        or any(norm(r[name]) != norm(p[name]) for name in ("designation", "edition"))):
                    raise ValueError("Связанное событие относится к другому документу или редакции")
                if p["event_on"] > r["event_on"]:
                    issue(uid, "Событие датировано раньше своего основания")
                if k in problems:
                    issue(uid, "Перепроверить предыдущее событие документа")
            if r["action_type"] == "received" and not any(rows[k]["action_type"] == "sent" for k in previous):
                issue(uid, "Для подтверждения получения свяжите с записью об отправке")
            events[uid] = dict(subject=subject, previous=previous, recheck=uid in problems)
    return dict(masters=masters, options=options, comparisons=comparisons, uses=uses, events=events,
                unit_revision=UNIT_REVISION)
