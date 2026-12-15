"""Synthetic multi-point statements, with no supplied project material."""
from http.server import ThreadingHTTPServer
from threading import Thread
from tempfile import TemporaryDirectory
from pathlib import Path
from urllib.request import urlopen

import pytest

from uvyazka.core import Workspace, connection
from uvyazka.dashboard import make_handler
from uvyazka.ingest import scan
from uvyazka.review_report import ReviewReport
from uvyazka.review_statement import render_pdf
from uvyazka.review_work import ReviewWork


@pytest.fixture
def selected(request):
    temp = TemporaryDirectory()
    request.addfinalizer(temp.cleanup)
    tmp_path = Path(temp.name)
    pdf = pytest.importorskip('pymupdf')
    folder = tmp_path / 'sources'
    folder.mkdir()
    path = folder / 'synthetic.pdf'
    with pdf.open() as doc:
        for i in range(3):
            doc.new_page().insert_text((50, 50), f'SYNTHETIC-SHEET-{i+1}')
        doc.save(path)
    workspace = Workspace(tmp_path / 'db')
    workspace.create_project('demo', 'Synthetic', folder)
    scan(workspace, 'demo')
    with connection(workspace.db_path('demo'), readonly=True) as db:
        source = dict(db.execute('select doc_id, sha256 from documents').fetchone())
    work = ReviewWork(workspace, 'demo')
    work.create('pair', 'Синтетическая проверка <script>', 'Выбранные страницы', [
        dict(id='a', title='Узел А', sources=[dict(source, page_number=2, label='РД'),
                                               dict(source, page_number=1, label='ИД & акт')]),
        dict(id='b', title='Узел Б', sources=[dict(source, page_number=2, label='План')]),
    ], 'create')
    work.conclude('pair', 'a', 'discrepancy', 'В двух вариантах разные марки. Отметка −1,25.', 1, 'record')
    work.update('pair', [{'unit_id':'a', 'notes':'Осмотреть узел.'}], 2, 'action', 'Clarify next step')
    return workspace, path, source


def test_printable_statement_preserves_labels_status_and_revision(selected):
    workspace, path, source = selected
    service = ReviewReport(workspace, 'demo')
    report = service.export('pair', 'html', panel_url='http://localhost:8740')
    assert report['filename'] == 'pair-r3.html'
    text = report['content']
    assert '<script>' not in text and '&lt;script&gt;' in text
    assert 'РД · стр. 2' in text and 'ИД &amp; акт · стр. 1' in text
    assert 'Осмотреть узел.' in text and 'В двух вариантах разные марки.' in text
    assert 'http://localhost:8740/api/pdf?' in text and '#page=2' in text
    assert len(service.build('pair')['rows'][0]['sources']) == 2
    assert 'Осмотреть узел.' not in service.export('pair', 'html', revision=1)['content']
    assert 'Узел Б' in text and 'Вывод ещё не зафиксирован' in text
    path.write_bytes(b'changed')
    html = service.export('pair', 'html')['content']
    assert 'Перепроверить 2' in html and 'Прежний вывод' in html and 'Разобрано 0 из 2' in html


def test_printed_pages_are_unique_and_linked_by_physical_page(selected):
    import pymupdf as pdf
    workspace, path, source = selected
    service = ReviewReport(workspace, 'demo')
    with pdf.open(stream=render_pdf(service,'pair'), filetype='pdf') as doc:
        assert len(doc) == 4
        assert 'Узел А' in doc[0].get_text() and 'Осмотреть узел.' in doc[0].get_text()
        assert 'SYNTHETIC-SHEET-2' in doc[2].get_text()
        assert 'SYNTHETIC-SHEET-1' in doc[3].get_text()
        assert [link['page'] for link in doc[0].get_links()] == [2,3,2]
        assert '-1,25' in doc[0].get_text() and 'synthetic.pdf' in doc[1].get_text()
    path.write_bytes(b'changed')
    with pdf.open(stream=render_pdf(service,'pair'),filetype='pdf') as doc:
        assert len(doc) == 2 and not doc[0].get_links()
        assert 'Перепроверить' in doc[0].get_text()
        assert 'недоступен' in doc[1].get_text()


def test_long_entries_are_not_truncated(selected):
    import pymupdf as pdf
    workspace, _, source = selected
    work = ReviewWork(workspace, 'demo')
    work.update('pair', [{'unit_id':'b', 'notes':'А'*3800+' LAST-TOKEN'}], 3, 'long', 'Long synthetic text')
    with pdf.open(stream=render_pdf(ReviewReport(workspace,'demo'),'pair'),filetype='pdf') as doc:
        assert len(doc) > 4
        assert 'LAST-TOKEN' in ''.join(p.get_text() for p in doc)
    for label in ('', ' ', 'x'*81, 3):
        with pytest.raises(ValueError):
            work.create('bad', 'Invalid label', 'Test', [dict(id='x', title='X', sources=[dict(source, label=label)])], 'bad')


def test_dashboard_statement_exports(selected):
    workspace, _, _ = selected
    with ThreadingHTTPServer(('127.0.0.1',0),make_handler(workspace)) as server:
        thread = Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            base = f'http://127.0.0.1:{server.server_port}/api/structure/report?project_id=demo&task_id=pair&revision=3&format='
            with urlopen(base+'html') as response:
                assert response.headers.get_content_type() == 'text/html'
                assert 'Ведомость сверки' in response.read().decode()
            with urlopen(base+'pdf') as response:
                assert response.headers.get_content_type() == 'application/pdf'
                assert response.read().startswith(b'%PDF')
        finally:
            server.shutdown()
            thread.join()
