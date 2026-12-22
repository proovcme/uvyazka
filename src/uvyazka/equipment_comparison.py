"""Extract explicit equipment statements from selected PDF text and compare them."""

from decimal import Decimal
from itertools import combinations
import re


ROLES = {'pd': 'ПД', 'rd': 'РД', 'tz': 'ТЗ'}
FIELDS = {'type': 'Тип', 'mark': 'Марка / модель', 'quantity': 'Количество',
          'power': 'Единичная мощность', 'working': 'Рабочие аппараты', 'reserve': 'Резервные аппараты'}
PROFILES = {
    'coolers': ('Градирни и сухие охладители', r'градир(?:н|ен)\w*|сух\w*\s+охладител\w*|охладител\w*\s+сух\w*'),
    'chillers': ('Холодильные машины', r'холодильн\w*\s+машин\w*|машин\w*\s+холодильн\w*|абхм|abxm|чиллер\w*'),
    'pumps': ('Насосы', r'насос\w*'),
    'fans': ('Вентиляторы', r'вентилятор\w*'),
}
TYPES = {
    'coolers': {'Закрытая градирня': r'закрыт\w*\s+градир(?:н|ен)\w*|градир(?:н|ен)\w*\s+закрыт\w*',
                'Сухой охладитель': r'сух\w*\s+(?:градир(?:н|ен)|охладител)\w*|(?:градир(?:н|ен)|охладител)\w*\s+сух\w*',
                'Открытая градирня': r'открыт\w*\s+градир(?:н|ен)\w*|градир(?:н|ен)\w*\s+открыт\w*'},
    'chillers': {'Абсорбционная холодильная машина': r'\bабхм\b|\babxm\b|абсорбционн\w*\s+холодильн\w*\s+машин\w*|холодильн\w*\s+абсорбционн\w*',
                 'Парокомпрессионная холодильная машина': r'парокомпрессионн\w*\s+холодильн\w*\s+машин\w*'},
    'pumps': {'Циркуляционный насос': r'насос\w*\s+циркуляционн\w*|циркуляционн\w*\s+насос\w*',
              'Дренажный насос': r'насос\w*\s+дренажн\w*|дренажн\w*\s+насос\w*'},
    'fans': {'Осевой вентилятор': r'осев\w*\s+вентилятор\w*|вентилятор\w*\s+осев\w*',
             'Радиальный вентилятор': r'радиальн\w*\s+вентилятор\w*|вентилятор\w*\s+радиальн\w*'},
}
POWER = re.compile(r'(?:холодопроизводительность|мощност\w*|\b[qрp])\s*(?:[qрp]\s*)?[:=–-]?\s*(\d{1,3}(?: \d{3})+|\d+)([.,]\d+)?\s*(мвт|квт|мw|kw|mw)\b', re.I)
POSITION = re.compile(r'\d{1,3}(?:\.\d{1,3})?')
INTEGER = re.compile(r'\d{1,4}')
MODEL = re.compile(r'(?=.*\d)[A-ZА-Я0-9][A-ZА-Я0-9 .+/()_-]{1,78}', re.I)
MINIMUM = r'(?:(?:не|he)\s+менее\s+)?'


def short_text(value):
    return ' '.join(value.split())


