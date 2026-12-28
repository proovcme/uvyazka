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
        registers = ProjectRegisters(workspace,"test")
        registers.save('organizations','Company',[dict(id='name',label='Name')],[dict(id='co',cells=['Co'])])
        registers.replace_links('objects','organizations',[dict(left_row='unit',right_row='co',basis='Linked')])
        invitation=access.manage('invite','limited','Limited','scoped',organization='co',section='objects')
        _,cookie=call("/api/signin",dict(invitation,password="demo passphrase only"))
        guest=(cookie.split(";")[0],"")
        data,_=call("/api/scope",user=guest)
        assert data["rows"]==[dict(object="Цех",stage=None,position=None)]
        guest=(guest[0],data['write_token'])
        feed = "/api/project-diagrams"+scope+"&section=events"
        for endpoint in (work, "/api/projects", "/api/project-diagrams"+scope, feed,
                         "/api/project-registers/list"+scope,"/api/scope?section=objects","/api/sharing"+scope):
            call(endpoint,user=guest,expected=403)
        call(post,{},guest,403)
        call("/api/signout",{},guest)
        call("/api/scope",user=guest,expected=401)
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
        assert entry["decision_account"] == "two"
        from uvyazka.im_journal import journal
        latest = journal(workspace, "test", "meeting")["items"][0]
        assert latest["account"] == "two" and latest["actor"] == "User two (two)"
        call("/api/sharing"+scope,dict(action="note",text="Message"),a)
        assert call("/api/sharing"+scope,user=v)[0]['notes'][0]['actor']=="User one (one)"
        events = call(feed,user=v)[0]
        assert [r["after"]["name"] for r in events["tasks"]] == ["A", "Задача"]
        assert events["tasks"][0]["before"]["name"] == "Задача"
        assert events["tasks"][0]["decided_by"] == "User two (two)"
        assert events["notes"][0]["body"] == "Message"
        assert "write_token" not in events
        call("/api/project-diagrams?project_id=other&section=events",user=v,expected=403)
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
    registers.save('bim-models','Models',[dict(id='file', label='File')],
                   [dict(id="sample",cells=['sample.ifc'])],expected_revision=0)
    registers.replace_links("bim-models","objects",
                            [dict(left_row="sample",right_row="unit",basis="Model register")])
    assert "model_links" not in overview(workspace,"test")
    plan = overview(workspace,"test",models=True)
    assert plan["model_links"] == {"sample":["unit"]}
    assert plan["offline_roots"] == []

def test_timeline_sources(workspace):
    from uvyazka.project_events import timeline

    assert not timeline(workspace, "test")["tasks"]
    registers = ProjectRegisters(workspace, "test")
    registers.save("objects","Objects",[dict(id="object",label="Object")],
                   [dict(id="unit",cells=["Unit"])],expected_revision=0)
    registers.save("correspondence","Mail",
                   [dict(id=k,label=k) for k in ("subject","date","notes","due")],
                   [dict(id="mail",cells=["Message","2025-03-04","11:22:33 мск. Note","2025-05-01"]),
                    dict(id="undated",cells=["No date",None,None,"2025-05-01"])],expected_revision=0)
    registers.replace_links("correspondence","objects",
                            [dict(left_row="mail", right_row="unit", basis="Example")])
    data = timeline(workspace, "test")["timeline"]
    assert data["correspondence"] == [dict(id="mail",subject="Message",date="2025-03-04",
                                           clock="11:22:33",objects=["unit"])]
    assert not data["documents"]


def test_scoped_read_only(workspace):
    registers = ProjectRegisters(workspace, "test")
    def save(register, fields, records):
        registers.save(register, register, [dict(id=k,label=k) for k in fields],
                       [dict(id=k,cells=v) for k,v in records.items()])
    save("organizations", ["name"], {"first":["Alpha"], "second":["Beta"]})
    save("meeting-actions", ["name","due","status","next_action"],
         {"a":["One","2030-01-02","Open","Private"],"b":["Two",None,"Open","Private"]})
    save("objects", ["object","stage","position","basis"], {"x":["Plant","A","1","Private"]})
    for reg, pairs in (("meeting-actions",[("a","first"),("b","second")]),("objects",[("x","first")])):
        registers.replace_links(reg, "organizations", [
            dict(left_row=a,right_row=b,basis="Private") for a,b in pairs])
    access = Access(workspace, "test")
    for section,organization in (("objects","missing"), ("budget","first"), ("","")):
        with pytest.raises(ValueError):
            access.manage("invite","guest","Guest","scoped",organization=organization,section=section)
    invitation = access.manage("invite","guest","Guest","scoped",organization="first",section="meeting-actions")
    assert overview(workspace,"test")["object_links"] == {"x":["organizations"]}
    token = access.signin(password="sample local passphrase",**invitation)
    user = access.member(token)
    assert access.scoped_rows(user)["rows"] == [dict(name="One",due="2030-01-02",status="Open")]
    revision = access.status()["members"][0]["revision"]
    access.manage("role","guest",role="scoped",revision=revision,organization="first",section="objects")
    assert access.member(token) is None
    token = access.signin("guest","sample local passphrase")
    assert access.scoped_rows(access.member(token))["rows"] == [dict(object="Plant",position="1",stage="A")]
    access.manage("block","guest",revision=revision+1)
    assert access.member(token) is None


def test_separate_issuer_and_sender(workspace):
    from uvyazka.project_library import library
    registers = ProjectRegisters(workspace, "test")
    registers.save("objects","Objects",[dict(id="object",label="Name")],[dict(id="a",cells=["Plant"])])
    registers.save("documents","Files",[dict(id=k,label=k) for k in
                   ("file","object_id","issuer","issuer_id","sent_by","sent_by_id","issuer_basis")],
                   [dict(id="s",cells=["sheet.pdf","a","Design","d","Builder","b","Title"],source_path="sheet.pdf"),
                    dict(id="t",cells=["other.pdf","a",None,None,"Builder","b","Mail"],source_path="other.pdf")])
    docs = {r["row_id"]:r for r in library(workspace,"test","a")["items"]}
    assert docs["s"]["parties"] == dict(issuer="Design",issuer_id="d",sent_by="Builder",sent_by_id="b")
    assert docs["t"]["parties"] == dict(sent_by="Builder",sent_by_id="b")
