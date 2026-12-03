"""Read working-drawing registers and stamp fields directly from a PDF."""

import re
import sys

from ._vendor.les_list.structure import repair_pd_rd_text
from .design_navigation import DESIGNATION, title_block_hints
from .document_tables import table_matrix

CAPTIONS = {
    'sheets': re.compile(r'ведомость (?:рабочих )?чертежей основного комплекта', re.I),
    'packages': re.compile(r'ведомость основных комплектов (?:рабочих )?чертежей', re.I),
    'references': re.compile(r'ведомость ссылочных и прилагаемых документов', re.I),
}
SHEET = re.compile(r'\d{1,4}(?:[.\-]\d{1,3})?[а-яa-z]?', re.I)
RANGE = re.compile(r'(\d{1,4}(?:\.\d{1,3})?)\s*[-–—]\s*(\d{1,4}(?:\.\d{1,3})?)')
MAX_PAGES = 400
MAX_PAGE_TEXT = 250_000
MAX_ROWS = 1500


def clean(value):
    return ' '.join(repair_pd_rd_text(str(value or '')).split())


def sheet_number(value):
    return '.'.join(str(int(x)) if x.isdecimal() else re.sub(r'^0+(?=\d)', '', x.casefold())
                    for x in value.replace(',', '.').split('.'))


def sheet_tokens(literal, known):
    """Expand a same-series range and prefer a stamped literal identifier."""
    for token in re.split(r'[,;\n]+', literal):
        token = token.strip()
        if not token:
            continue
        if (match := RANGE.fullmatch(token)) and sheet_number(token) not in known:
            start, end = (sheet_number(x).split('.') for x in match.groups())
            if start[:-1] == end[:-1] and 0 <= int(end[-1])-int(start[-1]) <= 100:
                for n in range(int(start[-1]), int(end[-1])+1):
                    yield '.'.join([*start[:-1], str(n)])
                continue
        yield sheet_number(token) if SHEET.fullmatch(token) else None


def caption_boxes(page, captions):
    result = []
    for block in page.get_text('blocks'):
        contents = clean(block[4])
        for kind in captions:
            match = CAPTIONS[kind].search(contents)
            if match:
                result.append((kind, block[:4]))
    return result


def code_table(captions, boxes, bounds, preceding):
    for kind in ('packages', 'references'):
        if CAPTIONS[kind].search(preceding):
            return kind
    code_captions = captions - {'sheets'}
    if len(code_captions) == 1:
        return next(iter(code_captions))
    left, top, right, _ = bounds
    candidates = [(abs(top-box[3]), kind) for kind, box in boxes
                  if kind in code_captions and box[0] < right and box[2] > left and -5 <= top-box[3] <= 110]
    return min(candidates)[1] if candidates else None


def registers(page, text):
    captions = {kind for kind, pattern in CAPTIONS.items() if pattern.search(text)}
    if not captions:
        return [], []
    boxes = caption_boxes(page, captions)
    paths = page.get_drawings()
    if len(paths) > 20_000:
        return [], sorted(captions)
    rows = []
    found = set()
    for ordinal, table in enumerate(page.find_tables(paths=paths).tables, 1):
        if not 2 <= table.col_count <= 32 or table.row_count > 401:
            continue
        matrix = table_matrix(table)
        for header, raw in enumerate(matrix[:8]):
            cells = [clean(x).casefold().rstrip('.') for x in raw]
            columns = [(col, val) for col, val in enumerate(cells[:-1])
                       if val in {'лист', 'листы', 'номер листа', 'обозначение'} and cells[col+1].startswith('наименование')]
            if not columns:
                continue
            column, first = columns[0]
            if first in {'лист', 'листы', 'номер листа'} and 'sheets' in captions:
                kind = 'sheets'
            elif first == 'обозначение' and table.col_count <= 5 and column == 0:
                kind = code_table(captions, boxes, table.bbox, clean(' '.join(str(row[0] or '') for row in matrix[:header] if row)))
            else:
                continue
            if not kind:
                continue
            before = len(rows)
            attached = False
            for index, row in enumerate(matrix[header+1:], header+2):
                if len(row) <= column+1:
                    continue
                number, label = (clean(x) for x in row[column:column+2])
                if kind == 'sheets' and table.col_count > 5 and not any(sheet_tokens(number, ())):
                    if len(rows) > before and (number or not label):
                        break
                    continue
                if kind == 'references' and 'прилагаемые документы' in (number+' '+label).casefold():
                    attached = True
                    continue
                if kind == 'references' and 'ссылочные документы' in (number+' '+label).casefold():
                    attached = False
                    continue
                if not number or not label:
                    continue
                rows.append(dict(kind='attachments' if attached else kind, literal=number[:160], title=label[:350],
                                 note=clean(row[column+2])[:160] if len(row)>column+2 else '', table=ordinal, row=index))
            if len(rows) > before:
                found.add(kind)
            break
    return rows, sorted(captions-found)


