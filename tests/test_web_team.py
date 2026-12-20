from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from uvyazka.core import Workspace
from uvyazka.team_http import team_handler
from uvyazka.web_access import Access
from uvyazka.project_diagrams import overview
from uvyazka.project_registers import ProjectRegisters


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    w = Workspace(tmp_path / "state")
    w.create_project("test", "Проект", root)
    return w


def test_browser_rights_and_history(workspace):
    access = Access(workspace, "test")
    server = ThreadingHTTPServer(("127.0.0.1", 0), team_handler(workspace, "test"))
    base = f"http://127.0.0.1:{server.server_port}"
    Thread(target=server.serve_forever, daemon=True).start()

    def call(path, body=None, user=("", ""), expected=200, origin=base):
        headers = {"Content-Type": "application/json", "Origin":origin,
                   "Cookie":user[0], "X-Uvyazka-Token":user[1]}
        data = json.dumps(body).encode() if body is not None else None
        try:
            resp = urlopen(Request(base+path, data, headers), timeout=12)
        except HTTPError as exc:
            resp = exc
        with resp:
            assert resp.status == expected, (resp.status, path)
            return json.load(resp), resp.headers.get("Set-Cookie", "")

    def enroll(login, role):
        inv = access.manage("invite",login,"User "+login,role)
        data = dict(inv,password="demo passphrase only")
        _,cookie = call("/api/signin",data)
        assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
        call("/api/signin",data,expected=400)
        cookie=cookie.split(";")[0]
        token = call("/api/meetings/runtime",user=(cookie,''))[0]["write_token"]
        return cookie,token

    try:
        scope = "?project_id=test"
        post = "/api/meetings/propose"+scope
        decide = "/api/meetings/decide"+scope
        work = "/api/meetings/work"+scope
        call(work,expected=401)
        a,b,v = enroll("one","editor"), enroll("two","editor"), enroll("read","reader")
        call(work,user=v)
        ProjectRegisters(workspace,"test").save('objects','Объекты',[dict(id='object', label='Название')],
                                               [dict(id="unit",cells=['Цех'])])
        library="/api/project-registers/object-library?object_id=unit&project_id="
        call(library+"test",expected=401)
        call(library+"other",user=v,expected=403)
        assert call(library+"test",user=v)[0]=={"items":[]}
        call("/api/project-registers/pinned-pdf?project_id=other",user=v,expected=403)
        call("/api/project-diagrams?project_id=other",user=a,expected=403)
        call("/api/sharing"+scope,dict(action="invite"),a,403)
        call("/api/intake/start"+scope,{},a,403)
        call(post,{},v,403)
        call(post,{},(a[0],b[1]),403)
        call(post,{},a,403,origin="https://other.invalid")
        new=call(post,dict(task=dict(name="Задача")),a)[0]
        call(decide,dict(proposal_id=new["id"],decision="accepted"),a)
        task = call(work,user=b)[0]["tasks"][0]
        edit = dict(task_id=task['id'],task_version=task['version'])
        drafts = [call(post,dict(edit,task=dict(name=n)),u)[0]["id"]
                  for n,u in [("A",a),("B",b)]]
        call(decide,dict(proposal_id=drafts[0],decision="accepted"),b)
        call(decide,dict(proposal_id=drafts[1],decision="accepted"),a,409)
        call(post,dict(edit,task=dict(name="C")),a,409)
        entry=call("/api/meetings/history"+scope+"&task_id="+task["id"],user=v)[0]["items"][0]
        assert entry['proposed_by']=="User one (one)" and entry['decided_by']=="User two (two)"
        call("/api/sharing"+scope,dict(action="note",text="Message"),a)
        assert call("/api/sharing"+scope,user=v)[0]['notes'][0]['actor']=="User one (one)"
        access.manage("block","one",revision=2)
        call(work,user=a,expected=401)
        call("/api/signout",{},b)
        call(work,user=b,expected=401)
    finally:
        server.shutdown()
        server.server_close()


def test_single_use_code(workspace):
    access=Access(workspace,'test')
    inv=access.manage('invite','sample','Example','reader')
    def use(_):
        try:
            return access.signin(password='sample passphrase',**inv)
        except ValueError:
            return ''
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(bool(v) for v in pool.map(use,range(2)))==1


def test_diagram_registers(workspace):
    assert not overview(workspace,"test")['objects']
    registers=ProjectRegisters(workspace,"test")
    registers.save('objects','Объекты',[dict(id='object', label='Название')],
                   [dict(id="unit",cells=['Цех'])],expected_revision=0)
    assert overview(workspace,"test")['objects']==[dict(id='unit',object='Цех')]
