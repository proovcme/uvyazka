"""Shared, source-pinned equipment comparison for the desktop and MCP."""

from collections import Counter
import json

from .core import connection, encode, now
from .document_tables import bounded, fingerprint
from .equipment_comparison import FIELDS, PROFILES, ROLES, compare_equipment, extract_equipment
from .project_document_navigation import object_document_items


REVISION = 'equipment-kit-v1'
MAX_PAGES = 12
MAX_PAGE_CHARS = 100_000
SQL = '''create table if not exists equipment_kit_runs (
    run_id text primary key, object_id text not null, created_at text not null, payload text not null);
create index if not exists equipment_kit_by_object on equipment_kit_runs(object_id,created_at desc);'''


class EquipmentKit:
    def __init__(self, workspace, project_id):
        self.workspace = workspace
        self.project_id = project_id
        self.path = workspace.db_path(project_id)

    def _documents(self, object_id):
        if not isinstance(object_id,str) or not object_id.strip() or len(object_id)>250:
            raise ValueError('Укажите код объекта из реестра проекта')
        return {item['doc_id']: item for item in object_document_items(self.workspace, self.project_id, object_id)
                if item['extension']=='.pdf' and item['doc_id'] and item['sha256']}

    def _read_spec(self, db, selected, documents):
        if not isinstance(selected, dict) or set(selected) != {'doc_id', 'sha256', 'pages'}:
            raise ValueError('Укажите документ, его версию и страницы PDF')
        doc_id, pages = selected['doc_id'], selected['pages']
        if not isinstance(doc_id, str) or doc_id not in documents:
            raise ValueError('Выберите зарегистрированный PDF из документов объекта')
        record, _ = self.workspace.source_record(self.project_id, doc_id, _db=db)
        if selected['sha256'] != record['sha256'] or self.workspace.source_state(
            self.project_id, doc_id, full_hash=True, _db=db
        )['status'] != 'content_hash_matches':
            raise ValueError('Оригинал изменился или недоступен. Обновите источники комплекта')
        if (not isinstance(pages, list) or not 1<=len(pages)<=MAX_PAGES
            or any(type(page) is not int or not 1<=page<=(record['page_count'] or 0) for page in pages)
            or len(pages)!=len(set(pages))):
            raise ValueError(f'Укажите от 1 до {MAX_PAGES} разных физических страниц выбранного PDF')
        return dict(doc_id=doc_id, sha256=record['sha256'], parser_revision=record['parser_revision'],
                    relative_path=record['relative_path'], name=documents[doc_id]['name'], pages=sorted(pages))

    def _read_pages(self, db, source, profile):
        coverage, observations = [], []
        for page in source['pages']:
            excerpt_source = {key:source[key] for key in ('doc_id','sha256','parser_revision','relative_path','name')}
            excerpt_source['page_number'] = page
            row = db.execute('''select text,locator from pages where doc_id=? and sha256=? and parser_revision=? and page_number=?''',
                             (source['doc_id'],source['sha256'],source['parser_revision'],page)).fetchone()
            if not row or not row['text'].strip():
                coverage.append(dict(page_number=page,status='unread'))
                continue
            locator = json.loads(row['locator'])
            ocr = locator.get('extraction_method') == 'ocr'
            excerpt_source['ocr'] = ocr
            extracted = extract_equipment(profile, row['text'][:MAX_PAGE_CHARS], excerpt_source)
            observations.extend(extracted)
            coverage.append(dict(page_number=page,status='ocr' if ocr else 'text',observations=len(extracted),
                                 truncated=len(row['text'])>MAX_PAGE_CHARS))
        return coverage, observations

    def run(self, object_id, profile, sources):
        if not isinstance(profile,str) or profile not in PROFILES:
            raise ValueError('Выберите группу оборудования из списка')
        if not isinstance(sources,dict) or set(sources) != set(ROLES):
            raise ValueError('Выберите отдельно источники ПД, РД и утверждённого ТЗ')
        documents = self._documents(object_id)
        with connection(self.path, readonly=True) as db:
            db.execute('begin')
            selected = {role:self._read_spec(db,sources[role],documents) for role in ROLES}
            if len({item['sha256'] for item in selected.values()}) != len(ROLES):
                raise ValueError('Для ПД, РД и ТЗ нужны три разных источника')
            coverage, observations = {}, {}
            for role, source in selected.items():
                coverage[role], observations[role] = self._read_pages(db,source,profile)
        comparisons = compare_equipment(observations)
        counts = Counter(item['status'] for item in comparisons)
        report = dict(project_id=self.project_id, object_id=object_id, profile=profile, sources=selected,
                      method=REVISION, coverage=coverage, items=comparisons,
                      counts={key:counts[key] for key in ('discrepancy','ambiguous','missing','match')})
        run_id = fingerprint(report)
        report.update(run_id=run_id, created_at=now())
        bounded(report)
        with connection(self.path) as db:
            db.executescript(SQL)
            db.execute('insert or ignore into equipment_kit_runs values(?,?,?,?)',
                       (run_id,object_id,report['created_at'],encode(report)))
            payload = db.execute('select payload from equipment_kit_runs where run_id=?',(run_id,)).fetchone()[0]
        return json.loads(payload)

    def get(self, object_id, run_id=None):
        documents = self._documents(object_id)
        with connection(self.path, readonly=True) as db:
            table = db.execute("select 1 from sqlite_master where name='equipment_kit_runs'").fetchone()
            row = db.execute('''select payload from equipment_kit_runs where object_id=? and (? is null or run_id=?)
                order by created_at desc,run_id limit 1''',(object_id,run_id,run_id)).fetchone() if table else None
        if run_id is not None and not row:
            raise ValueError('Сверка оборудования не найдена у этого объекта')
        report = json.loads(row[0]) if row else None
        if report:
            for source in report['sources'].values():
                try:
                    record, _ = self.workspace.source_record(self.project_id,source['doc_id'])
                    source['stale'] = (record['sha256']!=source['sha256'] or record['parser_revision']!=source['parser_revision'] or
                                       self.workspace.source_state(self.project_id,source['doc_id'],full_hash=True)['status']!='content_hash_matches')
                except (ValueError,OSError):
                    source['stale'] = True
        available = sorted(documents.values(),key=lambda item:(item['index_status']!='text_indexed',item['name'].casefold()))
        return bounded(dict(project_id=self.project_id, object_id=object_id, latest=report, roles=ROLES, fields=FIELDS,
                            profiles={key:value[0] for key,value in PROFILES.items()}, max_pages=MAX_PAGES,
                            source_count=len(available), documents=available[:300]))
