"""Coordination statement for a pinned, hash-checked review report."""
from datetime import datetime
from functools import lru_cache
from html import escape
from pathlib import PurePosixPath

from .review_report import LABELS


HEADINGS = ('Точка / участок', 'Источник 1', 'Источник 2 и другие', 'Что показано в документах', 'Правка или действие до выпуска')


def caption(source):
    name = source.get('label') or PurePosixPath(source['relative_path']).name
    if source.get('page_number'):
        name += f" · стр. {source['page_number']}"
    if source.get('row_number'):
        name += f" · строка {source['row_number']}"
    return name


def finding(row):
    title = row['conclusion_title']
    parts = [title if title != row['title'] else '', row['detail'] or row['analysis_summary']]
    if row['stale_reasons']:
        parts.insert(0, 'Основание или разбор изменились. Прежний вывод требует перепроверки.')
    return '\n'.join(filter(None, parts)) or 'Вывод ещё не зафиксирован.'


def action(row):
    if row['notes'].strip():
        return row['notes']
    return {'needs_recheck': 'Проверить новую версию источника или разбора.',
            'blocked': 'Получить недостающие данные.',
            'reviewed': 'Действие не указано.'}.get(row['state'], 'Сверить источники и зафиксировать вывод.')


def status(row):
    return LABELS[row['outcome'] if row['state'] == 'reviewed' else row['state']]


def created(report):
    return datetime.fromisoformat(report['generated_at']).astimezone().strftime('%d.%m.%Y %H:%M %z')


def summary(report):
    counts = report['counts']
    return (f"Версия {report['revision']} из {report['head_revision']}   ·   "
            f"Разобрано {counts['reviewed']} из {counts['total']}   ·   "
            f"Расхождений {report['outcomes']['discrepancy']}   ·   "
            f"Вопросов {report['outcomes']['question']}   ·   Перепроверить {counts['needs_recheck']}")


