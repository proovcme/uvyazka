import os

import pytest

from uvyazka.core import Workspace, connection, digest
from uvyazka.file_register import FileRegister
from uvyazka.file_register_pdf import continuation_stamp, registers, sheet_tokens
from uvyazka.project_participants import ProjectParticipants


def register_file(workspace, root, relative, contents):
    source = root / relative
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(contents)
    stat = source.stat()
    with connection(workspace.db_path('test')) as db:
        db.execute(
            '''insert into documents(doc_id,relative_path,extension,size_bytes,mtime_ns,sha256,index_status)
               values(?,?,?,?,?,?,'pending')''',
            (relative, relative, source.suffix, stat.st_size, stat.st_mtime_ns, digest(source)),
        )
    return source


def test_original_paths_missing_rows_and_cross_section_links(tmp_path, monkeypatch):
    root = tmp_path / 'sources'
    root.mkdir()
    workspace = Workspace(tmp_path / 'state')
    workspace.create_project('test', 'Fixture', root)
    pdf = register_file(workspace, root, 'АР/DEMO-1-АР_rev02.pdf', b'PDF fixture')
    register_file(workspace, root, 'АР/03 План.dwg', b'drawing')
    register_file(workspace, root, 'КЖ2/DEMO-1-КЖ2.dwg', b'structural drawing')
    before = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}

    def inspect(source):
        assert source == pdf
        parts = [
            dict(kind='sheets', literal='1–4', title='Листы', note='', page=1, designation='DEMO-1-АР', row=2, table=1),
            dict(kind='packages', literal='DEMO-1-КЖ 2', title='Конструкции', note='', page=1, designation=None, row=2, table=2),
        ]
        return dict(total_pages=2, read_pages=2, unstamped_pages=0, unread_pages=0, register_errors=[], rows=parts,
                    pages=[dict(page=1, sheet='1', designation='DEMO-1-АР',
                                revisions=[dict(field='unlabelled_stamp_code', value='00', bbox=[1, 2, 3, 4])]),
                           dict(page=2, sheet='4', designation='DEMO-1-АР.СО', revisions=[])])

    monkeypatch.setattr('uvyazka.file_register.inspect_pdf', inspect)
    service = FileRegister(workspace, 'test')
    assert service.rows()['pdf'] == {'pending': 1}
    archive = root / 'Поставка.zip'
    archive.write_bytes(b'archive fixture')
    stats = service.rows()
    assert stats['unregistered'] == 1 and stats['files'] == 4 and stats['types']['archives'] == 1
    unregistered = service.rows('Без раздела', 'files')['items'][0]
    assert unregistered['doc_id'] is None and unregistered['original_path'] == str(archive)
    before[archive] = archive.read_bytes()
    assert service.scan()['processed'] == [{'doc_id': 'АР/DEMO-1-АР_rev02.pdf', 'status': 'read'}]
    stats = service.rows('АР')
    assert stats['types'] == {'drawings': 1, 'pdf': 1}
    assert stats['checks'] == {'matched': 1, 'name_candidate': 1, 'not_found': 1, 'designation_conflict': 1}
    assert stats['section_links'] == [dict(source='АР', target='КЖ2', relation='packages', count=1)]
    rows = service.rows('АР', 'checks', limit=2)
    assert rows['items'][0]['source']['row'] == 2 and rows['items'][0]['targets'][0]['page'] == 1
    assert rows['items'][1]['status'] == 'not_found' and rows['next_offset'] == 2
    conflict = service.rows('АР', 'checks', file_type='designation_conflict')['items'][0]
    assert conflict['source']['designation'] == 'DEMO-1-АР'
    assert conflict['targets'][0]['designation'] == 'DEMO-1-АР.СО'
    files = service.rows('АР', 'files', file_type='pdf')['items']
    assert files[0]['original_path'] == str(pdf)
    assert files[0]['text_source'] is None
    assert [(r['source'], r['field'], r['value']) for r in files[0]['revisions']] == [
        ('filename', 'document_version', '02'), ('stamp', 'unlabelled_stamp_code', '00'),
    ]
    with connection(service.db_path) as db:
        db.execute("update documents set index_status='text_indexed', parser_revision='fixture' where doc_id=?",
                   (files[0]['doc_id'],))
    assert service.rows('АР', 'files', file_type='pdf')['items'][0]['text_source'] == {
        'doc_id': files[0]['doc_id'], 'sha256': digest(pdf), 'parser_revision': 'fixture', 'page_number': 1,
    }
    assert {p: p.read_bytes() for p in root.rglob('*') if p.is_file()} == before
    assert {p.suffix for p in workspace.home.rglob('*') if p.is_file()} <= {'.sqlite3', '.session'}

    register_file(workspace, root, 'АР/01 Старый план.bak', b'backup')
    ordered = service.rows('АР', 'files', sort='documents')['items']
    assert [row['type'] for row in ordered] == ['drawings', 'pdf', 'support']

    mtime = pdf.stat().st_mtime_ns
    os.utime(pdf, ns=(mtime, mtime + 2_000_000_000))
    assert service.rows('АР')['pdf'] == {'stale': 1}
    assert service.rows('АР')['checks'] == {}
    assert service.scan()['processed'][0]['status'] == 'failed'
    assert service.scan()['processed'] == []


