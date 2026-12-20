from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pymupdf
import pytest

from uvyazka.core import Workspace, connection
from uvyazka.ingest import scan
from uvyazka.project_document_navigation import object_documents, search_archive
from uvyazka.project_library import library
from uvyazka.project_registers import ProjectRegisters
from uvyazka.review_work import ReviewWork
from uvyazka.semantic_search import SemanticSearch


def write_pdf(path: Path, text: str, pages: int = 1):
    with pymupdf.open() as pdf:
        for _ in range(pages):
            pdf.new_page().insert_text((72, 72), text)
        pdf.save(path)


@pytest.fixture
def test_root():
    with TemporaryDirectory() as folder:
        yield Path(folder)


def test_archive_search_and_review_from_an_object(test_root):
    tmp_path = test_root
    originals = tmp_path / 'sources'
    originals.mkdir()
    design = originals / 'design.pdf'
    write_pdf(design, 'Cooling plant main dossier', pages=6)
    write_pdf(originals / 'design-annex.pdf', 'Cooling plant annex')
    workspace = Workspace(tmp_path / 'state')
    workspace.create_project('p', 'Test', originals)
    scan(workspace, 'p')
    register = ProjectRegisters(workspace, 'p')
    register.save('objects', 'Objects', [{'id': 'object', 'label': 'Object'}],
                  [{'id': 'plant', 'cells': ['Cooling plant']}, {'id': 'other', 'cells': ['Other']}])
    fields = [{'id': field, 'label': field} for field in ('file', 'object_id', 'designation', 'design_stage')]
    register.save('documents', 'Archive', fields, [
        {'id': 'main', 'cells': ['design.pdf', None, 'P-12', 'ПД'], 'source_path': 'design.pdf'},
        {'id': 'working', 'cells': ['working.pdf', 'plant', 'R-40', 'РД'], 'source_path': 'working.pdf'},
    ])
    register.replace_links('documents', 'objects', [{'left_row': 'main', 'right_row': 'plant', 'basis': 'sheet title'}])
    coverage = object_documents(workspace, 'p', 'plant')
    assert coverage['counts'] == {'text_indexed': 1, 'unregistered': 1}
    assert object_documents(workspace, 'p', 'plant', 'unregistered')['items'][0]['row_id'] == 'working'
    assert object_documents(workspace, 'p', 'other')['linked'] == 0
    result = search_archive(workspace, 'p', 'design', limit=1)
    assert result['total'] == 2 and result['items'][0]['row_id'] == 'main'
    annex = search_archive(workspace, 'p', 'design', offset=result['next_offset'])['items'][0]
    assert annex['name'] == 'design-annex.pdf'
    assert search_archive(workspace, 'p', 'p-12')['items'][0]['name'] == 'design.pdf'
    assert search_archive(workspace, 'p', 'r-40')['items'][0]['index_status'] == 'unregistered'
    hits = SemanticSearch(workspace, 'p').search('cooling', mode='literal', limit=2, diversify=True)['results']
    assert {hit['relative_path'] for hit in hits} == {'design.pdf', 'design-annex.pdf'}

    doc = result['items'][0]
    anchor = {key: doc[key] for key in ('doc_id', 'sha256')}
    anchor['page_number'] = 1
    annex_anchor = {key: annex[key] for key in ('doc_id', 'sha256')}
    work = ReviewWork(workspace, 'p')
    units = [{'id': 'check', 'title': 'Read sheet', 'sources': [anchor, annex_anchor]}]
    with pytest.raises(ValueError, match='Объект не найден'):
        work.create('missing', 'Review', 'Sheet 1', units, 'missing-review', object_id='missing')
    work.create('task', 'Review', 'Sheet 1', units, 'create-review', object_id='plant')
    assert work.get(object_id='other')['total'] == 0
    sources_from_review = [item['name'] for item in object_documents(workspace, 'p', 'plant')['items']
                           if item.get('linked_by_review')]
    assert sources_from_review == ['design-annex.pdf']
    files = {f["name"]:f for f in library(workspace,"p","plant")["items"]}
    assert files["design.pdf"]["review_pages"] == [1]
    assert files["design.pdf"]["pdf"] == "original"
    assert "pdf" not in files["working.pdf"]
    assert register.record("documents","working")["plan_objects"] == [{"id":"plant","name":"Cooling plant"}]
    assert register.record("documents","main")["plan_objects"] == [{"id":"plant","name":"Cooling plant"}]
    args = ('task', 'check', 'question', 'Need working drawing.', 1, 'complete-review')
    with patch.object(work, 'validate_result', side_effect=ValueError('forced rollback')):
        with pytest.raises(ValueError, match='forced rollback'):
            work.conclude(*args)
    with connection(work.path, readonly=True) as db:
        assert db.execute('select count(*) from structure_analyses').fetchone()[0] == 0
    receipt = work.conclude(*args)
    assert receipt == work.conclude(*args)
    task = work.get('task', object_id='plant')
    assert task['outcomes']['question'] == 1 and task['revision'] == 2
    assert task['source_documents'][doc['doc_id']]['relative_path'] == 'design.pdf'
    pinned = task['units'][0]['result']
    analysis = work.analyses.read(pinned['analysis_id'], reader=pinned['reader'], revision=pinned['revision'])
    assert analysis['items'][0]['dependencies'][0]['source']['page_number'] == 1
    design.unlink()
    write_pdf(design, 'Cooling plant revised')
    scan(workspace, 'p')
    assert work.get('task')['counts']['needs_recheck'] == 1
    assert work.get('task', revision=1)['units'][0]['result'] is None