def extract_equipment(profile, page_text, source):
    _, aliases = PROFILES[profile]
    family = rf'\b(?:{aliases})\b'
    # Include inflected unqualified references after selecting the cooling-equipment scope.
    counted_family = r'\b(?:градир(?:н|ен)\w*|охладител\w*)\b' if profile == 'coolers' else family
    lines = [line.strip() for line in page_text.splitlines() if line.strip()]
    flat = short_text(page_text)
    evidence = {}

    def add(field, value, excerpt, qualifier='exact', basis=None):
        evidence.setdefault((field,value,qualifier,basis),dict(field=field, value=value, qualifier=qualifier, basis=basis,
                            excerpt=short_text(excerpt)[:270], source=source))

    def power(text, excerpt):
        match = POWER.search(text)
        if match:
            value = Decimal((match[1].replace(' ', '') + (match[2] or '')).replace(',', '.'))
            if match[3].casefold() in {'мвт','мw','mw'}:
                value *= 1000
            basis = 'electrical' if re.search(r'электр|\b[рp]\s*=', text, re.I) else (
                'thermal' if profile in {'coolers','chillers'} else None)
            add('power', format(value.normalize(), 'f'), excerpt, basis=basis)

    def mark(model, excerpt):
        model = model.strip(' ,.;')
        if MODEL.fullmatch(model):
            add('mark', model, excerpt)

    for equipment_type, pattern in TYPES[profile].items():
        matches = re.finditer(rf'\b(?:{pattern})\b', flat, re.I)
        for match in matches:
            add('type', equipment_type, flat[max(0, match.start()-30):match.end()+45])

    for i, line in enumerate(lines[:-1]):
        if not POSITION.fullmatch(line):
            continue
        title = lines[i+1]
        lead = re.match(rf'(?:\w+\s+){{0,2}}{family}', title, re.I)
        if not lead or re.search(r'клапан|бак|гидромодул|станци|шкаф|контур|систем', lead[0], re.I):
            continue
        following = lines[i+2:i+8]
        count_at = next((index for index, value in enumerate(following) if INTEGER.fullmatch(value)), None)
        if count_at is None or count_at > 4:
            continue
        values = following[:count_at]
        if not values or not re.match(r'[A-ZА-Я]', values[0], re.I):
            continue
        if not (re.search(r'спецификац|ведомость оборудования', flat,re.I) or
                any(re.fullmatch(r'шт\.?|компл\.?', value,re.I) for value in values)):
            continue
        excerpt = ' '.join([line, title, *following[:count_at+1]])
        add('quantity', int(following[count_at]), excerpt)
        model_lines = [value for value in values if not re.fullmatch(r'шт\.?|компл\.?', value, re.I)]
        mark(' '.join(model_lines).split(',', 1)[0], excerpt)
        power(title, excerpt)

    for match in re.finditer(rf'{family}[^.?!]{{0,28}}\s+(?:модель|марка|типоразмер)\s*[:=]\s*([^\r\n]+)', page_text, re.I):
        mark(match[1], match[0])
    for match in re.finditer(rf'{family}.{{0,150}}?(?:холодопроизводительность|мощност\w*)\s*(?:[qрp]\s*)?[:=–-]?\s*\d[\d .,]*\s*(?:мвт|квт|kw|mw)\b', flat, re.I):
        power(match[0], match[0])

    role_counts = {}
    for field, role in (('working',r'рабоч\w*'), ('reserve',r'резервн\w*')):
        pattern = rf'\b(?P<floor>(?:не|he)\s+менее\s+)?(?P<count>\d{{1,3}})\s+{counted_family}\s*[-–—:]?\s*{role}\b'
        for match in re.finditer(pattern, flat, re.I):
            value = int(match['count']); qualifier = 'min' if match['floor'] else 'exact'
            add(field, value, match[0], qualifier)
            role_counts.setdefault(field, set()).add((value, qualifier))
    for match in re.finditer(rf'{family}[^.?!]{{0,160}}?\b(?P<floor>(?:не|he)\s+менее\s+)?(?P<work>\d{{1,3}})\s+рабоч\w*\s*(?:и|\+|,)\s*{MINIMUM}(?P<reserve>\d{{1,3}})\s+резервн\w*', flat, re.I):
        qualifier = 'min' if match['floor'] else 'exact'
        for field, value in (('working', int(match['work'])), ('reserve', int(match['reserve']))):
            add(field, value, match[0], qualifier)
            role_counts.setdefault(field, set()).add((value, qualifier))
    for match in re.finditer(rf'\bрезервн\w*\s+{counted_family}\s+не\s+предусмотрен\w*', flat, re.I):
        add('reserve', 0, match[0])
    if all(len(role_counts.get(field, ())) == 1 for field in ('working','reserve')):
        (working, work_mode), (reserve, reserve_mode) = (next(iter(role_counts[field])) for field in ('working','reserve'))
        add('quantity', working+reserve, f'Сумма по ролям · рабочие {working} + резервные {reserve}',
            'min' if 'min' in (work_mode,reserve_mode) else 'exact')
    return list(evidence.values())


def _distinct(field, evidence):
    unique = {}
    for observation in evidence:
        if observation['field'] != field:
            continue
        value = observation['value']
        if field == 'mark':
            value = ''.join(value.upper().split())
        key = (value, observation['qualifier'], observation['basis'])
        unique.setdefault(key, observation)
    return unique


def compare_equipment(observations):
    results = []
    ambiguous_scope = {role for role in ROLES if any(len(_distinct(field,observations[role]))>1 for field in ('mark','type'))}
    for left, right in combinations(ROLES, 2):
        for field in FIELDS:
            a, b = (_distinct(field, observations[role]) for role in (left,right))
            if not a or not b:
                status, reason = 'missing', 'На выбранных страницах одного или обоих источников значение не извлечено.'
            elif len(a)>1 or len(b)>1 or left in ambiguous_scope or right in ambiguous_scope:
                status, reason = 'ambiguous', 'В одном источнике найдены разные значения. Уточните позицию, режим или страницу.'
            else:
                (av, aq, ab), (bv, bq, bb) = next(iter(a)), next(iter(b))
                if field=='power' and (av!=bv or not ab or ab!=bb):
                    status, reason = 'ambiguous', 'Сверьте назначение мощности и условия подбора. Числа приведены в кВт.'
                elif aq=='min' and bq=='min' and av!=bv:
                    status, reason = 'ambiguous', 'Указаны разные минимумы. Фактический состав нужно уточнить.'
                else:
                    equals = av<=bv if aq=='min' and bq=='exact' else bv<=av if bq=='min' and aq=='exact' else av==bv
                    status = 'match' if equals else 'discrepancy'
                    reason = 'Сравнены значения или минимальные требования по выбранным источникам.'
            results.append(dict(field=field,left=left,right=right,status=status,reason=reason,
                                left_evidence=list(a.values())[:6],right_evidence=list(b.values())[:6]))
    return results
