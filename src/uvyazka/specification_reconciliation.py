"""Compare Form 1 rows independently of their import format."""

from collections import Counter, defaultdict
from decimal import Decimal
import re
from unicodedata import normalize

from .specification_source import PLACEHOLDERS
from .units import base_value, canonical_unit, resolve_unit

POSITION, NAME, MARK, CODE, SUPPLIER, UNIT, QUANTITY, MASS, NOTE = range(9)
SYSTEM_CODE = re.compile(r'[а-яa-z]{1,5}[-. ]?\d+(?:\.\d+)*(?:[рp])?', re.I)
DIAMETER = r'\d+(?:[.,]\d+)?'
DIAMETER_MARK = r'[ø⌀∅φф]'
CODE_LETTERS = str.maketrans('авсекмнортху', 'abcekmhoptxy')
REFRIGERATION_DIAMETERS = {'6.4': '6.35', '9.5': '9.52', '9.53': '9.52', '15.87': '15.9',
                          '15.88': '15.9', '19.05': '19.1', '22.22': '22.2', '22.23': '22.2',
                          '28.57': '28.6', '28.58': '28.6', '31.75': '31.8'}


def plain(value):
    return ' '.join(normalize('NFKC', value).casefold().replace('ё', 'е').split())


def code(value):
    return re.sub(r'\s+', '', plain(value).translate(CODE_LETTERS).translate(str.maketrans('–—−', '---')))


def numeric(value):
    digits = plain(value).replace(',', '.')
    if re.fullmatch(r'[-+]?(?:\d+|\d{1,3}(?: \d{3})+)(?:\.\d+)?', digits):
        return Decimal(digits.replace(' ', ''))
    return None


def system(value):
    heading = plain(value)
    if heading.startswith('система '):
        heading = heading.removeprefix('система ')
    reserve = bool(re.search(r'\((?:резерв\w*)\)$', heading))
    heading = re.sub(r'\s*\((?:резерв\w*|рабоч\w*|основн\w*)\)$', '', heading)
    if SYSTEM_CODE.fullmatch(heading):
        key = code(heading)
        return key + 'p' if reserve and not key.endswith('p') else key
    return None


def without_number(value):
    return re.sub(r'^\d+\.\s+', '', plain(value))


def nominal(value):
    key = format(numeric(value).normalize(), 'f')
    return REFRIGERATION_DIAMETERS.get(key, key)


def component(name, category, mark):
    if 'переход' in name:
        pair = re.search(rf'{DIAMETER_MARK}?\s*({DIAMETER})\s*(?:<->|/|→)\s*{DIAMETER_MARK}?\s*({DIAMETER})', name)
        if pair and ('медн' in name or name.startswith('переходник')):
            return 'copper-reducer', tuple(sorted(nominal(value) for value in pair.groups()))
    if re.search(r'маслопод[ъь]емн\w*\s+петл', name):
        return 'oil-trap', ''
    pipe_context = 'труб' in name or (
        'труб' in category and not re.search(r'переход|отвод|петл|тройник|заглуш|патруб', name)
    )
    if pipe_context and ('медн' in name or 'медн' in category):
        size = re.search(rf'(?:{DIAMETER_MARK}\s*|\(\s*)({DIAMETER})(?=\s*[*×xх)]|\s*$)', name)
        if size:
            return 'copper-pipe', nominal(size[1])
    refrigerant = re.search(r'\br[- ]?(\d{2,3}[a-z]?)\b', name + ' ' + plain(mark))
    if refrigerant and ('фреон' in name or 'хладагент' in name):
        return 'refrigerant', refrigerant[1]
    return None


def identities(cells, category):
    name = without_number(cells[NAME])
    product = component(name, category, cells[MARK] + ' ' + cells[CODE])
    position = code(cells[POSITION])
    if position and position not in PLACEHOLDERS:
        yield 'position', position
    if product:
        yield 'component', product
        return
    for kind, index in [('product-code', CODE), ('mark', MARK)]:
        value = code(cells[index])
        if (value and value not in PLACEHOLDERS and any(char.isdigit() for char in value)
                and (kind != 'mark' or not re.match(r'^(гост|ту|сп|astm|en(?=\d))', plain(cells[index])))):
            yield kind, value
    if name:
        yield 'name', name
    if name.startswith('наружный блок'):
        yield 'role', 'outdoor-unit'
    if re.search(r'\bahu\b|\bahukz', name + ' ' + plain(cells[MARK])):
        yield 'role', 'ahu-kit'


def indexed(rows):
    scope, caption, category = '', '', ''
    items, groups = [], {'': (None, len(rows))}
    for index, row in enumerate(rows):
        label = row['cells'][NAME]
        if row['kind'] == 'section':
            group = system(label)
            if group:
                if scope in groups and groups[scope] is not None and groups[scope][1] == len(rows):
                    groups[scope] = (groups[scope][0], index)
                # A repeated heading creates separate regions, so insertion is ambiguous.
                groups[group] = None if group in groups else (index, len(rows))
                scope, caption, category = group, label.strip(), ''
            else:
                category = plain(label)
        elif row['kind'] == 'item':
            items.append((index, scope, caption, category, row))
    return items, groups


