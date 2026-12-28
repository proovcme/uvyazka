"""Editable project process assignments shared by the dashboard and MCP."""

from uuid import uuid4

from .core import connection
from .file_register import FileRegister

SQL = '''create table if not exists file_register_participants(
    id text primary key, revision integer not null,
    process text not null, kind text not null, name text not null,
    organization text not null, role text not null,
    stage text not null, building text not null, section text not null,
    unique(process, kind, name, organization, role, stage, building, section))'''
FIELDS = ('process','kind','name','organization','role','stage','building','section')


class ProjectParticipants:
    def __init__(self, workspace, project_id):
        self.register = FileRegister(workspace, project_id)

    def rows(self, stage='', building='', section='', process=''):
        filters = dict(stage=stage, building=building, section=section)
        if any(not isinstance(value,str) or len(value)>180 for value in [*filters.values(),process]):
            raise ValueError('Некорректный фильтр участников')
        conditions = [f"({key}='' or {key}=?)" for key,value in filters.items() if value]
        arguments = [value for value in filters.values() if value]
        where = ' where ' + ' and '.join(conditions) if conditions else ''
        with connection(self.register.db_path, readonly=True) as db:
            if not db.execute("select 1 from sqlite_master where name='file_register_participants'").fetchone():
                return dict(processes=[], items=[])
            names = [row[0] for row in db.execute(
                'select distinct process from file_register_participants'+where+' order by casefold(process)', arguments)]
            if process:
                conditions.append('process=?')
                arguments.append(process)
                where = ' where ' + ' and '.join(conditions)
            items = [dict(row) for row in db.execute('select * from file_register_participants'+where+
                     ' order by casefold(process),casefold(role),casefold(name),id', arguments)]
        return dict(processes=names, items=items)

    def save(self, process, kind, name, role, organization='', stage='', building='', section='', id='', revision=0):
        args = locals()
        if any(not isinstance(args[field],str) for field in FIELDS):
            raise ValueError('Поля участия должны быть строками')
        data = {field:args[field].strip() for field in FIELDS}
        if (not all(data[key] for key in ('process','role','name')) or data['kind'] not in {'organization','person'}
                or any(len(value)>180 or any(ord(char)<32 for char in value) for value in data.values())):
            raise ValueError('Укажите процесс, роль и имя участника')
        if not isinstance(id,str) or type(revision) is not int or revision<0 or (not id and revision):
            raise ValueError('Некорректная версия записи участия')
        if data['kind']=='organization':
            data['organization'] = ''
        if stage or building or section:
            self.register.rows(data['section'],kind='files',limit=1,building=data['building'],stage=data['stage'])
        values = tuple(data.values())
        with connection(self.register.db_path) as db:
            db.execute('begin immediate')
            db.execute(SQL)
            if id:
                current = db.execute('select * from file_register_participants where id=?',(id,)).fetchone()
                if current is None or current['revision']!=revision:
                    raise ValueError('Запись участия изменилась. Обновите список.')
                duplicate = db.execute('select id from file_register_participants where '+
                                       ' and '.join(f'{key}=?' for key in FIELDS), values).fetchone()
                if duplicate and duplicate['id']!=id:
                    raise ValueError('Такая связь уже есть в процессе')
                revision += 1
                db.execute('update file_register_participants set revision=?,'+
                           ','.join(f'{key}=?' for key in FIELDS)+' where id=?', (revision,*values,id))
            else:
                id = uuid4().hex
                cursor = db.execute('insert or ignore into file_register_participants values (?,?,?,?,?,?,?,?,?,?)',
                                    (id,1,*values))
                if not cursor.rowcount:
                    raise ValueError('Такая связь уже есть в процессе')
                revision = 1
            from .im_journal import mutation
            mutation(db,"participant",id,data["name"],{k:current[k] for k in FIELDS} if revision>1 else {},
                     data,revision=revision)
        return dict(id=id,revision=revision,**data)
