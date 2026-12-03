"""One read-only file index and evidence-based working-drawing comparisons."""

from collections import Counter, defaultdict
import json
import os
from pathlib import Path, PurePosixPath
import re

from .core import connection, digest, encode, file_revision
from .design_navigation import TITLE_BLOCK_PROFILE, path_hints
from .file_register_pdf import inspect_pdf, sheet_number, sheet_tokens
from .ingest import source_files
from .pdf_source import PDF_LOCK

READER = f'file-register-v1.2:{TITLE_BLOCK_PROFILE}'
MAX_PDF_BYTES = 64 * 1024**2
FORMATS = {
    'drawings': {'.dwg', '.dxf', '.dgn', '.cdw'},
    'pdf': {'.pdf'},
    'models': {'.rvt', '.rfa', '.ifc', '.ifczip', '.nwd', '.nwc', '.nwf', '.rnp'},
    'tables': {'.xls', '.xlsx', '.xlsm', '.ods', '.csv', '.tsv'},
    'text': {'.doc', '.docx', '.odt', '.rtf', '.txt', '.md'},
    'estimates': {'.gsfx', '.gsf', '.gge'},
    'images': {'.jpg', '.jpeg', '.png', '.tif', '.tiff', '.bmp'},
    'archives': {'.zip', '.rar', '.7z'},
    'support': {'.dwl', '.dwl2', '.bak', '.tmp', '.log', '.shx', '.lin', '.ctb', '.stb', '.dst', '.db'},
}
FILE_TYPE = {ext: kind for kind, extensions in FORMATS.items() for ext in extensions}
FOLDER_LABEL = 'Без раздела'
COMMON_BUILDING = 'Общие документы'
COMMON_STAGE = 'Без этапа'
SQL = '''create table if not exists file_register_pdfs(
    doc_id text primary key, reader text not null, source_stamp text not null, payload text not null)'''
BUILDINGS_SQL = '''create table if not exists file_register_building_folders(
    folder text primary key, building text not null, section text not null, stage text not null)'''
DRAWING_SUFFIX = re.compile(r'[ _](\d{1,4}(?:\.\d{1,3})?)_(\d{2})$')
DRAWING_PREFIX = re.compile(r'^(\d{1,4}(?:[.\-]\d{1,3})?[а-яa-z]?)[ _]+[^\d]', re.I)
CODE_LETTERS = str.maketrans('АВЕКМНОРСТУХ', 'ABEKMHOPCTYX')


def canonical_code(value):
    compact = re.sub(r'\s+', '', value.upper().translate(CODE_LETTERS))
    return re.sub(r'[./_\\\-–—]+', '.', compact).strip('.')


def file_label(path):
    parts = PurePosixPath(path.replace('\\', '/')).parts
    return parts[0] if len(parts) > 1 else FOLDER_LABEL


def drawing_hints(filename):
    stem = PurePosixPath(filename).stem
    if match := DRAWING_SUFFIX.search(stem):
        return sheet_number(match[1]), match[2]
    if match := DRAWING_PREFIX.search(stem):
        return sheet_number(match[1]), None
    return None, None


def file_revisions(row, data):
    result = []
    seen = set()
    hints = [h for h in path_hints(PurePosixPath(row['relative_path']).name)
             if h['field'] in {'document_version', 'change_number', 'filename_date'}]
    if row['type'] == 'drawings' and (code := drawing_hints(PurePosixPath(row['relative_path']).name)[1]):
        hints.append(dict(field='filename_suffix', value=code))
    for hint in hints:
        result.append(dict(field=hint['field'], value=hint['value'], source='filename'))
    for page in data.get('pages', []):
        for hint in page['revisions']:
            key = hint['field'], hint['value']
            if key not in seen:
                seen.add(key)
                result.append(dict(field=hint['field'], value=hint['value'], source='stamp', page=page['page'], bbox=hint['bbox']))
    return result


def evidence(doc, page=None):
    return dict(doc_id=doc['doc_id'], path=doc['relative_path'], sha256=doc['sha256'], page=page,
                section=doc['section'], building=doc.get('building',''), stage=doc.get('stage',''))


def tally(rows, field):
    return dict(sorted(Counter(row[field] for row in rows).items(), key=lambda item: (-item[1], item[0])))


