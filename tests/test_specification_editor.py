from uuid import uuid4

import pytest

from uvyazka.core import Workspace
from uvyazka.specification_editor import DRAWING_FIELDS, FORM1_BOUNDARIES_MM, POINTS_PER_MM, SpecificationEditor


def test_manual_specification_import_and_revision(tmp_path):
    sources = tmp_path / 'sources'
    sources.mkdir()
    workspace = Workspace(tmp_path / 'state')
    workspace.create_project('p', 'Синтетический пример', sources)
    editor = SpecificationEditor(workspace, 'p')
    csv = ('Поставщик;Количество;Наименование;Поз.;Ед. изм.;Масса 1 ед., кг\n'
           ';;;;;\n;0;Датчик;01;шт.;\nУчебный;1,25;Насос;А-2;м;—').encode('utf-8')
    upload = editor.upload('Таблица.csv', csv)
    assert editor.upload('Таблица.csv', csv) == upload
    assert len(editor.documents('таблица')['items']) == 1
    parsed = editor.parse(upload['doc_id'])
    rows = parsed['tables'][0]['rows']
    assert len(rows) == 2 and not parsed['warnings'] and parsed['next_unit'] is None
    assert rows[0]['cells'] == ['01', 'Датчик', '', '', '', 'шт.', '0', '', '']
    assert rows[1]['cells'] == ['А-2', 'Насос', '', '', 'Учебный', 'м', '1,25', '—', '']
    assert rows[0]['source']['row'] == 3 and rows[0]['source']['page'] is None
    assert workspace.source_record('p', upload['doc_id'])[1].read_bytes() == csv
    assert editor.read() == {'drafts': [], 'revision': 0}
    draft = {'id': str(uuid4()), 'name': 'Учебная СО', 'drawing': dict.fromkeys(DRAWING_FIELDS, ''), 'rows': rows}
    assert editor.save(0, [draft]) == {'revision': 1}
    assert editor.save(0, [draft]) == {'revision': 1}
    draft['rows'][0]['cells'][6] = '4'
    draft['rows'][0]['edited'] = True
    with pytest.raises(ValueError, match='изменился в другом окне'):
        editor.save(0, [draft])
    assert editor.save(1, [draft]) == {'revision': 2}
    restored = SpecificationEditor(workspace, 'p').read()['drafts'][0]
    assert restored['rows'][0]['edited'] and restored['rows'][0]['source']['row'] == 3
    assert restored['rows'][0]['cells'][6] == '4'


def test_form1_pdf_grid_stops_before_the_stamp(tmp_path):
    fitz = pytest.importorskip('pymupdf')
    sources = tmp_path / 'sources'
    sources.mkdir()
    workspace = Workspace(tmp_path / 'state')
    workspace.create_project('p', 'Синтетический пример', sources)
    editor = SpecificationEditor(workspace, 'p')
    mm = POINTS_PER_MM
    xs = [x * mm for x in FORM1_BOUNDARIES_MM]
    with fitz.open() as pdf:
        page = pdf.new_page(width=420 * mm, height=297 * mm)
        for x in xs:
            page.draw_line((x, 5 * mm), (x, 61 * mm))
        for y in (5, 37, 49, 61, 292):
            page.draw_line((xs[0], y * mm), (xs[-1], y * mm))
        page.draw_rect(fitz.Rect(230 * mm, 237 * mm, 415 * mm, 292 * mm))
        page.draw_line((xs[1] + 2 * mm, 44 * mm), (xs[1] + 45 * mm, 44 * mm))
        font = fitz.Font('cjk')
        page.insert_font(fontname='test', fontbuffer=font.buffer)
        for y, values in (
            (20, ['Поз.', 'Наименование', 'Тип, марка', 'Код продукции', 'Поставщик', 'Ед. изм.', 'Количество', 'Масса 1 ед., кг', 'Примечание']),
            (43, ['', 'Раздел', '', '', '', '', '', '', '']),
            (55, ['А-1', '1. Датчик', '', '', '', 'шт.', '1', '', '']),
        ):
            for x, value in zip(xs, values):
                page.insert_text((x + 2 * mm, y * mm), value, fontname='test', fontsize=8)
        page.insert_text((240 * mm, 245 * mm), 'ДЕМО-ОВ.СО', fontname='test', fontsize=8)
        uploaded = editor.upload('Учебный пример.pdf', pdf.tobytes())
    parsed = editor.parse(uploaded['doc_id'])
    rows = parsed['tables'][0]['rows']
    assert len(rows) == 2 and {row['source']['page'] for row in rows} == {1}
    assert rows[0]['kind'] == 'section'
    assert rows[1]['cells'][0:2] == ['А-1', '1. Датчик']
