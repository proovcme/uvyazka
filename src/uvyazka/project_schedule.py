"""Import dated Microsoft Project plans into the project's editable register store."""
from datetime import date
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import quote
import xml.etree.ElementTree as ET

from .core import connection, now
from .project_registers import ProjectRegisters

PREFIX = '/api/project-schedules/'
LIMIT = 32 * 1024**2
MSPDI = '{http://schemas.microsoft.com/project}'
MPP_SIGNATURE = bytes.fromhex('D0CF11E0A1B11AE1')
FIELDS = [dict(id=key, label=label) for key, label in (
    ('name', 'Задача'), ('wbs', 'Структура работ'), ('start', 'Начало'), ('finish', 'Окончание'),
    ('progress', 'Готовность, %'), ('predecessors', 'Предшественники'), ('kind', 'Тип'),
    ('actual_start', 'Фактическое начало'), ('actual_finish', 'Фактическое окончание'),
    ('duration', 'Длительность из файла'), ('uid', 'UID Microsoft Project'), ('level', 'Уровень'),
    ('stage', 'Этап строительства'), ('object', 'Объект / здание'), ('object_position', 'Поз. по генплану'),
    ('design_stage', 'Стадия документации'), ('section', 'Раздел'), ('work_stage', 'Вид работ по графику'),
    ('coordination_status', 'Статус привязки'), ('coordination_basis', 'Основание привязки'),
)]
TASK_SOURCE_FIELDS = 12
SCOPE_SCHEMA = '''create table if not exists microsoft_project_scope (
    register_id text primary key, status text not null, reason text not null)'''
SOURCE_SCHEMA = '''create table if not exists microsoft_project_sources (
    register_id text primary key, filename text not null, sha256 text not null, size integer not null,
    saved_at text not null, imported_at text not null, first_day text, last_day text,
    local_path text, label text not null, original blob not null)'''


def mpp_runtime():
    local = os.environ.get('LOCALAPPDATA')
    configured = os.environ.get('UVYAZKA_MPP_RUNTIME')
    if not configured and not local:
        return None
    root = Path(configured) if configured else Path(local) / 'UvyazkaTools' / 'MicrosoftProject'
    exe = 'java.exe' if os.name == 'nt' else 'java'
    sdk = root / 'mpxj'
    candidates = [root / 'jre', *sorted(root.glob('jdk-*'), reverse=True)]
    java = next((path / 'bin' / exe for path in candidates if (path / 'bin' / exe).is_file()), None)
    return (java, sdk) if java and (sdk / 'mpxj.jar').is_file() and (sdk / 'lib').is_dir() else None


