"""Read the project archive and exact object links alongside the text index."""

from collections import Counter
import json
from pathlib import PurePosixPath

from .core import connection
from .document_tables import number
from .project_registers import _field_keys


def _register_fields(db, register_id):
    if not db.execute("select 1 from sqlite_master where name='project_registers'").fetchone():
        return []
    row = db.execute('select fields from project_registers where id=?', (register_id,)).fetchone()
    return _field_keys(json.loads(row[0])) if row else []


def _source(row, fields):
    cells = dict(zip(fields, json.loads(row['cells']))) if row['cells'] is not None else {}
    path = row['relative_path']
    source = next((entry for entry in json.loads(row['sources'] or '[]') if path and entry.get('path') == path), {})
    pinned_hash = source.get('sha256')
    doc_id = row['doc_id']
    changed = bool(doc_id and pinned_hash and pinned_hash != row['sha256'])
    status = 'source_changed' if changed else (row['index_status'] or 'unregistered')
    return dict(register_id=row['register_id'], row_id=row['row_id'], relative_path=path,
                name=str(cells.get('file') or (PurePosixPath(path).name if path else row['row_id'])),
                designation=cells.get('designation'), stage=cells.get('design_stage'),
                section=cells.get('section'), revision_status=row['revision_status'],
                index_status=status, doc_id=None if changed else doc_id, sha256=None if changed else row['sha256'],
                extension=row['extension'], page_count=row['page_count'],
                source_page=source.get('page'))


_DOCUMENT_COLUMNS = 'd.doc_id,d.sha256,d.extension,d.index_status,d.revision_status,d.page_count'


def search_archive(workspace, project_id, query, offset=0, limit=20):
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 500:
        raise ValueError('Запрос должен содержать от 1 до 500 символов')
    number(offset, 'offset'); number(limit, 'limit', 1, 50)
    query = query.strip().casefold()
    terms = query.split()
    with connection(workspace.db_path(project_id), readonly=True) as db:
        db.execute('begin')
        fields = _register_fields(db, 'documents')
        archive = []
        if fields:
            archive = list(db.execute(f'''select r.register_id,r.row_id,r.cells,r.sources,r.source_path as relative_path,{_DOCUMENT_COLUMNS}
                from project_register_rows r left join documents d on d.relative_path=r.source_path where r.register_id='documents' '''))
        paths = {row['relative_path'] for row in archive if row['relative_path']}
        indexed = db.execute(f'''select null as register_id,null as row_id,null as cells,null as sources,d.relative_path,{_DOCUMENT_COLUMNS}
            from documents d''')
        matches = []
        with_register = ((row, fields) for row in archive)
        without_register = ((row, []) for row in indexed if row['relative_path'] not in paths)
        for rows in (with_register, without_register):
            for row, columns in rows:
                item = _source(row, columns)
                name = item['name'].casefold()
                designation = str(item['designation'] or '').casefold()
                path = (item['relative_path'] or '').casefold()
                if not all(term in f'{name} {designation} {path}' for term in terms):
                    continue
                if query in {designation, name, PurePosixPath(name).stem}:
                    rank = 0
                elif all(term in f'{name} {designation}' for term in terms):
                    rank = 1
                else:
                    rank = 2
                matches.append((rank, path, item))
    matches.sort(key=lambda result: result[:2])
    items = [item for _, _, item in matches[offset:offset+limit]]
    return dict(items=items, total=len(matches), next_offset=offset+limit if offset+limit<len(matches) else None)


def object_documents(workspace, project_id, object_id, status='', offset=0, limit=20):
    number(offset, 'offset'); number(limit, 'limit', 1, 50)
    with connection(workspace.db_path(project_id), readonly=True) as db:
        db.execute('begin')
        if not _register_fields(db, 'objects') or not db.execute(
            "select 1 from project_register_rows where register_id='objects' and row_id=?", (object_id,)
        ).fetchone():
            raise ValueError('Объект не найден в реестре проекта')
        fields = _register_fields(db, 'documents')
        design_fields = _register_fields(db, 'design')
        has_links = db.execute("select 1 from sqlite_master where name='project_register_links'").fetchone()
        items = {}
        if has_links:
            # The register stores each pair in alphabetical order.
            rows = db.execute(f'''select r.register_id,r.row_id,r.cells,r.sources,r.source_path as relative_path,{_DOCUMENT_COLUMNS}
                from project_register_links e join project_register_rows r on r.register_id=e.left_register and r.row_id=e.left_row
                left join documents d on d.relative_path=r.source_path
                where e.right_register='objects' and e.right_row=? and e.left_register in ('documents','design')
                and (r.register_id='documents' or r.source_path is not null)
                order by r.register_id desc,r.position''', (object_id,))
            for row in rows:
                item = _source(row, fields if row['register_id']=='documents' else design_fields)
                items.setdefault(item['relative_path'] or (item['register_id'], item['row_id']), item)
        if 'object_id' in fields:
            # Older archive rows may carry an exact object ID without an explicit relation.
            rows = db.execute(f'''select r.register_id,r.row_id,r.cells,r.sources,r.source_path as relative_path,{_DOCUMENT_COLUMNS}
                from project_register_rows r left join documents d on d.relative_path=r.source_path
                where r.register_id='documents' and json_extract(r.cells,?)=? order by r.position''',
                (f'$[{fields.index("object_id")}]', object_id))
            for row in rows:
                item = _source(row, fields)
                items.setdefault(item['relative_path'] or (item['register_id'], item['row_id']), item)
        if db.execute("select 1 from sqlite_master where name='review_tasks'").fetchone():
            rows = db.execute(f'''select null as register_id,null as row_id,null as cells,null as sources,d.relative_path,{_DOCUMENT_COLUMNS}
                from documents d join (
                    select distinct json_extract(s.value,'$.doc_id') as doc_id
                    from review_tasks t join json_each(t.payload,'$.units') u join json_each(u.value,'$.sources') s
                    where json_extract(t.payload,'$.object_id')=? and t.revision=(
                        select max(head.revision) from review_tasks head where head.task_id=t.task_id)
                ) refs on d.doc_id=refs.doc_id''', (object_id,))
            for row in rows:
                item = _source(row, [])
                item['linked_by_review'] = True
                items.setdefault(item['relative_path'], item)
    counts = Counter(item['index_status'] for item in items.values())
    selected = [item for item in items.values() if not status or item['index_status']==status]
    selected.sort(key=lambda item: (item['stage'] not in {'ПД', 'РД'}, not item['name'].casefold().endswith('.pdf'),
                                    str(item['stage'] or ''), item['name'].casefold()))
    return dict(items=selected[offset:offset+limit], counts=dict(counts), linked=len(items), total=len(selected),
                next_offset=offset+limit if offset+limit<len(selected) else None)
