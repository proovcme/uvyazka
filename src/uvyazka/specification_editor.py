"""Manual specification drafts and extraction into the nine Form 1 columns."""
from contextlib import nullcontext
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, uuid5

from .core import connection, digest, encode, now
from .document_tables import number
from .selection_reports import read_selection_report
from .specification_reconciliation import compare_specifications
from .specification_source import FIELDS, HEADER_PATTERNS, has_value, header_text, word_slots
from .structured_readers import FORMATS, MAX_BYTES, cell, engine, extract, pdf_units, table

MAX_WORKSPACE = 12 * 1024 * 1024
MAX_ROWS = 10000
DRAWING_FIELDS = {
    'designation', 'project', 'building', 'title', 'organization', 'developer',
    'checker', 'normcontrol', 'approver', 'stage',
}
FORM1_BOUNDARIES_MM = (20, 40, 170, 230, 265, 310, 330, 350, 375, 415)
POINTS_PER_MM = 72 / 25.4


def bounded_text(value, limit, *, empty=True):
    return (isinstance(value, str) and len(value) <= limit and (empty or value.strip())
            and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', value))


def valid_source(source):
    return (isinstance(source, dict) and set(source) == {'doc_id', 'sha256', 'file', 'unit', 'table', 'row', 'page'}
            and isinstance(source['doc_id'], str) and re.fullmatch(r'[a-f0-9]{32}', source['doc_id'])
            and isinstance(source['sha256'], str) and re.fullmatch(r'[a-f0-9]{64}', source['sha256'])
            and all(bounded_text(source[k], 1024, empty=False) for k in ('file', 'unit'))
            and all(type(source[k]) is int and source[k] >= 1 for k in ('table', 'row'))
            and (source['page'] is None or (type(source['page']) is int and source['page'] >= 1)))


def validate_rows(rows):
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError('В спецификации допускается до 10 000 строк.')
    for row in rows:
        if not isinstance(row, dict) or set(row) - {'kind', 'cells', 'source', 'issue', 'edited', 'accepted'}:
            raise ValueError('Неверный состав строки.')
        cells = row.get('cells')
        if (row.get('kind') not in ('item', 'section', 'text') or not isinstance(cells, list)
                or len(cells) != len(FIELDS) or any(not bounded_text(value, 5000) for value in cells)):
            raise ValueError('Нужны девять граф формы 1. В одной ячейке допускается до 5000 знаков.')
        if row.get('source') is not None and not valid_source(row['source']):
            raise ValueError('Неверный адрес исходной строки.')
        if 'accepted' in row and (
            not isinstance(row['accepted'], dict) or any(
                not isinstance(key, str) or len(key) != 1 or key not in '12345678' or not valid_source(source)
                for key, source in row['accepted'].items()
            )
        ):
            raise ValueError('Неверный источник принятого значения.')
        if 'issue' in row and not bounded_text(row['issue'], 1000):
            raise ValueError('Неверная пометка о чтении строки.')
        if 'edited' in row and type(row['edited']) is not bool:
            raise ValueError('Неверный признак изменения строки.')


def validate_drafts(drafts):
    if not isinstance(drafts, list) or len(drafts) > 50:
        raise ValueError('В проекте можно сохранить до 50 спецификаций.')
    ids = set()
    for draft in drafts:
        if not isinstance(draft, dict) or set(draft) != {'id', 'name', 'drawing', 'rows'}:
            raise ValueError('Неверный состав спецификации.')
        key, name, drawing, rows = (draft[k] for k in ('id', 'name', 'drawing', 'rows'))
        if not isinstance(key, str) or not re.fullmatch(r'[a-f0-9-]{32,36}', key) or key in ids:
            raise ValueError('Повтор или неверный идентификатор спецификации.')
        ids.add(key)
        if not bounded_text(name, 180, empty=False) or not isinstance(drawing, dict) or set(drawing) != DRAWING_FIELDS:
            raise ValueError('Проверьте имя и реквизиты спецификации.')
        if any(not bounded_text(value, 300) for value in drawing.values()):
            raise ValueError('Реквизит спецификации превышает 300 знаков или содержит недопустимый символ.')
        validate_rows(rows)


def _header(row, word):
    slots = word_slots(row) if word else row
    fields = {}
    for index, cell in enumerate(slots):
        if not has_value(cell) or cell['state'] == 'formula':
            continue
        text = header_text(re.sub(r'(?<=изме)-\s*(?=рения)', '', cell['text']))
        field = next((key for key, pattern in HEADER_PATTERNS.items() if pattern.fullmatch(text)), None)
        if field in fields:
            return None
        if field:
            fields[field] = (index, cell['column'])
    return (fields, len(slots)) if {'name', 'unit', 'quantity'} <= fields.keys() else None


def _form1_pdf_table(page, page_number):
    """Read the Form 1 grid above the stamps when its header geometry matches."""
    import pymupdf

    mm = POINTS_PER_MM
    if abs(page.rect.width / mm - 420) > .5 or abs(page.rect.height / mm - 297) > .5:
        return None
    xs = [x * mm for x in FORM1_BOUNDARIES_MM]
    top, header_bottom, limit = 5 * mm, 37 * mm, 277 * mm
    vertical, horizontal = set(), set()
    tolerance = .25 * mm
    for drawing in page.get_drawings():
        for command in drawing['items']:
            if command[0] != 'l':
                continue
            a, b = command[1:]
            if abs(a.x - b.x) < tolerance and abs(min(a.y, b.y) - top) < tolerance and max(a.y, b.y) >= header_bottom - tolerance:
                for i, x in enumerate(xs):
                    if abs(a.x - x) < tolerance:
                        vertical.add(i)
            if (abs(a.y - b.y) < tolerance and abs(min(a.x, b.x) - xs[0]) < tolerance
                    and abs(max(a.x, b.x) - xs[-1]) < tolerance and header_bottom - tolerance <= a.y <= limit + tolerance):
                horizontal.add(round(a.y, 2))
    ys = sorted(horizontal)
    if len(vertical) != len(xs) or len(ys) < 2 or abs(ys[0] - header_bottom) >= tolerance:
        return None
    text_page = page.get_textpage()
    rows = []
    for i, (y0, y1) in enumerate(zip([top, *ys], ys), 1):
        row = []
        for j, (x0, x1) in enumerate(zip(xs, xs[1:]), 1):
            bounds = pymupdf.Rect(x0, y0, x1, y1)
            value = page.get_textbox(bounds, textpage=text_page)
            row.append(cell(i, j, value, {'kind': 'pdf_cell', 'pdf_page': page_number,
                                          'table': 1, 'bbox': list(bounds)}))
        rows.append(row)
    return table('Таблица 1', rows, len(xs) - 1) if _header(rows[0], False) else None


def _table_rows(table, unit, file, ordinal, header_row):
    word = unit['kind'] == 'word_part'
    key_for = tuple(FIELDS)
    active = None
    rows = []
    for index, raw in enumerate(table['rows'], 1):
        if index < header_row:
            continue
        if header := _header(raw, word):
            active = header
            continue
        if active is None:
            continue
        values = [cell for cell in (word_slots(raw) if word else raw) if has_value(cell)]
        if not values:
            continue
        mapping, width = active
        cells, issues = [''] * len(key_for), []
        slots = word_slots(raw) if word else raw
        cells_by_column = {cell['column']: cell for cell in slots}
        used = set()
        kind = 'item'
        if len(values) == 1 and len(slots) > 1 and (
            values[0].get('column_span', 1) >= table['column_count']
            or values[0].get('merge', {}).get('column_span', 1) >= table['column_count']
            or unit['physical_page'] and all(cell.get('locator', {}).get('bbox') is None for cell in slots if cell is not values[0])
        ):
            cells[1] = values[0]['text'].strip()
            kind = 'section'
            used.add(values[0]['column'])
        else:
            for field_index, field in enumerate(key_for):
                if field not in mapping:
                    continue
                slot, column = mapping[field]
                if word and len(slots) != width:
                    continue
                cell = slots[slot] if word else cells_by_column.get(column)
                if cell and has_value(cell):
                    used.add(cell['column'])
                    if cell['state'] == 'formula':
                        cells[field_index] = cell.get('cached_value') or ''
                        issues.append(f'Формула {cell["text"]}. Проверьте значение.')
                    else:
                        cells[field_index] = cell['text'].strip()
            if len(values) == len(key_for) and cells == [str(n) for n in range(1, 10)]:
                continue
            if cells[1] and not any(cells[:1] + cells[5:]) and not re.match(r'^\d+\.\s', cells[1]):
                kind = 'text' if cells[1].startswith(('*', 'Примечание')) else 'section'
        extra = [cell['text'] for cell in values if cell['column'] not in used]
        if extra:
            cells[-1] = '\n'.join(filter(None, [cells[-1], *extra]))
            issues.append('Часть значений помещена в «Примечание». Проверьте исходную строку.')
        if kind == 'item' and not cells[1]:
            issues.append('Проверьте наименование позиции.')
        source = {**file, 'unit': unit['name'], 'table': ordinal, 'row': index,
                  'page': unit['index'] if unit['physical_page'] else None}
        rows.append({'kind': kind, 'cells': cells, 'source': source, **({'issue': ' '.join(issues)[:1000]} if issues else {})})
    return rows


class SpecificationEditor:
    def __init__(self, workspace, project_id):
        self.workspace = workspace
        self.project_id = project_id
        self.path = workspace.db_path(project_id)

    def read(self):
        with connection(self.path, readonly=True) as db:
            table = db.execute("select 1 from sqlite_master where name='specification_workspace'").fetchone()
            row = db.execute('select revision,payload from specification_workspace where id=1').fetchone() if table else None
        return {'revision': row[0], 'drafts': json.loads(row[1])} if row else {'revision': 0, 'drafts': []}

    def save(self, expected_revision, drafts):
        number(expected_revision, 'expected_revision')
        validate_drafts(drafts)
        payload = encode(drafts)
        if len(payload.encode('utf-8')) > MAX_WORKSPACE:
            raise ValueError('Спецификации проекта превышают общий объём 12 МиБ.')
        with connection(self.path) as db:
            db.execute('create table if not exists specification_workspace(id integer primary key,revision integer,payload text)')
            db.execute('begin immediate')
            old = db.execute('select revision,payload from specification_workspace where id=1').fetchone()
            if old and old['payload'] == payload:
                return {'revision': old['revision']}
            if expected_revision != (old['revision'] if old else 0):
                raise ValueError('Состав спецификаций изменился в другом окне. Скопируйте свои изменения и откройте проект заново.')
            revision = expected_revision + 1
            db.execute('insert or replace into specification_workspace values (1,?,?)', (revision, payload))
        return {'revision': revision}

    def documents(self, query='', offset=0):
        number(offset, 'offset')
        marks = ','.join('?' for _ in FORMATS)
        with connection(self.path, readonly=True) as db:
            rows = db.execute(f'''select doc_id,relative_path,extension,page_count from documents
                where extension in ({marks}) and sha256 is not null and index_status != 'source_missing'
                and instr(casefold(relative_path),casefold(?))>0
                order by relative_path limit 31 offset ?''', (*sorted(FORMATS), query, offset)).fetchall()
        return {'items': [dict(row) for row in rows[:30]], 'next_offset': offset + 30 if len(rows) > 30 else None}

    def upload(self, filename, data):
        if not bounded_text(filename, 180, empty=False) or re.search(r'[<>:"/\\|?*]', filename):
            raise ValueError('Укажите имя файла без пути.')
        suffix = Path(filename).suffix.lower()
        if suffix not in FORMATS or not 1 <= len(data) <= MAX_BYTES:
            raise ValueError('Допустимы PDF, DOCX, XLSX, XLS, XLSM, CSV и TSV до 64 МиБ.')
        page_count = None
        if suffix == '.pdf':
            import pymupdf
            with pymupdf.open(stream=data, filetype='pdf') as pdf:
                if pdf.needs_pass or not len(pdf):
                    raise ValueError('PDF закрыт паролем или содержит 0 страниц.')
                page_count = len(pdf)
        checksum = sha256(data).hexdigest()
        doc_id = uuid5(NAMESPACE_URL, f'{self.project_id}/specification/{checksum}/{filename}').hex
        parent = self.path.parent.resolve()
        folder = (parent / 'uploads' / 'specifications' / doc_id).resolve()
        if not folder.is_relative_to(parent / 'uploads'):
            raise ValueError('Папка источников недоступна.')
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / ('source' + suffix)
        with connection(self.path) as db:
            db.execute('create table if not exists uploaded_sources(doc_id text primary key,relative_path text not null)')
            db.execute('begin immediate')
            if not target.is_file() or target.is_symlink() or digest(target) != checksum:
                temporary = None
                try:
                    with NamedTemporaryFile(dir=folder, delete=False) as stream:
                        temporary = Path(stream.name)
                        stream.write(data)
                    temporary.replace(target)
                finally:
                    if temporary is not None:
                        temporary.unlink(missing_ok=True)
            stat = target.stat()
            db.execute('''insert into documents(doc_id,relative_path,extension,sha256,size_bytes,mtime_ns,page_count,index_status,parser_revision)
                values (?,?,?,?,?,?,?,?,?) on conflict(doc_id) do update set size_bytes=excluded.size_bytes,mtime_ns=excluded.mtime_ns''',
                (doc_id, f'Загрузки/Спецификации/{doc_id[:16]}/{filename}', suffix, checksum, stat.st_size,
                 stat.st_mtime_ns, page_count, 'uploaded_specification', engine(suffix)))
            db.execute('insert or ignore into uploaded_sources values (?,?)', (doc_id, f'specifications/{doc_id}/{target.name}'))
        return {'doc_id': doc_id, 'page_count': page_count}

    def _read_import_source(self, doc_id):
        record, path = self.workspace.source_record(self.project_id, doc_id)
        suffix = record['extension']
        if suffix not in FORMATS or not record['sha256']:
            raise ValueError('Документ недоступен для чтения таблиц.')
        with path.open('rb') as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES or sha256(data).hexdigest() != record['sha256']:
            raise ValueError('Исходный файл изменился или превышает 64 МиБ.')
        return record, path, data

    def reconcile(self, rows, reference_rows=None, doc_id=None, profile=None):
        validate_rows(rows)
        if reference_rows is not None and doc_id is None and profile is None:
            validate_rows(reference_rows)
            return compare_specifications(rows, reference_rows)
        if reference_rows is not None or not isinstance(doc_id, str) or not isinstance(profile, str):
            raise ValueError('Выберите спецификацию или отчёт подбора для сверки.')
        record, _, data = self._read_import_source(doc_id)
        if record['extension'] != '.pdf':
            raise ValueError('Выберите отчёт подбора в PDF.')
        import pymupdf
        file = {'doc_id': doc_id, 'sha256': record['sha256'], 'file': record['relative_path']}
        with pymupdf.open(stream=data, filetype='pdf') as pdf:
            if pdf.needs_pass:
                raise ValueError('PDF закрыт паролем.')
            report = read_selection_report(pdf, file, profile)
        reference = report.pop('rows')
        validate_rows(reference)
        return {**compare_specifications(rows, reference, report=True), **report}

    def parse(self, doc_id, start=1, limit=5):
        number(start, 'start', 1, 10000)
        number(limit, 'limit', 1, 10)
        record, path, data = self._read_import_source(doc_id)
        suffix = record['extension']
        if suffix == '.pdf':
            import pymupdf
            context = pymupdf.open(stream=data, filetype='pdf')
        else:
            context = nullcontext(None)
        with context as pdf:
            if pdf is not None and pdf.needs_pass:
                raise ValueError('PDF закрыт паролем.')
            try:
                if pdf is not None:
                    total, units = pdf_units(pdf, start - 1, limit, _form1_pdf_table)
                else:
                    total, units = extract(data, suffix, start - 1, limit)
            except Exception as error:
                raise ValueError(f'Не удалось прочитать таблицы в файле {path.name}. {str(error)[:200]}') from error
        if start > total:
            raise ValueError('Начальная страница или лист вне документа.')
        file = {'doc_id': doc_id, 'sha256': record['sha256'], 'file': record['relative_path']}
        tables, warnings, row_count = [], [], 0
        for unit in units:
            word = unit['kind'] == 'word_part'
            if unit['warnings']:
                warnings.append(f'{unit["name"]}: обнаружены ограничения чтения.')
            if not unit['tables'] and unit['physical_page']:
                warnings.append(f'{unit["name"]}: сетка таблицы не найдена.')
            for index, table in enumerate(unit['tables'], 1):
                matching = next(((n, header) for n, raw in enumerate(table['rows'], 1)
                                 if (header := _header(raw, word))), None)
                if matching is None:
                    if table['rows']:
                        warnings.append(f'{unit["name"]}, таблица {index}: шапка формы 1 не распознана.')
                    continue
                header_row, _ = matching
                rows = _table_rows(table, unit, file, index, header_row)
                row_count += len(rows)
                if row_count > MAX_ROWS:
                    raise ValueError('В выбранном диапазоне больше 10 000 строк. Прочитайте меньший диапазон.')
                if rows:
                    tables.append({'label': f'{unit["name"]} · таблица {index}', 'rows': rows})
        next_unit = start + len(units)
        if len(encode(tables).encode('utf-8')) > MAX_WORKSPACE:
            raise ValueError('Выберите меньший диапазон страниц или листов.')
        return {'tables': tables, 'warnings': warnings, 'total_units': total,
                'next_unit': next_unit if next_unit <= total else None}