def convert_mpp(payload):
    if not payload.startswith(MPP_SIGNATURE):
        raise ValueError('Файл не похож на MPP Microsoft Project.')
    runtime = mpp_runtime()
    if not runtime:
        raise ValueError('Для MPP нужен локальный модуль MPXJ. Доступен импорт XML Microsoft Project.')
    java, sdk = runtime
    classpath = os.pathsep.join(str(path) for path in (sdk / 'mpxj.jar', sdk / 'lib' / '*'))
    with TemporaryDirectory(prefix='uvyazka-mpp-') as folder:
        original, output = (Path(folder) / name for name in ('source.mpp', 'plan.xml'))
        original.write_bytes(payload)
        try:
            subprocess.run([str(java), '-Xmx512m', '-cp', classpath, 'org.mpxj.sample.MpxjConvert',
                            str(original), str(output)], cwd=folder, check=True, timeout=90,
                           capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except subprocess.TimeoutExpired:
            raise ValueError('Чтение MPP превысило 90 секунд.') from None
        except (OSError, subprocess.CalledProcessError):
            raise ValueError('MPXJ не прочитал MPP. Проверьте файл в Microsoft Project.') from None
        if not output.is_file() or output.stat().st_size > LIMIT:
            raise ValueError('MPXJ не вернул XML в пределах 32 МиБ.')
        return output.read_bytes()


def parse_mspdi(payload, source):
    if b'<!DOCTYPE' in payload.replace(b'\x00', b'').upper():
        raise ValueError('Для графика нужен XML Microsoft Project без DTD.')
    try:
        project = ET.fromstring(payload)
    except ET.ParseError:
        raise ValueError('XML Microsoft Project повреждён или имеет неподдерживаемую кодировку.') from None
    if project.tag != MSPDI + 'Project':
        raise ValueError('Ожидается XML Microsoft Project (MSPDI).')

    def field(element, key):
        return (element.findtext(MSPDI + key) or '').strip() or None

    tasks = project.findall(f'{MSPDI}Tasks/{MSPDI}Task')
    if len(tasks) > 100000:
        raise ValueError('В одном графике поддерживается до 100 000 строк.')
    rows, days = [], []
    link_types = {'0':'FF', '1':'FS', '2':'SF', '3':'SS'}
    for task in tasks:
        uid, name = field(task, 'UID'), field(task, 'Name')
        if not uid and not name:
            continue
        if not uid or not re.fullmatch(r'-?[0-9]{1,15}', uid):
            raise ValueError('У задачи отсутствует корректный UID Microsoft Project.')
        if uid == '0':
            continue
        start, finish = field(task, 'Start'), field(task, 'Finish')
        for value in (start, finish):
            if value:
                try:
                    days.append(date.fromisoformat(value[:10]))
                except ValueError:
                    pass
        relations = []
        for link in task.findall(MSPDI + 'PredecessorLink'):
            key = field(link, 'PredecessorUID')
            if not key:
                continue
            kind = field(link, 'Type')
            lag, lag_format = field(link, 'LinkLag'), field(link, 'LagFormat')
            external = field(link, 'CrossProjectName')
            details = [link_types.get(kind, kind), f'лаг {lag} (код {lag_format})' if lag and lag != '0' else None, external]
            relations.append(' '.join([key, *(part for part in details if part)]))
        kind = 'Веха' if field(task, 'Milestone') in ('1', 'true') else 'Суммарная' if field(task, 'Summary') in ('1', 'true') else None
        progress, level = field(task, 'PercentComplete'), field(task, 'OutlineLevel')
        cells = [name, field(task, 'OutlineNumber') or field(task, 'WBS'), start, finish,
                 int(progress) if progress and progress.isdecimal() and len(progress) <= 3 else None,
                 ', '.join(relations) or None, kind, field(task, 'ActualStart'), field(task, 'ActualFinish'),
                 field(task, 'Duration'), uid, int(level) if level and level.isdecimal() and len(level) <= 3 else None]
        cells += [None] * (len(FIELDS) - TASK_SOURCE_FIELDS)
        rows.append(dict(id=f'task-{uid}', cells=cells, sources=[{**source, 'note': f'Microsoft Project · UID {uid}'}]))
    if not rows:
        raise ValueError('В файле Microsoft Project нет задач для импорта.')
    return rows, min(days).isoformat() if days else None, max(days).isoformat() if days else None


def list_plans(registers):
    with connection(registers.db_path, readonly=True) as db:
        present = db.execute("select count(*) from sqlite_master where name in ('microsoft_project_sources','project_registers')").fetchone()[0]
        if present != 2:
            return []
        plans = [dict(row) for row in db.execute('''select s.register_id,s.filename,s.sha256,s.size,s.saved_at,
            s.imported_at,s.first_day,s.last_day,s.local_path,s.label,r.row_count from microsoft_project_sources s
            join project_registers r on s.register_id=r.id order by coalesce(nullif(s.saved_at,''),s.imported_at) desc,s.register_id''')]
        if db.execute("select 1 from sqlite_master where name='microsoft_project_scope'").fetchone():
            scopes = {row['register_id']:dict(row) for row in db.execute('select * from microsoft_project_scope')}
            for plan in plans:
                if scope := scopes.get(plan['register_id']):
                    plan.update(scope_status=scope['status'], scope_reason=scope['reason'])
        return plans


def import_plan(registers, filename, payload, saved_at='', *, local_path=None, label=None):
    extension = Path(filename).suffix.lower()
    if (extension not in ('.mpp', '.xml') or len(filename) > 240 or Path(filename).name != filename
            or '/' in filename or '\\' in filename or any(ord(char) < 32 for char in filename)):
        raise ValueError('Выберите файл .mpp или .xml из Microsoft Project.')
    if not 1 <= len(payload) <= LIMIT:
        raise ValueError('Предельный размер графика — 32 МиБ.')
    digest = sha256(payload).hexdigest()
    register_id = 'msp-' + digest[:60]
    previous = next((item for item in list_plans(registers) if item['register_id'] == register_id), None)
    if previous:
        return previous
    data = convert_mpp(payload) if extension == '.mpp' else payload
    if not re.fullmatch(r'\d{4}-\d\d-\d\dT[0-9:.]+Z', saved_at):
        saved_at = ''
    source = {'path':filename, 'sha256':digest, 'size':len(payload), 'format':extension[1:].upper()}
    if local_path:
        source['local_path'] = str(local_path)
    if saved_at:
        source['modified'] = saved_at
    rows, first_day, last_day = parse_mspdi(data, source)
    # Store the source first. A failed register save leaves it unlisted, and a retry reuses it.
    with connection(registers.db_path) as db:
        db.execute(SOURCE_SCHEMA)
        db.execute('insert or ignore into microsoft_project_sources values(?,?,?,?,?,?,?,?,?,?,?)',
                   (register_id, filename, digest, len(payload), saved_at, now(), first_day, last_day,
                    str(local_path) if local_path else None, label or filename, payload))
    try:
        registers.save(register_id, ('План · ' + (label or filename))[:160], FIELDS, rows)
    except ValueError:
        if not any(item['register_id'] == register_id for item in list_plans(registers)):
            raise
    return next(item for item in list_plans(registers) if item['register_id'] == register_id)


def serve_get(handler, workspace, token, path, query):
    registers = ProjectRegisters(workspace, query['project_id'])
    if path == PREFIX + 'list':
        return handler.send({'items':list_plans(registers), 'mpp_ready':bool(mpp_runtime()), 'token':token})
    if path == PREFIX + 'source':
        wanted = query['register_id']
        if not any(item['register_id'] == wanted for item in list_plans(registers)):
            return handler.send({'error':'График не найден.'}, status=404)
        with connection(registers.db_path, readonly=True) as db:
            data = db.execute('select filename,original from microsoft_project_sources where register_id=?', (wanted,)).fetchone()
        return handler.send(data['original'], 'application/octet-stream', extra_headers={
            'Content-Disposition': "attachment; filename*=UTF-8''" + quote(data['filename'], safe=''),
        })
    return handler.send({'error':'Раздел графиков не найден.'}, status=404)


def serve_post(handler, workspace, query):
    length = int(handler.headers.get('Content-Length', 0))
    if (handler.headers.get('Transfer-Encoding') or handler.headers.get('Content-Type') != 'application/octet-stream'
            or not 1 <= length <= LIMIT):
        raise ValueError('Выберите файл Microsoft Project до 32 МиБ.')
    registers = ProjectRegisters(workspace, query['project_id'])
    handler.connection.settimeout(30)
    payload = handler.rfile.read(length)
    if len(payload) != length:
        raise ValueError('Файл передан не полностью. Повторите импорт.')
    return handler.send(import_plan(registers, query['filename'], payload, query.get('saved_at', '')))