def document_roles(row):
    if row['type'] in {'support', 'archives', 'images'}:
        return []
    roles = {h['value'] for h in path_hints(PurePosixPath(row['relative_path']).name) if h['field']=='role'}
    if any(entry['kind']=='sheets' for entry in row.get('pdf', {}).get('rows', [])):
        roles.add('drawing_set')
    if row['type']=='estimates':
        roles.add('estimate')
    return sorted(roles)


def map_scope(row):
    return row.get('stage',''), row.get('building',''), row['section']


def within_scope(row, section, building, stage):
    row_stage, row_building, row_section = map_scope(row)
    return ((not section or row_section==section) and
            (not building or (row_building or COMMON_BUILDING)==building) and
            (not stage or (row_stage or COMMON_STAGE)==stage))


def summarize_buildings(docs):
    groups = defaultdict(list)
    for doc in docs:
        groups[doc['building'] or COMMON_BUILDING].append(doc)
    return [dict(name=name, files=len(members), sections=tally(members,'section'))
            for name, members in sorted(groups.items())]


class FileRegister:
    def __init__(self, workspace, project_id):
        self.workspace = workspace
        self.project_id = project_id
        self.db_path = workspace.db_path(project_id)

    def building_folders(self):
        with connection(self.db_path, readonly=True) as db:
            if not db.execute("select 1 from sqlite_master where name='file_register_building_folders'").fetchone():
                return []
            return [dict(row) for row in db.execute('select * from file_register_building_folders order by length(folder) desc, folder')]

    def set_building_folder(self, folder, building='', section='', stage=''):
        folder = folder.strip().replace('\\', '/').rstrip('/')
        building, section, stage = building.strip(), section.strip(), stage.strip()
        if (not folder or len(folder)>500 or max(map(len,(building,section,stage)))>100 or
                any(part in {'', '.', '..'} for part in folder.split('/')) or
                building==COMMON_BUILDING or stage==COMMON_STAGE or
                any(ord(char)<32 for char in folder+building+section+stage)):
            raise ValueError('Укажите папку проекта и название здания или этапа')
        with connection(self.db_path) as db:
            db.execute(BUILDINGS_SQL)
            if not (building or stage):
                db.execute('delete from file_register_building_folders where folder=?', (folder,))
                return dict(folder=folder, building='', section='', stage='')
        docs = self.snapshot()
        self.include_folder_files(docs)
        if not any(row['relative_path'].startswith(folder + '/') for row in docs):
            raise ValueError('Папка не найдена в реестре проекта')
        with connection(self.db_path) as db:
            db.execute('insert or replace into file_register_building_folders values (?,?,?,?)',
                       (folder, building, section, stage))
        return dict(folder=folder, building=building, section=section, stage=stage)

    def assign_buildings(self, docs, rules):
        for doc in docs:
            path = doc['relative_path'].replace('\\', '/')
            matching = [rule for rule in rules if path.startswith(rule['folder'] + '/')]
            doc['building'] = next((rule['building'] for rule in matching if rule['building']), '')
            doc['stage'] = next((rule['stage'] for rule in matching if rule['stage']), '')
            if matching:
                nearest = matching[0]
                doc['section'] = nearest['section'] or file_label(path[len(nearest['folder'])+1:])

    def snapshot(self):
        with connection(self.db_path, readonly=True) as db:
            rows = [dict(row) for row in db.execute('select * from documents order by casefold(relative_path),doc_id')]
            exists = db.execute("select 1 from sqlite_master where name='file_register_pdfs'").fetchone()
            cache = {r['doc_id']: r for r in db.execute('select * from file_register_pdfs where reader=?', (READER,))} if exists else {}
            for row in rows:
                row['section'] = file_label(row['relative_path'])
                row['type'] = FILE_TYPE.get(row['extension'].casefold(), 'other')
                cached = cache.get(row['doc_id'])
                row['pdf_state'] = 'pending' if row['type']=='pdf' else None
                if not cached:
                    continue
                stamp, saved = json.loads(cached['source_stamp']), json.loads(cached['payload'])
                try:
                    _, source = self.workspace.source_record(self.project_id, row['doc_id'], _db=db)
                    current = list(file_revision(source.stat()))
                except (OSError, ValueError):
                    current = None
                if stamp != current or row['sha256'] != saved['registered_sha256']:
                    row['pdf_state'] = 'stale'
                else:
                    row['pdf_state'] = saved['status']
                    row['pdf'] = saved
        return rows

    def include_folder_files(self, docs):
        root = Path(self.workspace.project(self.project_id)['source_root'])
        paths = {os.path.normcase(row['relative_path']) for row in docs}
        try:
            for path in source_files(root):
                relative = path.relative_to(root).as_posix()
                if os.path.normcase(relative) in paths:
                    continue
                try:
                    size = path.stat().st_size
                except FileNotFoundError:
                    continue
                extension = path.suffix.casefold()
                kind = FILE_TYPE.get(extension, 'other')
                docs.append(dict(doc_id=None, sha256=None, relative_path=relative, extension=extension, type=kind,
                                 section=file_label(relative), original_path=str(path), size_bytes=size,
                                 pdf_state='unregistered' if kind=='pdf' else None))
        except OSError:
            return False
        docs.sort(key=lambda row: row['relative_path'].casefold())
        return True

    def scan(self, section='', limit=8, retry_failed=False, building='', stage=''):
        if type(limit) is not int or not 1 <= limit <= 8 or type(retry_failed) is not bool:
            raise ValueError('Одна сверка читает до восьми PDF')
        rows = self.snapshot()
        rules = self.building_folders()
        if section or building or stage:
            self.include_folder_files(rows)
        self.assign_buildings(rows, rules)
        scoped = [r for r in rows if within_scope(r,section,building,stage)]
        if (section or building or stage) and not scoped:
            raise ValueError('Неизвестный этап, здание или раздел')
        pdfs = [r for r in scoped if r['type']=='pdf' and r['doc_id'] is not None]
        pending = [r for r in pdfs if r['pdf_state'] in {'pending','stale'} or (retry_failed and r['pdf_state']=='failed')]
        results = []
        for row in pending[:limit]:
            doc_id = row['doc_id']
            try:
                _, path = self.workspace.source_record(self.project_id, doc_id)
                stat = path.stat()
            except (OSError, ValueError):
                stat = None
            stamp = list(file_revision(stat)) if stat else None
            try:
                if stat is None:
                    raise ValueError('Оригинал PDF недоступен')
                if not 0 < stat.st_size <= MAX_PDF_BYTES:
                    raise ValueError('Для сверки доступны PDF до 64 МиБ')
                if (stat.st_size, stat.st_mtime_ns) != (row['size_bytes'], row['mtime_ns']):
                    raise ValueError('PDF изменился. Обновите регистрацию файла в проекте')
                initial = digest(path)
                if row['sha256'] and initial != row['sha256']:
                    raise ValueError('PDF изменился. Обновите регистрацию файла в проекте')
                with PDF_LOCK:
                    data = inspect_pdf(path)
                if digest(path) != initial or list(file_revision(path.stat())) != stamp:
                    raise ValueError('PDF менялся во время сверки')
                saved = dict(status='read', sha256=initial, **data)
            except (OSError, ValueError, RuntimeError) as error:
                saved = dict(status='failed', reason=str(error)[:250])
            saved['registered_sha256'] = row['sha256']
            with connection(self.db_path) as db:
                db.execute(SQL)
                current = db.execute('select sha256,size_bytes,mtime_ns from documents where doc_id=?', (doc_id,)).fetchone()
                if current is None or tuple(current) != (row['sha256'], row['size_bytes'], row['mtime_ns']):
                    results.append(dict(doc_id=doc_id, status='changed'))
                    continue
                db.execute('insert or replace into file_register_pdfs values (?,?,?,?)', (doc_id, READER, encode(stamp), encode(saved)))
            results.append(dict(doc_id=doc_id, status=saved['status']))
        return dict(project_id=self.project_id, processed=results, remaining=max(0, len(pending)-limit))

    def rows(self, section='', kind='overview', query='', file_type='', offset=0, limit=40, building='', stage='', sort=''):
        if (kind not in {'overview','files','checks','links'} or len(query)>250 or len(section)>300
                or max(len(building),len(stage))>100 or sort not in {'','documents'}):
            raise ValueError('Некорректный фильтр реестра')
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 80:
            raise ValueError('Допустимо от 1 до 80 строк')
        docs = self.snapshot()
        folder_available = self.include_folder_files(docs)
        rules = self.building_folders()
        self.assign_buildings(docs, rules)
        stages = defaultdict(list)
        for doc in docs:
            stages[doc['stage'] or COMMON_STAGE].append(doc)
        stage_docs = stages.get(stage,[]) if stage else docs
        building_docs = [doc for doc in stage_docs if within_scope(doc,'',building,'')]
        groups = defaultdict(list)
        for doc in building_docs:
            groups[doc['section']].append(doc)
        if (stage or building or section) and (not building_docs or (section and section not in groups)):
            raise ValueError('Неизвестный этап, здание или раздел')
        scoped = groups[section] if section else building_docs
        if kind=='overview':
            all_comparisons = list(compare_registers(docs, ''))
            comparisons = [c for c in all_comparisons if within_scope(c['source'],section,building,stage)]
            relation_counts = Counter(
                (*map_scope(c['source']), *target, c['relation'])
                for c in comparisons if c['relation'] != 'sheets'
                for target in c['target_groups'] if target != map_scope(c['source'])
            )
            summary = []
            result_counts = Counter((c['source']['section'], c['status']) for c in all_comparisons if c['relation']=='sheets'
                                    and within_scope(c['source'],'',building,stage))
            for name, members in groups.items():
                tiers = Counter(d['pdf_state'] for d in members if d['type']=='pdf')
                verified_rows = sum(n for (sec, _), n in result_counts.items() if sec==name)
                summary.append(dict(name=name, files=len(members), types=tally(members, 'type'), pdf=dict(tiers),
                                    declared_sheets=verified_rows, missing=result_counts[name,'not_found']))
            summary.sort(key=lambda s: (s['name']==FOLDER_LABEL, s['name'].casefold()))
            roles = Counter(role for row in scoped for role in document_roles(row))
            folders = sorted({folder for doc in docs for folder in
                              (parent.as_posix() for parent in PurePosixPath(doc['relative_path']).parents)
                              if folder!='.'}, key=str.casefold)
            return dict(project_id=self.project_id, section=section, building=building, stage=stage, sections=summary,
                        buildings=summarize_buildings(stage_docs), building_folders=rules, folders=folders,
                        stages=[dict(name=name, files=len(members), buildings=summarize_buildings(members))
                                for name, members in sorted(stages.items())], types=tally(scoped,'type'),
                        formats=tally(scoped,'extension'), roles=dict(roles.most_common()), files=len(scoped),
                        unregistered=sum(d['doc_id'] is None for d in scoped), folder_available=folder_available,
                        pdf=tally([d for d in scoped if d['type']=='pdf'],'pdf_state'),
                        registers=sum(bool(d.get('pdf',{}).get('rows')) for d in scoped),
                        unparsed_register_pages=sum(len(d.get('pdf',{}).get('register_errors',[])) for d in scoped),
                        unread_pdf_pages=sum(d.get('pdf',{}).get('unread_pages',0) for d in scoped),
                        checks=tally([c for c in comparisons if c['relation']=='sheets'],'status'), links=len(comparisons),
                        section_links=[dict(source=a,target=b,relation=rel,count=count,
                                            **({'source_stage':phase} if phase else {}),
                                            **({'target_stage':next_phase} if next_phase else {}),
                                            **({'source_building':src} if src else {}),
                                            **({'target_building':dst} if dst else {}))
                                       for (phase,src,a,next_phase,dst,b,rel),count in sorted(relation_counts.items())])
        term = query.strip().casefold()
        if kind=='files':
            entries = [d for d in scoped if term in d['relative_path'].casefold() and
                       (not file_type or d['type']==file_type or
                        (file_type.startswith('role:') and file_type[5:] in document_roles(d)))]
            if sort=='documents':
                entries.sort(key=lambda doc: doc['type']=='support')
            items = [self.file_row(d) for d in entries[offset:offset+limit]]
        else:
            entries = [c for c in compare_registers(docs,section,building,stage) if (kind=='links' or c['relation']=='sheets')
                       and (not file_type or c['status']==file_type)
                       and term in ' '.join((c['literal'],c['title'],c['source']['path'],c.get('key') or '')).casefold()]
            items = entries[offset:offset+limit]
        return dict(project_id=self.project_id, section=section, building=building, stage=stage, items=items, total=len(entries),
                    next_offset=offset+limit if offset+limit<len(entries) else None)

    def file_row(self, row):
        saved = row.get('pdf', {})
        path = row.get('original_path')
        available = bool(path) and Path(path).is_file()
        if row['doc_id'] is not None:
            with connection(self.db_path, readonly=True) as db:
                try:
                    _, source = self.workspace.source_record(self.project_id, row['doc_id'], _db=db)
                    path, available = str(source), source.is_file()
                except (OSError, ValueError):
                    path, available = None, False
        return {**evidence(row), 'original_path': path, 'available': available, 'type': row['type'], 'extension': row['extension'],
                'size_bytes': row['size_bytes'], 'roles': document_roles(row),
                'text_source': {'doc_id': row['doc_id'], 'sha256': row['sha256'],
                                'parser_revision': row['parser_revision'], 'page_number': 1}
                if row.get('index_status')=='text_indexed' else None,
                'index_status': row.get('index_status'),
                'pdf_state': row['pdf_state'], 'pdf_reason': saved.get('reason'),
                'revisions': file_revisions(row,saved)[:24], 'stamped_sheets': sum(bool(p['sheet']) for p in saved.get('pages',[])),
                'unread_pages': saved.get('unread_pages'), 'unparsed_register_pages': len(saved.get('register_errors',[]))}


