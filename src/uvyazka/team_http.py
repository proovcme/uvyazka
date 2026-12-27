"""Authenticated collaboration on one project. The personal dashboard stays local."""
import hmac
from http.cookies import SimpleCookie, CookieError
from http.server import ThreadingHTTPServer
import json
import re
import time
from urllib.parse import parse_qs, urlparse

from .core import connection
from .dashboard import STATIC, make_handler
from .meeting_work import MeetingWork, MeetingConflict
from .web_access import Access

_READ = {
    '/api/project-registers/search','/api/project-diagrams','/api/project-registers/list','/api/project-registers/rows',
    '/api/project-registers/record','/api/project-registers/evidence','/api/project-registers/xlsx',
    '/api/project-registers/object-documents','/api/meetings/work','/api/meetings/history',
    '/api/project-registers/object-library','/api/project-registers/pinned-pdf',
    '/api/source','/api/pdf','/api/page-image',
}
_LOGIN = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Вход в Увязку</title>
<link rel="stylesheet" href="/project-shell.css"><link rel="stylesheet" href="/project-diagrams.css"><script type="module" src="/sharing.js"></script>
</head><body class="wa-login"><main class="wa" id="team-login"></main></body></html>"""


def _read(handler):
    length=int(handler.headers.get('Content-Length',0))
    if (handler.headers.get('Transfer-Encoding') or handler.headers.get_content_type()!='application/json'
            or not 2<=length<=32768):
        raise ValueError("Ожидается запрос в формате JSON.")
    handler.connection.settimeout(15)
    data=json.loads(handler.rfile.read(length))
    if not isinstance(data,dict):
        raise ValueError("Проверьте переданные данные.")
    return data


def _notes(workspace, project_id, actor=None, text=None):
    with connection(workspace.db_path(project_id)) as db:
        db.execute("""create table if not exists project_notes (
                      id integer primary key, stamp integer, actor text, body text)""")
        if actor:
            if not isinstance(text,str) or not 1<=len(text.strip())<=2000:
                raise ValueError("Введите сообщение до 2 000 символов.")
            db.execute("insert into project_notes(stamp,actor,body) values(?,?,?)",
                       (int(time.time()),actor,text.strip()))
        return [dict(r) for r in db.execute("select * from project_notes order by id desc limit 100")]


def admin_view(workspace, project_id, token):
    return dict(**Access(workspace,project_id).status(),write_token=token,notes=_notes(workspace,project_id))


def manage(handler, workspace, query):
    try:
        project=parse_qs(query)['project_id'][0]
        body=_read(handler)
        if body.get('action')=='note':
            return handler.send(_notes(workspace,project,'Администратор',body.get('text')))
        return handler.send(Access(workspace,project).manage(**body))
    except (TypeError,AttributeError,KeyError):
        return handler.send({'error':'Проверьте параметры участника.'},status=400)


def team_handler(workspace, project, origin=None):
    access=Access(workspace,project)
    if origin and not re.fullmatch(r'https://[a-zA-Z0-9.-]+(:[0-9]{1,5})?',origin):
        raise ValueError('Укажите HTTPS-адрес веб-версии без пути.')
    cookie_name=('__Host-' if origin else '') + 'uvteam_' + project.encode().hex()

    class Team(make_handler(workspace)):
        def _local(self):
            return self.headers.get('Host') in {f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}

        def _auth(self):
            try:
                cookies=SimpleCookie(self.headers.get('Cookie',''))
                token=cookies[cookie_name].value if cookie_name in cookies else ''
            except CookieError:
                token=''
            return token,access.member(token)

        def _cookie(self,value):
            age=28800 if value else 0
            return {'Set-Cookie':f'{cookie_name}={value}; Path=/; Max-Age={age}; HttpOnly; SameSite=Strict'
                    + ('; Secure' if origin else '')}

        def _deny(self,status=403):
            self.send({'error':'Войдите снова.' if status==401 else 'Нет доступа к действию.'},status=status)

        def do_HEAD(self):
            self._deny()

        def do_OPTIONS(self):
            self._deny()

        def do_GET(self):
            if not self._local():
                return self._deny()
            req=urlparse(self.path)
            if req.path in ('/sharing.js','/project-shell.css','/project-diagrams.css'):
                return super().do_GET()
            _,user=self._auth()
            if not user:
                if req.path=='/':
                    return self.send(_LOGIN,'text/html; charset=utf-8')
                return self._deny(401)
            if user['role']=='scoped':
                if req.path=='/':
                    return self.send(_LOGIN.replace('id="team-login"', 'id="team-scope"'),
                                     'text/html; charset=utf-8')
                if req.path=='/api/scope' and not req.query:
                    try:
                        return self.send(dict(**access.scoped_rows(user), name=user['name'], write_token=user['csrf']))
                    except ValueError:
                        return self._deny()
                return self._deny()
            if req.path=='/' or re.fullmatch(r'/[a-z0-9-]+\.(js|css)',req.path):
                return super().do_GET()
            public={k:user[k] for k in ('login','name','role')}
            if req.path=='/api/projects':
                name=workspace.project(project)['name']
                return self.send(dict(projects=[dict(id=project,project_id=project,name=name)],
                                      default_project=project,team=public))
            if req.path=='/api/meetings/runtime':
                return self.send(dict(write_token=user['csrf'],audio_available=False))
            if parse_qs(req.query).get('project_id')!=[project]:
                return self._deny()
            if req.path=='/api/sharing':
                return self.send(dict(team=public,write_token=user['csrf'],notes=_notes(workspace,project)))
            if req.path not in _READ:
                return self._deny()
            return super().do_GET()

        def do_POST(self):
            if not self._local() or self.headers.get('Origin')!=(origin or 'http://'+self.headers['Host']):
                return self._deny()
            req=urlparse(self.path)
            try:
                data=_read(self)
                if req.path=='/api/signin':
                    token=access.signin(**data)
                    return self.send({'ok':True},extra_headers=self._cookie(token))
                token,user=self._auth()
                if not user:
                    return self._deny(401)
                if not hmac.compare_digest(self.headers.get('X-Uvyazka-Token','').encode(),user['csrf'].encode()):
                    return self._deny()
                if req.path=='/api/signout':
                    access.signout(token)
                    return self.send({'ok':True},extra_headers=self._cookie(''))
                if user['role']!='editor' or parse_qs(req.query).get('project_id')!=[project]:
                    return self._deny()
                actor=f"{user['name']} ({user['login']})"
                if req.path=='/api/sharing' and data.get('action')=='note':
                    return self.send(_notes(workspace,project,actor,data.get('text')))
                work=MeetingWork(workspace,project)
                if req.path=='/api/meetings/propose':
                    if data.get('task_id') and not data.get('task_version'):
                        raise MeetingConflict('Откройте свежую версию поручения.')
                    return self.send(work.propose(task=data['task'],task_id=data.get('task_id'),
                        reason=data.get('reason',''),task_version=data.get('task_version'),origin='human',
                        actor=actor))
                if req.path=='/api/meetings/decide':
                    return self.send(work.decide(data['proposal_id'],data['decision'],data.get('task'),actor=actor,
                                                 account=user['login']))
                return self._deny()
            except MeetingConflict as exc:
                self.send({'error':str(exc)},status=409)
            except ValueError as exc:
                self.send({'error':str(exc)},status=400)
            except (TypeError,AttributeError,KeyError):
                self.send({'error':'Проверьте параметры запроса.'},status=400)

    return Team


def serve(workspace, project, port, origin):
    with ThreadingHTTPServer(("127.0.0.1",port),team_handler(workspace,project,origin)) as server:
        base=origin or f"http://127.0.0.1:{server.server_port}"
        Access(workspace,project).publish(base)
        print(f"Увязка · {project} · {base}",flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