def is_equal(field, left, right):
    if field == UNIT:
        return canonical_unit(left) == canonical_unit(right)
    if field in (QUANTITY, MASS) and (a := numeric(left)) is not None and (b := numeric(right)) is not None:
        return a == b
    if field in (MARK, CODE):
        return code(left) == code(right)
    if field == NAME:
        return without_number(left) == without_number(right)
    return plain(left) == plain(right)


def changes(current, reference, fields):
    edits = []
    if UNIT in fields and QUANTITY in fields:
        old_unit, new_unit = (resolve_unit(row[UNIT]) for row in (current, reference))
        old_quantity, new_quantity = (numeric(row[QUANTITY]) for row in (current, reference))
        if old_unit and new_unit and old_unit[0] == new_unit[0] and old_quantity is not None and new_quantity is not None:
            if base_value(old_quantity, current[UNIT]) == base_value(new_quantity, reference[UNIT]):
                fields = fields - {UNIT, QUANTITY}
    for index in sorted(fields):
        left, right = current[index], reference[index]
        if right.strip() and right.strip() not in PLACEHOLDERS and not is_equal(index, left, right):
            edits.append({'field': index, 'current': left, 'reference': right})
    return edits


def compare_specifications(current, reference, *, report=False):
    """Propose corrections with row offsets. Ambiguous matches have no write action."""
    actual, groups = indexed(current)
    expected, _ = indexed(reference)
    observed_by_key = defaultdict(list)
    observed_reducer_sizes = defaultdict(set)
    for index, scope, _, category, row in actual:
        for identity in identities(row['cells'], category):
            observed_by_key[scope, identity].append(index)
            if identity[0] == 'component' and identity[1][0] == 'copper-reducer':
                observed_reducer_sizes[scope].update(identity[1][1])

    expected_by_key = Counter()
    for _, scope, _, category, row in expected:
        keys = list(identities(row['cells'], category))
        if keys:
            expected_by_key[scope, keys[0]] += 1

    proposals, matched = [], []
    for index, scope, caption, category, row in expected:
        keys = [(scope, identity) for identity in identities(row['cells'], category)]
        choices = [observed_by_key[key] for key in keys if key in observed_by_key]
        # A unique key can disambiguate a reused generic name. Conflicting unique
        # keys still require a person to decide.
        unique = {hit[0] for hit in choices if len(hit) == 1}
        target = next(iter(unique)) if len(unique) == 1 else None
        proposal = {'reference_index': index, 'system': caption, 'name': row['cells'][NAME],
                    'source': row.get('source'), 'index': target, 'edits': []}
        if choices and target is None:
            proposal.update(kind='review', reason='Найдено несколько подходящих позиций.')
        elif row.get('issue') or (target is not None and current[target].get('issue')):
            proposal.update(kind='review', reason='Проверьте распознанные значения в исходных строках.')
        elif target is None:
            group = groups.get(scope)
            related_reducer = any(
                kind == 'component' and value[0] == 'copper-reducer'
                and observed_reducer_sizes[scope].intersection(value[1])
                for _, (kind, value) in keys
            )
            if not keys or expected_by_key[keys[0]] > 1:
                proposal.update(kind='review', reason='В источнике повторяются позиции без однозначного обозначения.')
            elif group is None or (not scope and len(groups) > 1):
                proposal.update(kind='review', reason='Укажите соответствующий раздел спецификации.')
            elif related_reducer:
                proposal.update(kind='review', reason='В разделе есть переход с другим диаметром. Проверьте, нужна ли замена или отдельная позиция.')
            else:
                at = max((i + 1 for i, key, _, subheading, _ in actual
                          if key == scope and category and category == subheading), default=group[1])
                proposal.update(kind='add', index=at, row=row)
        else:
            left_unit, right_unit = (resolve_unit(cells[UNIT]) for cells in (current[target]['cells'], row['cells']))
            if left_unit and right_unit and left_unit[0] != right_unit[0]:
                proposal.update(kind='review', reason='Единицы измерения различаются. Проверьте состав поставочной позиции.')
                matched.append(target)
                proposals.append(proposal)
                continue
            fields = {MARK, CODE, UNIT, QUANTITY, MASS} if report else set(range(NAME, NOTE + 1))
            edits = changes(current[target]['cells'], row['cells'], fields)
            proposal.update(kind='update', edits=edits)
            matched.append(target)
        proposals.append(proposal)

    uses = Counter(matched)
    for proposal in proposals:
        if proposal['kind'] == 'update' and uses[proposal['index']] > 1:
            proposal.update(kind='review', edits=[], reason='Несколько строк источника относятся к одной позиции.')
    return {'compared': len(expected),
            'proposals': [p for p in proposals if p['kind'] != 'update' or p['edits']]}