def compare_registers(docs, section, building='', stage=''):
    by_doc, by_code, by_name, codes = defaultdict(dict), defaultdict(list), defaultdict(list), defaultdict(list)
    for doc in docs:
        name = PurePosixPath(doc['relative_path']).name
        doc_scope = map_scope(doc)
        if doc['type'] != 'support':
            codes[canonical_code(PurePosixPath(name).stem)].append(evidence(doc))
        if doc['type']=='drawings' and (sheet := drawing_hints(name)[0]):
            by_name[(*doc_scope,sheet)].append(evidence(doc))
        for p in doc.get('pdf',{}).get('pages',[]):
            proof = evidence(doc,p['page']) | dict(designation=p['designation'])
            if p['sheet']:
                by_doc[doc['doc_id']].setdefault(p['sheet'], []).append(proof)
            if p['designation']:
                code = canonical_code(p['designation'])
                if p['sheet']:
                    by_code[(*doc_scope,code,p['sheet'])].append(proof)
                if not any(x['doc_id']==doc['doc_id'] for x in codes[code]):
                    codes[code].append(proof)
    for doc in docs:
        doc_scope = map_scope(doc)
        if not within_scope(doc,section,building,stage):
            continue
        for row in doc.get('pdf',{}).get('rows',[]):
            relation, literal = row['kind'], row['literal']
            source = evidence(doc,row['page']) | dict(row=row['row'], table=row['table'], designation=row['designation'])
            base = dict(relation=relation, literal=literal, title=row['title'], note=row['note'], source=source)
            if relation=='sheets':
                local = by_doc[doc['doc_id']]
                code = canonical_code(row['designation'] or '')
                for key in sheet_tokens(literal,local):
                    local_matches = local.get(key, [])
                    same_file = [p for p in local_matches if not code or not p['designation'] or canonical_code(p['designation'])==code]
                    stamped = same_file or (by_code.get((*doc_scope,code,key)) if code else None)
                    candidate = by_name.get((*doc_scope,key),[])
                    ambiguous = not code and len({canonical_code(p['designation']) for p in local_matches if p['designation']})>1
                    if not key:
                        status, matches = 'unread_identifier', []
                    elif stamped and not ambiguous:
                        status, matches = 'matched', stamped
                    elif local_matches:
                        status, matches = 'designation_conflict', local_matches
                    elif candidate:
                        status, matches = 'name_candidate', candidate
                    else:
                        status, matches = 'not_found', []
                    yield dict(**base,key=key,status=status,targets=matches[:8],target_count=len(matches))
            else:
                matches = {m['doc_id'] or m['path']:m for m in codes.get(canonical_code(literal),[])}
                targets = list(matches.values())
                status = 'code_candidate' if targets else 'external_reference' if relation=='references' else 'not_found'
                yield dict(**base,key=literal,status=status,targets=targets[:8],target_count=len(targets),
                           target_groups=sorted({map_scope(target) for target in targets}))