def render_html(report):
    """Printable even without the dashboard. No scripts or external styles."""
    esc = escape

    def anchor(s):
        name = esc(caption(s))
        if s.get('open_url'):
            name = f'<a target="_blank" rel="noopener noreferrer" href="{esc(s["open_url"])}">{name}</a>'
        more = [s['relative_path'], s['sha256']]
        if s.get('table_id'):
            more.append(s['table_id'])
        return f'<div>{name}<details><summary>Источник и версия</summary>{esc(" · ".join(more))}</details></div>'

    lines = []
    for row in report['rows']:
        sources = [anchor(s) for s in row['sources']]
        warning = row['stale_reasons'] or row['outcome'] in ('discrepancy', 'question')
        style = 'warn' if warning else ''
        title = f'<strong>{esc(row["title"])}</strong><small class="{style}">{status(row)}</small>'
        cells = [title, sources[0], ''.join(sources[1:]) or '—', esc(finding(row)), esc(action(row))]
        lines.append(f'<tr id="unit-{esc(row["unit_id"])}">' + ''.join('<td>' + value + '</td>' for value in cells) + '</tr>')
    heading = ''.join(f'<th scope="col">{s}</th>' for s in HEADINGS)
    title = esc(report['title'])
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ведомость сверки · {title}</title><style>
*{{box-sizing:border-box}} body{{margin:2.5%;color:#163446;font:15px/1.45 "Segoe UI",Arial,sans-serif}}
header,footer{{border-bottom:2px solid #006a6b;padding:12px 0;color:#006a6b}}
h1{{line-height:1.2;font-size:26px;margin:20px 0 8px}}h1,p,header,td{{overflow-wrap:anywhere;white-space:pre-wrap}}
section{{overflow:auto}}table{{border-collapse:collapse;table-layout:fixed;width:100%;min-width:880px}}
tr:target{{background:#fff1cf;outline:2px solid #bc7922;outline-offset:-2px}}
th{{background:#163446;color:white;text-align:left}}td,th{{border-bottom:1px solid #d5e0e4;padding:12px;vertical-align:top}}
th:first-child{{width:16%}}th:nth-child(2),th:nth-child(3){{width:13%}}tr:nth-child(even){{background:#f1f6f7}}
small,details{{display:block;font-size:.86em;margin-top:6px;color:#4f6672}}summary{{cursor:pointer}}
a{{color:#006a6b;font-weight:600}}td div+div{{margin-top:12px}}.warn{{color:#a0390f;font-weight:bold}}
@page{{size:A3 landscape;margin:12mm}}@media print{{body{{margin:0;font:10pt/1.32 Arial,sans-serif}}
section{{overflow:visible}}table{{min-width:0}}tr{{break-inside:avoid}}th{{color:#163446;border-top:1pt solid}}
td,th{{padding:7pt}}details,nav{{display:none}}thead{{display:table-header-group}}}}
</style></head><body>
<header>ВЕДОМОСТЬ СВЕРКИ &nbsp; / &nbsp; {esc(report['project_id'])} &nbsp; / &nbsp; {created(report)}</header>
<h1>{title}</h1><p>{esc(report['scope'])}</p><p><strong>{summary(report)}</strong></p>
<nav>Ссылки открывают источники в локальной панели. Для печати используйте Ctrl+P.</nav>
<p class="warn">{esc(report['warning'])}</p>
<section><table><thead><tr>{heading}</tr></thead><tbody>{''.join(lines)}</tbody></table></section>
<footer>Ведомость отражает сохранённую версию проверки. Номер страницы в ссылке соответствует физической странице PDF.</footer></body></html>"""


def render_pdf(service, task_id, revision=None):
    """Assemble verified physical pages only. Never send local paths to a renderer."""
    try:
        import pymupdf as pdf
    except ImportError as exc:
        raise ValueError('Для сборки PDF нужен PyMuPDF. Ведомость HTML доступна без него.') from exc

    report = service.build(task_id, revision)
    catalog = {}
    groups = {}
    for row in report['rows']:
        for src in row['sources']:
            # Labels may differ between points. A physical page appears only once.
            key = (src['doc_id'], src['sha256'], src.get('page_number'),
                   src.get('table_id'), src.get('row_number'))
            if key not in catalog:
                catalog[key] = dict(src, number=len(catalog)+1)
            src['number'] = catalog[key]['number']
            if src.get('page_number') and src['relative_path'].lower().endswith('.pdf'):
                pages = groups.setdefault(key[:2], {})
                pages.setdefault(src['page_number'], set()).add(src['number'])

    with pdf.open() as attachments, pdf.open() as result:
        destinations = _append_sources(service.work, pdf, groups, attachments)
        links, toc = _draw_report(pdf, result, report, catalog.values(), destinations)
        offset = len(result)
        if attachments.page_count:
            result.insert_pdf(attachments, links=False, annots=False, widgets=False)
        for page, box, dest in links:
            result[page].insert_link(dict(kind=pdf.LINK_GOTO, page=offset + dest,
                                          **{'from': box, 'to': pdf.Point(0, 0)}))
        if destinations:
            toc.append([1, 'Листы источников', offset + 1])
            seen = set()
            for item in catalog.values():
                target = destinations.get(item['number'])
                if target is not None and target not in seen:
                    toc.append([2, caption(item), offset + target + 1])
                    seen.add(target)
        result.set_toc(toc)
        result.set_metadata({'title': report['title'], 'subject': 'Ведомость сверки'})
        return result.tobytes(garbage=3, deflate=True)


def _append_sources(work, pdf, groups, appendix):
    import hashlib
    if sum(map(len, groups.values())) > 200:
        raise ValueError('Для PDF выберите до 200 разных страниц или откройте ведомость HTML.')
    budget = 256 * 1024 * 1024
    destinations = {}
    for (doc_id, expected), pages in groups.items():
        record, path = work.workspace.source_record(work.project_id, doc_id)
        if record['sha256'] != expected or record['index_status'] == 'source_missing':
            continue
        try:
            if path.stat().st_size > budget:
                raise ValueError('Объём исходных PDF превышает 256 МБ. Откройте ведомость HTML.')
            with path.open('rb') as stream:
                raw = stream.read(budget + 1)
        except OSError:
            continue
        if len(raw) > budget:
            raise ValueError('Объём исходных PDF превышает 256 МБ. Откройте ведомость HTML.')
        budget -= len(raw)
        if hashlib.sha256(raw).hexdigest() != expected:
            continue
        with pdf.open(stream=raw, filetype='pdf') as source:
            if source.needs_pass or not source.is_pdf:
                continue
            # Keep visual redlines on the selected sheets, without live annotations.
            if any(source[n-1].first_annot or source[n-1].first_widget for n in pages if 1 <= n <= len(source)):
                source.bake(annots=True, widgets=True)
            for number, ids in pages.items():
                if not 1 <= number <= len(source):
                    continue
                dest = len(appendix)
                appendix.insert_pdf(source, from_page=number-1, to_page=number-1,
                                    links=False, annots=False, widgets=False, final=0)
                destinations.update(dict.fromkeys(ids, dest))
    return destinations


def _draw_report(pdf, doc, report, catalog, destinations):
    """Paginate by measured lines, including long notes and unbroken file names."""
    font = pdf.Font('cjk')
    teal, ink, white = (0, .39, .39), (.08, .20, .28), (1, 1, 1)
    rust, grey = (.65, .22, .06), (.28, .38, .44)
    edges = [38, 206, 347, 513, 836, 1153]
    links, toc = [], [[1, 'Ведомость сверки', 1]]
    page = None
    size, leading, bottom = 10.6, 14.5, 782

    # MuPDF's built-in portable font has no mathematical minus or diameter sign.
    # Retain signs in measurements and expose any other missing character explicitly.
    @lru_cache(maxsize=2048)
    def printable(char):
        if font.has_glyph(ord(char)):
            return char
        return {'−': '-', '⌀': 'Ø', '‑': '-', ' ': ' '}.get(char, f'[U+{ord(char):04X}]')

    def wrap(value, width, pt=size):
        for para in value.split('\n'):
            para = ''.join(map(printable, para))
            line = ''
            for word in para.split():
                test = f'{line} {word}'.strip()
                if font.text_length(test, fontsize=pt) > width and line:
                    yield line
                    line = ''
                if font.text_length(word, fontsize=pt) > width:
                    length = 0
                    for char in word:
                        glyph = font.glyph_advance(ord(char))*pt
                        if length + glyph > width:
                            yield line
                            length, line = 0, ''
                        line += char
                        length += glyph
                else:
                    line = f'{line} {word}'.strip()
            yield line

    def write(x, y, string, color=ink, pt=size):
        page.insert_text((x, y), ''.join(map(printable, string)), fontname='Coord', fontsize=pt, color=color)

    def bar(y, labels):
        page.draw_rect((38, y, 1153, y+28), fill=ink, color=None)
        for x, name in zip(edges, labels):
            write(x+8, y+18, name, white)
        return y + 28

    def start(labels=None):
        nonlocal page
        page = doc.new_page(width=1191, height=842)
        page.insert_font(fontname='Coord', fontbuffer=font.buffer)
        write(38, 34, 'ВЕДОМОСТЬ СВЕРКИ    /    ' + report['project_id'], teal)
        write(732, 34, f"{created(report)}    /    Лист {len(doc)}", grey)
        page.draw_line((38, 44), (1153, 44), color=teal, width=1.2)
        write(38, 806, summary(report), teal, 10)
        write(38, 823, 'Для сверки выбранных документов. Состав и решения требуют подтверждения. Выделенные источники открывают приложенные страницы.', rust, 9.5)
        return bar(54, labels) if labels else 59

    y = start()
    for txt, pt, col in [(report['title'], 19, ink), (report['scope'], 11, grey), (report['warning'], 10.2, rust)]:
        for ln in wrap(txt, 1105, pt):
            if y+pt*1.5 > bottom:
                y = start()
            y += pt*1.35
            write(38, y, ln, col, pt)
        y += 7
    y = start(HEADINGS) if y+90 > bottom else bar(y+5, HEADINGS)

    def cell(col, string, color=ink, dest=None):
        return [(ln, color, dest) for ln in wrap(string, edges[col+1]-edges[col]-17)]

    def draw_row(cells, pos, labels):
        nonlocal y
        total = max(map(len, cells))
        if total*leading+16 > bottom-y and y>83:
            y = start(labels)
        printed = 0
        while printed < total:
            take = min(int((bottom-y-16)/leading), total-printed)
            if take < 1:
                y = start(labels)
                continue
            h = take*leading+16
            if pos % 2 == 0:
                page.draw_rect((38, y, 1153, y+h), fill=(.945, .965, .972), color=None)
            for j, lines in enumerate(cells):
                for i, (line, color, dest) in enumerate(lines[printed:printed+take]):
                    baseline = y+18+i*leading
                    write(edges[j]+8, baseline, line, color)
                    if dest is not None:
                        box = pdf.Rect(edges[j]+5, baseline-11, edges[j+1]-4, baseline+3)
                        links.append((len(doc)-1, box, dest))
            printed += take
            y += h
            page.draw_line((38, y), (1153, y), color=(.78, .85, .86), width=.55)

    for i, row in enumerate(report['rows']):
        statecolor = rust if row['stale_reasons'] or row['outcome'] in ('question', 'discrepancy') else teal
        cells = [cell(0, row['title']) + cell(0, status(row), statecolor), [], [],
                 cell(3, finding(row)), cell(4, action(row))]
        for n, s in enumerate(row['sources']):
            col = 1 if n == 0 else 2
            dest = destinations.get(s['number'])
            cells[col].extend(cell(col, f"[{s['number']}] {caption(s)}", teal if dest is not None else grey, dest))
        draw_row(cells, i, HEADINGS)

    labels = ['Источник', 'Страница', 'Приложение', 'Файл в проекте', 'Основание']
    y = start(labels)
    toc.append([1, 'Указатель источников', len(doc)])
    for i, s in enumerate(catalog):
        dest = destinations.get(s['number'])
        attached = dest is not None
        note = 'Открыть лист' if attached else ('Лист недоступен. Перепроверить' if s.get('page_number') else 'Без вложения')
        draw_row([cell(0, f"[{s['number']}]"), cell(1, str(s.get('page_number', '—'))),
                  cell(2, note, teal if attached else rust, dest), cell(3, s['relative_path']),
                  cell(4, caption(s), grey)], i, labels)
    return links, toc
