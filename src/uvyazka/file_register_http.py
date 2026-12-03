"""Loopback routes for the shared file register."""

import json

from .file_register import FileRegister
from .project_participants import FIELDS, ProjectParticipants

ROOT = '/api/file-register/'
SCAN = ROOT + 'scan'
BUILDING = ROOT + 'building-folder'
PARTICIPANTS = ROOT + 'participants'


def serve_get(handler, workspace, token, path, query):
    if not path.startswith(ROOT):
        return False
    if path == ROOT + 'config':
        handler.send({'write_token': token})
    elif path == PARTICIPANTS:
        participants = ProjectParticipants(workspace, query['project_id'])
        handler.send(participants.rows(**{key:query.get(key,'') for key in ('stage','building','section','process')}))
    elif path == ROOT + 'view':
        register = FileRegister(workspace, query['project_id'])
        handler.send(register.rows(query.get('section',''), query.get('kind','overview'), query.get('q',''),
                                   query.get('type',''), int(query.get('offset',0)), int(query.get('limit',40)),
                                   query.get('building',''), query.get('stage',''), sort=query.get('sort','')))
    else:
        handler.send({'error':'Неизвестный адрес реестра'}, status=404)
    return True


def serve_post(handler, workspace, path, query):
    if handler.headers.get('Transfer-Encoding') or handler.headers.get('Content-Type','').split(';')[0] != 'application/json':
        raise ValueError('Ожидается JSON-запрос')
    length = int(handler.headers.get('Content-Length',0))
    if not 2 <= length <= (8192 if path == PARTICIPANTS else 2048):
        raise ValueError('Некорректный объём запроса')
    handler.connection.settimeout(30)
    raw = handler.rfile.read(length)
    if len(raw) != length:
        raise ValueError('Запрос получен не полностью')
    body = json.loads(raw)
    if not isinstance(body,dict):
        raise ValueError('Ожидается объект JSON')
    if path == PARTICIPANTS:
        if set(body)-set(FIELDS)-{'id','revision'} or not {'process','kind','name','role'} <= body.keys():
            raise ValueError('Укажите процесс, роль и участника')
        return handler.send(ProjectParticipants(workspace,query['project_id']).save(**body))
    register = FileRegister(workspace, query['project_id'])
    if path == BUILDING:
        if (set(body)-{'folder','building','section','stage'} or 'folder' not in body
                or not all(isinstance(value,str) for value in body.values())):
            raise ValueError('Укажите папку и здание или этап')
        return handler.send(register.set_building_folder(**body))
    if set(body)-{'section','limit','building','stage'} or not all(isinstance(body.get(key,''),str) for key in ('section','building','stage')):
        raise ValueError('Укажите этап, здание, раздел и предел количества PDF')
    return handler.send(register.scan(**body))
