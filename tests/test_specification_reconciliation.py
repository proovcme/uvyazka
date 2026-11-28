from uvyazka.selection_reports import read_selection_report
from uvyazka.specification_editor import validate_rows
from uvyazka.specification_reconciliation import compare_specifications


def section(name):
    return {'kind': 'section', 'cells': ['', name, '', '', '', '', '', '', '']}


def item(name, mark='', qty='1', unit='шт.', position=''):
    return {'kind': 'item', 'cells': [position, name, mark, '', '', unit, qty, '', '']}


def test_generic_comparison_matches_system_and_position_and_preserves_ambiguous_rows():
    current = [section('Н1'), item('Насос', 'P-10', position='01'), section('Н1р'), item('Насос', 'P-20', position='01')]
    reference = [section('Система Н1 (резервная)'), item('Насос', 'P-20', '2', position='01')]
    result = compare_specifications(current, reference)
    assert result['proposals'][0]['index'] == 3
    assert result['proposals'][0]['edits'] == [{'field': 6, 'current': '1', 'reference': '2'}]
    assert current[-1]['cells'][6] == '1'
    ambiguous = compare_specifications([item('Фильтр'), item('Фильтр')], [item('Фильтр', qty='2')])
    assert ambiguous['proposals'][0]['kind'] == 'review'
    duplicates = compare_specifications([], [item('Фильтр'), item('Фильтр')])
    assert [p['kind'] for p in duplicates['proposals']] == ['review', 'review']


def test_quantity_checks_use_compatible_units_and_keep_incompatible_units_for_review():
    current = [item('Трубка', qty='1000', unit='мм')]
    assert not compare_specifications(current, [item('Трубка', qty='1', unit='м')])['proposals']
    assert compare_specifications(current, [item('Трубка', qty='1', unit='кг')])['proposals'][0]['kind'] == 'review'
    change = compare_specifications(current, [item('Трубка', qty='0', unit='мм')])['proposals'][0]['edits']
    assert change == [{'field': 6, 'current': '1000', 'reference': '0'}]


def test_report_can_match_refrigerant_by_mark_in_an_existing_specification():
    current = [item('Фреон для дозаправки', 'R32', qty='1,5', unit='кг')]
    reference = [item('Фреон для дозаправки R32', 'R32', qty='1.50', unit='kg')]
    assert not compare_specifications(current, reference, report=True)['proposals']


def test_possible_reducer_replacement_is_not_suggested_as_a_second_fitting():
    current = [section('К9.1'), item('Переход медный под пайку Ø6,35/Ø12,7')]
    reference = [section('К9.1'), item('Переход медный под пайку Ø6,35/Ø9,52')]
    proposal, = compare_specifications(current, reference, report=True)['proposals']
    assert proposal['kind'] == 'review' and 'другим диаметром' in proposal['reason']


def test_selection_report_spans_pages_and_proposes_missing_reducer():
    class TextPage:
        def __init__(self, value):
            self.value = value

        def get_text(self):
            return self.value

    pages = [
        TextPage('MSSP учебный\n1\n1.1 Спецификация (К9.1)\nМодель\nКоличество\nЕд. изм\nОписание\n'
                 'MV8-DEMO-09\n1\nVRF\nΦ6.35<->Φ9.52\n3\nПереходник\nΦ9.52\n'),
        TextPage('MSSP учебный\n2\n12.50\nm\nМедная труба\n1.2 Информация о ВБ\n'
                 '1.3.1 Таблица информации о наружном блоке\nRTC\nkW\nATC\nkW\n7.25\nPI-C\nkW\n2.18\n'),
    ]
    file = {'doc_id': 'a' * 32, 'sha256': 'b' * 64, 'file': 'Учебный отчёт.pdf'}
    report = read_selection_report(pages, file, 'midea-mssp')
    assert not report['warnings']
    assert [(v['field'], v['value'], v['source']['page']) for v in report['observations'][0]['values']] == [
        ('available_cooling', '7,25', 2), ('cooling_input', '2,18', 2)]
    current = [
        section('К9.1 (рабочая)'), item('Наружный блок', 'MV8-DEMO-09'),
        section('Труба медная холодильная'), item('3/8” (9.52*0.81)', qty='12,50', unit='м'),
        section('Изоляция'), item('Изоляция'), section('К9.1р'), item('Наружный блок', 'MV8-DEMO-09'),
    ]
    result = compare_specifications(current, report['rows'], report=True)
    add, = result['proposals']
    assert add['kind'] == 'add' and add['index'] == 4
    assert add['row']['cells'][6] == '3' and add['source']['page'] == 1
    current.insert(add['index'], add['row'])
    validate_rows(current)
    assert not compare_specifications(current, report['rows'], report=True)['proposals']
