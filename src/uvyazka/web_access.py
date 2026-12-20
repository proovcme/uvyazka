"""Per-project invitations and browser sessions. Credentials stay outside project exports."""
import hashlib
import hmac
import re
import secrets
import threading
import time
from .core import connection

_SCHEMA = """
create table if not exists members (
    project text, login text, name text not null, role text not null, revision integer not null,
    invite text, until_at integer, salt blob, verifier blob, primary key(project,login));
create table if not exists sessions (
    token text primary key, project text, login text, expires integer not null, csrf text not null);
create table if not exists failures (project text, login text, stamp integer);
create table if not exists endpoints (project text primary key, origin text);
create table if not exists access_events (project text, stamp integer, actor text, action text);
"""
_slots = threading.BoundedSemaphore(2)


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _password(password, salt):
    if not _slots.acquire(timeout=3):
        raise ValueError("Повторите вход через несколько секунд.")
    try:
        return hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=3, maxmem=67108864)
    finally:
        _slots.release()


class Access:
    def __init__(self, workspace, project):
        workspace.project(project)
        self.key = project
        self.db = workspace.home / "web-access.sqlite3"
        with connection(self.db) as db:
            db.executescript(_SCHEMA)

    def publish(self, origin):
        with connection(self.db) as db:
            db.execute("insert or replace into endpoints values (?,?)", (self.key, origin))

    def status(self):
        with connection(self.db, readonly=True) as db:
            origin = db.execute("select origin from endpoints where project=?", (self.key,)).fetchone()
            rows = db.execute("""select name,login,role,revision,
                    case when role='disabled' then 'Доступ закрыт' when verifier is not null then 'Активен'
                    when until_at>? then 'Ожидает входа' else 'Код истёк' end as state
                    from members where project=? order by name""", (time.time(), self.key))
            events = db.execute("""select stamp,actor,action from access_events
                  where project=? order by rowid desc limit 40""", (self.key,))
            return dict(members=[dict(r) for r in rows], events=[dict(r) for r in events],
                        origin=origin[0] if origin else "")

    def manage(self, action, login, name="", role="reader", revision=None):
        login = login.strip().casefold()
        name = name.strip()
        if (not re.fullmatch(r'[\w.@+-]{2,100}', login) or len(name)>100
                or role not in ('reader','editor') or action not in ('invite','block','role','reset')):
            raise ValueError("Укажите логин и права участника.")
        stamp = int(time.time())
        token = secrets.token_urlsafe(24) if action in ('invite','reset') else ''
        with connection(self.db) as db:
            db.execute("begin immediate")
            old = db.execute("select * from members where project=? and login=?", (self.key, login)).fetchone()
            if action == 'invite':
                if old or not name:
                    raise ValueError("Проверьте имя и уникальность логина.")
                db.execute("insert into members values(?,?,?,?,1,?,?,null,null)",
                           (self.key,login,name,role,_digest(token),stamp+86400))
            else:
                if not old or old['revision']!=revision:
                    raise ValueError("Запись изменилась. Обновите список.")
                if action=='block':
                    role='disabled'
                if action=='role' and old['role']=='disabled':
                    raise ValueError("Для восстановления доступа создайте новый код.")
                db.execute("update members set role=?,revision=revision+1 where project=? and login=?",
                           (role,self.key,login))
                if action in ('reset','block'):
                    db.execute("""update members set invite=?,until_at=?,salt=null,verifier=null
                                  where project=? and login=?""",
                               (_digest(token) if token else None, stamp+86400 if token else 0,self.key,login))
                db.execute("delete from sessions where project=? and login=?", (self.key,login))
            event = {'invite':'Приглашение','reset':'Новый код','block':'Доступ закрыт','role':'Изменение прав'}[action]
            label = {'editor':'редактор','reader':'чтение','disabled':'закрыт'}[role]
            db.execute("insert into access_events values(?,?,?,?)",
                       (self.key, stamp, 'Администратор', f'{event} · {login} · {label}'))
        return dict(login=login, code=token)

    def signin(self, login, password, code=""):
        login = login.strip().casefold()
        stamp = int(time.time())
        if len(login)>100 or not 12<=len(password)<=256 or len(code)>100:
            raise ValueError("Укажите логин и пароль от 12 до 256 символов.")
        with connection(self.db) as db:
            db.execute("begin immediate")
            db.execute("delete from failures where stamp<?", (stamp-300,))
            hits = db.execute("select count(*),sum(login=?) from failures where project=?", (login,self.key)).fetchone()
            if hits[0]>=100 or (hits[1] or 0)>=8:
                raise ValueError("Много попыток входа. Подождите пять минут.")
            attempt = db.execute("insert into failures values(?,?,?)",(self.key,login,stamp)).lastrowid
            old = db.execute("select * from members where project=? and login=?", (self.key,login)).fetchone()
        salt = old['salt'] if old and old['salt'] else secrets.token_bytes(16)
        verifier = _password(password, salt)
        error = ValueError("Не удалось войти. Проверьте логин, пароль и срок кода.")
        if not old or old['role']=='disabled':
            raise error
        first = old['verifier'] is None
        if first:
            if not code or old['until_at']<=stamp or not hmac.compare_digest(_digest(code),old['invite'] or ''):
                raise error
        elif code or not hmac.compare_digest(verifier,old['verifier']):
            raise error
        token = secrets.token_urlsafe(32)
        with connection(self.db) as db:
            db.execute('begin immediate')
            if first:
                changed=db.execute("""update members set salt=?,verifier=?,invite=null,until_at=0,revision=revision+1
                        where project=? and login=? and revision=? and verifier is null""",
                        (salt,verifier,self.key,login,old['revision'])).rowcount
            else:
                changed=db.execute("select 1 from members where project=? and login=? and revision=?",
                                   (self.key,login,old['revision'])).fetchone()
            if not changed:
                raise error
            db.execute("delete from failures where rowid=? and project=? and login=?",(attempt,self.key,login))
            db.execute("delete from sessions where expires<=?",(stamp,))
            db.execute("insert into sessions values(?,?,?,?,?)",
                       (_digest(token),self.key,login,stamp+28800,secrets.token_urlsafe(24)))
            db.execute("insert into access_events values(?,?,?,?)",(self.key,stamp,login,'Вход'))
        return token

    def member(self, token):
        if not token:
            return None
        with connection(self.db,readonly=True) as db:
            row=db.execute("""select name,login,role,csrf from members join sessions using(project,login)
                       where project=? and token=? and expires>? and role in ('editor','reader')""",
                       (self.key,_digest(token),int(time.time()))).fetchone()
            return dict(row) if row else None

    def signout(self, token):
        with connection(self.db) as db:
            db.execute("delete from sessions where token=? and project=?",(_digest(token),self.key))
