"""Read selection reports into an addressable bill of materials and observations."""

from collections import defaultdict
from pathlib import PurePosixPath
import re

from .specification_reconciliation import DIAMETER, numeric, system
from .units import canonical_unit

MSSP_SECTION = re.compile(r'\d+(?:\.\d+)+\s+Спецификация\s*\((.+)\)\s*', re.I)
SECTION = re.compile(r'(\d+(?:\.\d+)+)\s+(\S.*)')
HEADER = {'модель', 'количество', 'ед. изм', 'ед. изм.', 'описание'}
REPORT_UNITS = {'m': 'м', 'kg': 'кг', 'piece': 'шт.', 'set': 'компл.', 'm2': 'м²', 'm3': 'м³'}
CAPACITIES = {'RTC': 'required_cooling', 'ATC': 'available_cooling', 'PI-C': 'cooling_input'}


def page_lines(page):
    lines = [line.strip() for line in page.get_text().splitlines() if line.strip()]
    if lines and re.match(r'^MSSP\b', lines[0], re.I):
        lines.pop(0)
        if lines and lines[0].isdigit():
            lines.pop(0)
    return lines


def amount(value):
    return value.replace('.', ',') if numeric(value) is not None else value


def make_row(kind, name, evidence, *, mark='', unit='', quantity='', mass=''):
    return {'kind': kind, 'cells': ['', name, mark, '', '', unit, quantity, mass, ''],
            'source': evidence}


def mssp_material(model, description):
    if match := re.fullmatch(rf'[φΦØø∅]\s*({DIAMETER})\s*<->\s*[φΦØø∅]\s*({DIAMETER})', model):
        left, right = map(amount, match.groups())
        return f'Переход медный под пайку Ø{left}/Ø{right}', '', 'Труба медная холодильная'
    if match := re.fullmatch(rf'[φΦØø∅]\s*({DIAMETER})', model):
        return f'Труба медная Ø{amount(match[1])}', '', 'Труба медная холодильная'
    if model.casefold() == 'oil bend':
        return 'Маслоподъёмная петля', '', ''
    if re.fullmatch(r'R\d{2,3}[A-Z]?', model, re.I):
        return f'Фреон для дозаправки {model}', model, ''
    if re.match(r'MV8|MV6|MV5', model, re.I):
        return 'Наружный блок', re.sub(r'(?<=\w)\((PRO)\)$', r' (\1)', model), ''
    if model.startswith('AHUKZ'):
        return 'Комплект подключения испарителя AHU', model, ''
    for prefix, title in [('MIH', 'Внутренний блок'), ('FQZ', 'Разветвитель'), ('WDC', 'Проводной пульт управления')]:
        if model.startswith(prefix):
            return title, model, ''
    return description or model, model, ''


def read_materials(lines, evidence):
    items, skipped = [], []
    index = 0
    while index < len(lines):
        model, page, line = lines[index]
        if index + 1 == len(lines) or numeric(lines[index + 1][0]) is None or numeric(model) is not None:
            skipped.append(page)
            index += 1
            continue
        quantity = amount(lines[index + 1][0])
        first = index + 2
        unit = REPORT_UNITS.get(canonical_unit(lines[first][0])) if first < len(lines) else None
        first += unit is not None
        end = first
        while end < len(lines):
            if end + 1 < len(lines) and numeric(lines[end + 1][0]) is not None and numeric(lines[end][0]) is None:
                break
            end += 1
        description = ' '.join(item[0] for item in lines[first:end])
        name, mark, category = mssp_material(model, description)
        items.append((category, make_row('item', name, evidence(page, line),
                                        mark=mark, unit=unit or 'шт.', quantity=quantity)))
        index = end
    return items, skipped


def read_mssp(pdf, file):
    sections = defaultdict(list)
    selection = defaultdict(list)
    titles, order, warnings = {}, [], []
    active, mode = None, None

    def evidence(page, line):
        return {**file, 'unit': f'Страница {page}', 'table': 1, 'row': line, 'page': page}

    for page_index, page in enumerate(pdf, 1):
        lines = page_lines(page)
        for line, value in enumerate(lines, 1):
            if heading := MSSP_SECTION.fullmatch(value):
                raw = heading[1].strip()
                group = system(raw)
                if not group:
                    warnings.append(f'Страница {page_index}. Не распознано обозначение системы «{raw}».')
                    active, mode = None, None
                    continue
                if group in titles and mode != 'materials':
                    warnings.append(f'Страница {page_index}. Повторная спецификация системы «{raw}».')
                    active, mode = None, None
                    continue
                if group not in titles:
                    order.append(group)
                    titles[group] = raw, evidence(page_index, line)
                active, mode = group, 'materials'
            elif active and (heading := SECTION.fullmatch(value)):
                mode = 'outdoor' if 'таблица информации о наружном блоке' in value.casefold() else None
            elif active and mode == 'materials' and value.casefold() not in HEADER:
                sections[active].append((value, page_index, line))
            elif active and mode == 'outdoor':
                next_lines = lines[line:line + 2]
                if value in CAPACITIES and len(next_lines) == 2 and next_lines[0].casefold() == 'kw':
                    if numeric(next_lines[1]) is not None:
                        selection[active].append({'field': CAPACITIES[value], 'value': amount(next_lines[1]), 'unit': 'кВт',
                                                  'source': evidence(page_index, line + 2)})
                elif value.casefold() == 'вес' and len(next_lines) == 2 and next_lines[0].casefold() == 'kg':
                    if numeric(next_lines[1]) is not None:
                        selection[active].append({'field': 'outdoor_mass', 'value': amount(next_lines[1]), 'unit': 'кг',
                                                  'source': evidence(page_index, line + 2)})

    rows, observations = [], []
    for group in order:
        title, source = titles[group]
        items, skipped = read_materials(sections[group], evidence)
        if skipped:
            pages = ', '.join(map(str, sorted(set(skipped))))
            warnings.append(f'{title}. Проверьте неполные строки на страницах {pages}.')
            for _, row in items:
                row['issue'] = 'В таблице этого раздела есть неполные строки.'
        if not items:
            warnings.append(f'{title}. Позиции не прочитаны.')
        metrics = selection[group]
        rows.append(make_row('section', title, source))
        # Keep related commodities together. Their group name lets a comparison
        # add a missing fitting next to the target pipe rows.
        other = [row for category, row in items if not category]
        copper = [row for category, row in items if category]
        rows.extend(other)
        if copper:
            rows.append(make_row('section', 'Труба медная холодильная', copper[0]['source']))
            rows.extend(copper)
        if metrics:
            observations.append({'system': title, 'values': metrics})
    if not any(row['kind'] == 'item' for row in rows):
        raise ValueError('Таблицы спецификаций МССП не найдены. Проверьте PDF и наличие текстового слоя.')
    return {'name': PurePosixPath(file['file']).name, 'rows': rows, 'warnings': warnings, 'observations': observations}


REPORT_READERS = {'midea-mssp': read_mssp}


def read_selection_report(pdf, file, profile):
    reader = REPORT_READERS.get(profile)
    if reader is None:
        raise ValueError('Выберите поддерживаемый профиль отчёта подбора.')
    return reader(pdf, file)
