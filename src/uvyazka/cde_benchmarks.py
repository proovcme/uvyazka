"""Versioned reference marks. Keep the survey's actual reference even after replacement."""
from datetime import date
import json

from . import cde_publish as pub
from .cde_review import _date
from .core import connection, encode, now
from .lifecycle import _table
from .review_work import text


def listing(db,keys):
    if not keys or not _table(db,"cde_benchmarks"):
        return []
    seen=set()
    result=[]
    for row in db.execute("select * from cde_benchmarks order by id desc"):
        if row["source_id"] not in keys:
            continue
        data=json.loads(row["payload"])
        identity=row["source_id"],data["name"].casefold()
        state="replaced" if identity in seen else "expired" if _date(data["until"])<date.today() else "active"
        seen.add(identity)
        result.append(dict(id=row["id"],source_id=row["source_id"],state=state,**data))
    return result


def save(ws,project,key,*,name,datum,height_m,accuracy,basis,since,until,expected=0):
    from .cde_survey import number
    if type(expected)!=int or not _date(since)<=date.today() or _date(until)<_date(since):
        raise ValueError("Проверьте начало и конец срока действия паспорта")
    data=dict(name=text(name,"репер",160).strip(),datum=text(datum,"система высот",180).strip(),
              height_m=number(height_m),accuracy=text(accuracy,"класс точности",100).strip(),
              basis=text(basis,"основание отметки",500),since=since,until=until,
              actor=pub.principal(),recorded_at=now(),previous=expected or None)
    with connection(ws.db_path(project)) as db:
        db.execute("begin immediate")
        pub.require(db,key,"publisher")
        current=next((x for x in listing(db,{key}) if x["name"].casefold()==data["name"].casefold()),None)
        if expected!=(current or {}).get("id",0):
            raise ValueError("Паспорт изменился или уже существует. Обновите список реперов")
        if current and since<current["since"]:
            raise ValueError("Начало действия раньше предыдущей редакции")
        db.execute("""create table if not exists cde_benchmarks(
                   id integer primary key,source_id text not null,payload text not null)""")
        mark=db.execute("insert into cde_benchmarks(source_id,payload) values(?,?)",(key,encode(data))).lastrowid
    return dict(id=mark,**data)


def bind(db,key,vertical,settings):
    if not vertical:
        return
    passport=settings.get("passport")
    items=listing(db,{key})
    match=next((p for p in items if p["name"].casefold()==vertical["benchmark"].casefold()),None)
    if not match and passport in (None,""):
        return
    if not match or type(passport)!=int or match["id"]!=passport or match["state"]!="active":
        raise ValueError("Выберите действующий паспорт исходного репера")
    if match["datum"].casefold()!=vertical["datum"].casefold():
        raise ValueError("Система высот отличается от паспорта")
    measured=settings.get("measured")
    if not _date(match["since"])<=_date(measured)<=min(date.today(),_date(match["until"])):
        raise ValueError("Проверьте дату измерений и срок действия паспорта")
    vertical["passport"]={k:match[k] for k in ("id","height_m","accuracy","since","until","basis")}
    vertical["measured"]=measured


def problem(marks,vertical):
    if not vertical:
        return
    passport=vertical.get("passport")
    current=next((p for p in marks if p["name"].casefold()==vertical["benchmark"].casefold()),None)
    if not passport:
        if current:
            return "Появился паспорт репера"
        return
    if not current or current["id"]!=passport["id"]:
        return "Паспорт репера заменён"
    if current["state"]!="active":
        return "Истёк срок действия паспорта"
