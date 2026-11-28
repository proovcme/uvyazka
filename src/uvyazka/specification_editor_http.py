"""Loopback routes for the manual Form 1 workbench."""
import json
from zipfile import BadZipFile

from .specification_editor import MAX_WORKSPACE, SpecificationEditor
from .structured_readers import MAX_BYTES

PREFIX = '/api/specifications/'


def serve_get(handler, workspace, token, path, query):
    action = path.removeprefix(PREFIX)
    editor = SpecificationEditor(workspace, query['project_id'])
    if action == 'workspace':
        handler.send({**editor.read(), 'write_token': token, 'project_name': workspace.project(editor.project_id)['name']})
    elif action == 'documents':
        handler.send(editor.documents(query.get('q', ''), int(query.get('offset', 0))))
    else:
        handler.send({'error': 'Действие со спецификацией не найдено.'}, status=404)


def request_bytes(handler, content_type, limit):
    if handler.headers.get('Transfer-Encoding') or handler.headers.get('Content-Type', '').split(';')[0] != content_type:
        raise ValueError('Неверный формат запроса.')
    length = int(handler.headers.get('Content-Length', 0))
    if not 1 <= length <= limit:
        raise ValueError('Превышен допустимый объём запроса или файл пуст.')
    handler.connection.settimeout(60)
    data = handler.rfile.read(length)
    if len(data) != length:
        raise ValueError('Передача файла оборвалась.')
    return data


def serve_post(handler, workspace, path, query):
    action = path.removeprefix(PREFIX)
    editor = SpecificationEditor(workspace, query['project_id'])
    try:
        if action == 'upload':
            result = editor.upload(query['filename'], request_bytes(handler, 'application/octet-stream', MAX_BYTES))
        elif action in {'workspace', 'parse', 'reconcile'}:
            specs = {
                'workspace': (editor.save, {'drafts', 'expected_revision'}, MAX_WORKSPACE + 1024),
                'parse': (editor.parse, {'doc_id', 'start', 'limit'}, 2048),
                'reconcile': (editor.reconcile, {'rows', 'reference_rows', 'doc_id', 'profile'}, MAX_WORKSPACE + 1024),
            }
            operation, allowed, limit = specs[action]
            body = json.loads(request_bytes(handler, 'application/json', limit))
            if not isinstance(body, dict) or body.keys() - allowed:
                raise ValueError('Неверный состав запроса.')
            if action == 'reconcile' and 'rows' not in body:
                raise ValueError('Выберите спецификацию для сверки.')
            result = operation(**body)
        else:
            return handler.send({'error': 'Действие со спецификацией не найдено.'}, status=404)
    except (BadZipFile, ImportError, RuntimeError, SyntaxError) as error:
        raise ValueError('Файл не удалось открыть. Проверьте формат и доступность читателя.') from error
    handler.send(result)