def continuation_stamp(page):
    """Read the small continuation stamp with one sheet field at the right edge."""
    import pymupdf

    pt = 72 / 25.4
    right, bottom = page.rect.x1, page.rect.y1
    corner = pymupdf.Rect(max(0, right-285*pt), max(0, bottom-55*pt), right, bottom)
    blocks = [(clean(block[4]), pymupdf.Rect(block[:4])*page.rotation_matrix)
              for block in page.get_text('blocks', clip=corner*page.derotation_matrix) if block[6]==0]
    if not any(all(field in text.casefold() for field in ('изм.', 'дата', 'подп.', 'лист')) for text, _ in blocks):
        return None, None
    for label, box in blocks:
        if label.casefold() != 'лист' or box.x0 < right-25*pt:
            continue
        axis = (box.x0+box.x1)/2
        numbers = {text for text, value in blocks if SHEET.fullmatch(text)
                   and abs((value.x0+value.x1)/2-axis) <= 5*pt and 1*pt <= value.y0-box.y1 <= 9*pt}
        codes = {code for text, value in blocks if value.x1 < box.x0 and abs(value.y0-box.y0) <= 12*pt
                 and DESIGNATION.fullmatch(code := re.sub(r's+', '', text.upper()))}
        if len(numbers)==len(codes)==1:
            return next(iter(numbers)), next(iter(codes))
    return None, None


def inspect_pdf(path):
    try:
        import pymupdf
    except ImportError as error:
        raise ValueError('Модуль чтения PDF PyMuPDF не установлен') from error

    if hasattr(pymupdf, 'no_recommend_layout'):
        pymupdf.no_recommend_layout()
    pymupdf.set_messages(stream=sys.stderr)
    result = dict(total_pages=0, read_pages=0, unstamped_pages=0, unread_pages=0, pages=[], rows=[], register_errors=[])
    with pymupdf.open(path) as pdf:
        if pdf.needs_pass:
            raise ValueError('PDF защищён паролем')
        result['total_pages'] = len(pdf)
        for i in range(min(len(pdf), MAX_PAGES)):
            page = pdf[i]
            text = page.get_text()
            if not text.strip() or len(text) > MAX_PAGE_TEXT:
                result['unread_pages'] += 1
                continue
            result['read_pages'] += 1
            hints = title_block_hints(page)
            sheet = next((h['value'] for h in hints if h['field']=='sheet_number'), None)
            designation = next((h['value'] for h in hints if h['field']=='designation'), None)
            if not sheet and re.search(r'лист\s', text, re.I):
                continuation, code = continuation_stamp(page)
                sheet = continuation
                designation = designation or code
            revisions = [{k: h[k] for k in ('field', 'value', 'bbox')} for h in hints
                         if h['field'] in {'change_number', 'document_version', 'unlabelled_stamp_code'}]
            if sheet or designation or revisions:
                result['pages'].append(dict(page=i+1, sheet=sheet_number(sheet) if sheet else None,
                                            designation=designation, revisions=revisions))
            if not sheet:
                result['unstamped_pages'] += 1
            repaired = clean(text)
            try:
                rows, errors = registers(page, repaired)
            except (ValueError, RuntimeError) as error:
                rows, errors = [], [kind for kind, pattern in CAPTIONS.items() if pattern.search(repaired)]
                if not errors:
                    raise error
            available = MAX_ROWS-len(result['rows'])
            result['rows'].extend(dict(row, page=i+1, designation=designation) for row in rows[:available])
            if errors or len(rows) > available:
                result['register_errors'].append(dict(page=i+1, kinds=errors, truncated=len(rows)>available))
        result['unread_pages'] += max(0, len(pdf)-MAX_PAGES)
    return result