@pytest.mark.parametrize(('text', 'known', 'expected'), [
    ('01.1–1.3, 007', {}, ['1.1', '1.2', '1.3', '7']),
    ('1-2', {'1-2'}, ['1-2']),
    ('буквенный', {}, [None]),
])
def test_sheet_ranges(text, known, expected):
    assert list(sheet_tokens(text, known)) == expected


def test_sheet_register_inside_full_width_drawing_table():
    from types import SimpleNamespace

    rows = [
        ['', '', 'Общие указания', '', '', ''],
        ['', '', 'Лист', 'Наименование', 'Примечание', ''],
        ['', '', '1', 'Общие данные', '', ''],
        ['', '', '2.1', 'План', '', ''],
        ['', '', '', '', '', 'рамка'],
        ['', '', '2', 'Содержимое другой таблицы ниже', '', ''],
    ]
    table = SimpleNamespace(row_count=len(rows), col_count=6, extract=lambda: rows)
    page = SimpleNamespace(get_text=lambda _: [], get_drawings=lambda: [],
                           find_tables=lambda **_: SimpleNamespace(tables=[table]))
    found, errors = registers(page, 'Ведомость чертежей основного комплекта')
    assert [r['literal'] for r in found] == ['1', '2.1']
    assert errors == []


def test_continuation_stamp_requires_a_label_and_matching_code():
    fitz = pytest.importorskip('pymupdf')
    with fitz.open() as pdf:
        page = pdf.new_page(width=595, height=842)
        font = fitz.Font('cjk')
        page.insert_font(fontname='fixture', fontbuffer=font.buffer)
        for x, y, text in [
            (540, 778, 'Лист'), (543, 800, '1.3'),
            (286, 823, 'Лист Кол. уч. Дата Подп. № док. Изм.'),
            (413, 784, 'DEMO-12-ОВ'),
        ]:
            page.insert_text((x, y), text, fontname='fixture', fontsize=10)
        assert continuation_stamp(page) == ('1.3', 'DEMO-12-ОВ')
        assert continuation_stamp(pdf.new_page()) == (None, None)


def test_stage_and_building_keep_identical_section_names_apart(tmp_path, monkeypatch):
    root = tmp_path / 'sources'
    root.mkdir()
    workspace = Workspace(tmp_path / 'state')
    workspace.create_project('test', 'Fixtures', root)
    register_file(workspace, root, 'Очередь 1/Север/АР/DEMO-1-АР.pdf', b'PDF fixture')
    register_file(workspace, root, 'Очередь 1/Юг/АР/02 Чужой план.dwg', b'drawing')
    register_file(workspace, root, 'Очередь 2/Север/АР/02 Другой этап.dwg', b'drawing')
    register_file(workspace, root, 'Общие/Титул.docx', b'document')
    service = FileRegister(workspace, 'test')
    service.set_building_folder('Очередь 1', stage='Этап 1')
    service.set_building_folder('Очередь 1/Север', 'Корпус Север')
    service.set_building_folder('Очередь 1/Юг', 'Корпус Юг')
    service.set_building_folder('Очередь 2/Север', 'Корпус Север', stage='Этап 2')
    monkeypatch.setattr('uvyazka.file_register.inspect_pdf', lambda _: dict(
        pages=[],
        rows=[dict(kind='sheets',literal='2',title='План',note='',page=1,designation='DEMO-1-АР',row=2,table=1)],
    ))
    assert service.scan('АР', building='Корпус Север', stage='Этап 1')['processed'][0]['status']=='read'
    overview = service.rows('АР', building='Корпус Север', stage='Этап 1')
    assert overview['checks']=={'not_found':1}
    assert {row['name']:row['files'] for row in overview['stages']}=={'Этап 1':2,'Этап 2':1,'Без этапа':1}
    assert len(service.rows('АР', kind='files', building='Корпус Север')['items'])==2
    assert service.rows(stage='Без этапа')['files']==1
    service.set_building_folder('Очередь 1/Юг')
    assert service.rows(stage='Этап 1', building='Общие документы')['files']==1


def test_process_role_is_scoped_and_can_be_edited(tmp_path):
    root = tmp_path / 'sources'
    root.mkdir()
    workspace = Workspace(tmp_path / 'state')
    workspace.create_project('test', 'Fixtures', root)
    register_file(workspace, root, 'Север/ОВ/План.dwg', b'drawing')
    register_file(workspace, root, 'Юг/ОВ/План.dwg', b'drawing')
    service = FileRegister(workspace, 'test')
    service.set_building_folder('Север', 'Корпус Север', stage='Этап 1')
    service.set_building_folder('Юг', 'Корпус Юг', stage='Этап 2')
    participants = ProjectParticipants(workspace, 'test')
    participants.save('Координация', 'organization', 'ООО Пример', 'Координатор')
    person = participants.save('Координация', 'person', 'Инженер А', 'Проверяющий', 'ООО Пример',
                               stage='Этап 1', building='Корпус Север', section='ОВ')
    other_scope = participants.rows(stage='Этап 2',building='Корпус Юг')
    assert [row['kind'] for row in other_scope['items']] == ['organization']
    assert len(participants.rows(stage='Этап 1',process='Координация')['items'])==2
    change = person | {'role':'Согласующий'}
    edited = participants.save(**change)
    assert edited['id']==person['id'] and edited['revision']==2
    with pytest.raises(ValueError,match='изменилась'):
        participants.save(**change)
    with pytest.raises(ValueError,match='уже есть'):
        participants.save('Координация', 'organization', 'ООО Пример', 'Координатор')
