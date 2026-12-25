"""Read the project archive and exact object links alongside the text index."""

from collections import Counter
import json
from pathlib import PurePosixPath

from .lookup import Lookup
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
    sources = [entry for entry in json.loads(row['sources'] or '[]') if path and entry.get('path') == path]
    pins = {entry['sha256'] for entry in sources if entry.get('sha256')}
    pinned_hash = next(iter(pins), None)
    doc_id = row['doc_id']
    changed = len(pins) > 1 or bool(doc_id and pinned_hash and pinned_hash != row['sha256'])
    status = 'source_changed' if changed else (row['index_status'] or 'unregistered')
    return dict(register_id=row['register_id'], row_id=row['row_id'], relative_path=path,
                name=str(cells.get('file') or (PurePosixPath(path).name if path else row['row_id'])),
                designation=cells.get('designation'), stage=cells.get('design_stage'),
                section=cells.get('section'), revision_status=row['revision_status'],
                index_status=status, doc_id=None if changed else doc_id, sha256=None if changed else row['sha256'],
                extension=row['extension'], page_count=row['page_count'],
                scope_status=cells.get('scope_status'),
                parties={k: cells[k] for role in ('issuer', 'general_designer', 'sent_by',
                                                   'addressed_to', 'work_release')
                         for k in (role, role + '_id') if cells.get(k)},
                pinned_sha256=None if changed else pinned_hash,
                source_page=next((s['page'] for s in sources if type(s.get('page')) is int and s['page']>0), None))


_DOCUMENT_COLUMNS = 'd.doc_id,d.sha256,d.extension,d.index_status,d.revision_status,d.page_count'


def search_archive(workspace, project_id, query, offset=0, limit=20):
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 500:
        raise ValueError('Запрос должен содержать от 1 до 500 символов')
    number(offset, 'offset'); number(limit, 'limit', 1, 50)
    query = query.strip().casefold()
    terms = query.split()
    lookup = Lookup(query)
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
                quality = lookup.rank(f'{name} {designation} {path}')
                if quality is None:
                    continue
                if query in {designation, name, PurePosixPath(name).stem}:
                    rank = 0
                elif all(term in f'{name} {designation}' for term in terms):
                    rank = 1
                else:
                    rank = 2
                matches.append((rank + 3 * max(0, quality-1), path, item))
    matches.sort(key=lambda result: result[:2])
    items = [item for _, _, item in matches[offset:offset+limit]]
    return dict(items=items, total=len(matches), next_offset=offset+limit if offset+limit<len(matches) else None)


def object_document_items(workspace, project_id, object_id, *, include_models=False):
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
        if include_models and has_links:
            model_fields = _register_fields(db, 'bim-models')
            rows = db.execute(f'''select r.register_id,r.row_id,r.cells,r.sources,r.source_path as relative_path,{_DOCUMENT_COLUMNS}
                from project_register_links e join project_register_rows r on r.register_id=e.left_register and r.row_id=e.left_row
                left join documents d on d.relative_path=r.source_path
                where e.left_register='bim-models' and e.right_register='objects' and e.right_row=?''', (object_id,))
            for row in rows:
                item = _source(row, model_fields)
                key = item['relative_path'] or (item['register_id'], item['row_id'])
                items.setdefault(key, item)['model_id'] = item['row_id']
        if db.execute("select 1 from sqlite_master where name='review_tasks'").fetchone():
            rows = db.execute(f'''select r.register_id,r.row_id,r.cells,r.sources,d.relative_path,{_DOCUMENT_COLUMNS},
                    refs.page,refs.hash
                from documents d join (
                    select distinct json_extract(s.value,'$.doc_id') as doc_id,
                        json_extract(s.value,'$.page_number') as page, json_extract(s.value,'$.sha256') as hash
                    from review_tasks t join json_each(t.payload,'$.units') u join json_each(u.value,'$.sources') s
                    where json_extract(t.payload,'$.object_id')=? and t.revision=(
                        select max(head.revision) from review_tasks head where head.task_id=t.task_id)
                ) refs on d.doc_id=refs.doc_id
                left join project_register_rows r on r.register_id='documents' and r.source_path=d.relative_path
                order by refs.page,r.position''', (object_id,))
            for row in rows:
                item = _source(row, fields)
                previous = items.get(item['relative_path'])
                if row['hash'] and row['hash'] != row['sha256']:
                    if previous is None:
                        item.update(doc_id=None,sha256=None,index_status='source_changed',linked_by_review=True)
                        items[item['relative_path']] = item
                    continue
                if previous is not None and not (previous.get('linked_by_review') and previous['index_status']=='source_changed'):
                    item = previous
                else:
                    item['linked_by_review'] = True
                if type(row['page']) is int and row['page']>0 and item['sha256']:
                    pages = item.setdefault('review_pages', [])
                    if row['page'] not in pages:
                        pages.append(row['page'])
                items[item['relative_path']] = item
    return list(items.values())


def object_documents(workspace, project_id, object_id, status='', offset=0, limit=20):
    number(offset, 'offset'); number(limit, 'limit', 1, 50)
    items = object_document_items(workspace, project_id, object_id)
    counts = Counter(item['index_status'] for item in items)
    selected = [item for item in items if not status or item['index_status']==status]
    selected.sort(key=lambda item: (item['stage'] not in {'ПД', 'РД'}, not item['name'].casefold().endswith('.pdf'),
                                    str(item['stage'] or ''), item['name'].casefold()))
    return dict(items=selected[offset:offset+limit], counts=dict(counts), linked=len(items), total=len(selected),
                next_offset=offset+limit if offset+limit<len(selected) else None)
