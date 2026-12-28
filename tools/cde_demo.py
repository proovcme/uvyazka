"""Ephemeral loopback WebDAV fixture. Conditional creation in memory only."""
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import threading
from urllib.parse import quote,unquote,urlsplit
from xml.sax.saxutils import escape

from uvyazka.cde import access


@contextmanager
def webdav(tls=None,users=None):
    files={name:body.encode("utf-8") for name,body in {
        "01 Проектная документация/ТЗ заказчика.txt":"Насосная станция. Не менее двух рабочих и одного резервного насоса.",
        "02 Рабочая документация/ОВ/Насосы.csv":"Марка,Количество\nН-140,2\nРезерв,1",
        "03 Исполнительная документация/Обмер.txt":"Длина трубопровода по обмеру 8 м.",
        "Реестр оборудования.csv":"Марка,Исполнение\nН-140,Основной\nН-141,Резервный",
        "Пояснительная записка.txt":"Учебная насосная. Редакция 1. Два рабочих насоса.",
        "График поставок.csv":"Партия,План\nП-25,11.04.2026",
        "Протокол № 17.txt":"Учебный протокол № 17. Запросить паспорт и расчёт резерва."}.items()}
    lock=threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        def allowed(self,write=False):
            if users is None:
                return True
            mode=users.get(self.headers.get("Authorization"))
            if not mode or (write and mode!="writer"):
                self.send_error(403 if mode else 401)
                return False
            return True
        def log_message(self,*args):
            pass
        def send_bytes(self,status,raw,mime,etag=None):
            self.send_response(status)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(raw)))
            if etag:
                self.send_header("ETag",etag)
            self.end_headers()
            self.wfile.write(raw)
        def do_PROPFIND(self):
            length=int(self.headers.get("Content-Length",0))
            if not 0<=length<=8192:
                return self.send_error(413)
            self.rfile.read(length)
            if not self.allowed():
                return
            if self.headers.get("Depth")!="1":
                return self.send_error(403)
            folder=unquote(urlsplit(self.path).path).lstrip("/")
            paths={folder}
            for path in files:
                if path.startswith(folder):
                    child,slash,_=path[len(folder):].partition("/")
                    paths.add(folder+child+slash)
            xml='<D:multistatus xmlns:D="DAV:">'
            for path in sorted(paths):
                body=files.get(path)
                props='<D:resourcetype><D:collection/></D:resourcetype>' if body is None else (
                    f'<D:resourcetype/><D:getetag>"{hashlib.sha256(body).hexdigest()}"</D:getetag>'
                    f'<D:getcontentlength>{len(body)}</D:getcontentlength>')
                xml+=f'<D:response><D:href>/{escape(quote(path))}</D:href><D:propstat><D:prop>{props}</D:prop>'
                xml+='<D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>'
            self.send_bytes(207,(xml+'</D:multistatus>').encode(),"application/xml")
        def do_PUT(self):
            name=unquote(urlsplit(self.path).path).lstrip("/")
            size=int(self.headers.get("Content-Length",0))
            if self.headers.get("If-None-Match")!="*" or not 0<size<=8*1024*1024:
                return self.send_error(403)
            body=self.rfile.read(size)
            if not self.allowed(write=True):
                return
            if name.startswith("Только чтение/"):
                return self.send_error(403)
            with lock:
                if name in files:
                    return self.send_error(412)
                files[name]=body
            self.send_bytes(201,b"","text/plain")
        def do_GET(self):
            if not self.allowed():
                return
            body=files.get(unquote(urlsplit(self.path).path).lstrip("/"))
            if body is None:
                return self.send_error(404)
            tag='"'+hashlib.sha256(body).hexdigest()+'"'
            if self.headers.get("If-Match") not in (None,tag):
                return self.send_error(412)
            self.send_bytes(200,body,"application/octet-stream",tag)
    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        if tls:
            server.socket=tls.wrap_socket(server.socket,server_side=True)
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:
            yield f"{'https' if tls else 'http'}://127.0.0.1:{server.server_port}/",files
        finally:
            server.shutdown()
            worker.join()


def seed(ws,url,files):
    data=access(ws,"example",action="connect",name="Насосная · Документы заказчика",kind="webdav",address=url)
    key=data["source"]["id"]
    name="Пояснительная записка.txt"
    access(ws,"example",action="pull",source_id=key,paths=[name,"Протокол № 17.txt"])
    files[name]="Учебная насосная. Редакция 2. Два рабочих насоса, один резервный.".encode()
    return key


def engineering_demo(ws,key,files):
    """Synthetic outgoing register with a revised file and a stale source."""
    from io import BytesIO
    from uvyazka.cde_publish import draft
    from uvyazka.cde import inventory
    p="example"
    def issue(path,body,action="draft",version=None):
        blob=body.encode()
        i=draft(ws,p,key,path,version,BytesIO(blob),len(blob))["issue"]
        def step(name):
            return access(ws,p,source_id=key,action=name,issue=i,reason="Учебная выдача",recipient="Служба заказчика")
        if action!="draft":
            step("share")
        if action=="publish":
            return step("publish")
    saved=issue("Ведомость поставки.csv","Марка;Количество\nН-1;2","publish")
    issue("Ведомость поставки.csv","Марка;Количество\nН-1;3","publish",saved["version"])
    issue("Перечень замечаний.txt","Проверить привязку насоса","share")
    issue("Акт осмотра.txt","Первичный осмотр")
    original=next(r for r in inventory(ws,p,key)["versions"] if r["path"]=="Пояснительная записка.txt")
    issue(original["path"],"Проверить требование о резерве","publish",original["version"])
    files["План насосной.dxf"]=b"0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1009\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n0\nLINE\n8\nAXES\n10\n0\n20\n0\n11\n1200\n21\n0\n0\nENDSEC\n0\nEOF\n"
    files["План насосной.dxf"]=files["План насосной.dxf"].replace(b"AC1009\n",b"AC1009\n9\n$INSUNITS\n70\n4\n")
    access(ws,p,source_id=key,action="pull",paths=["План насосной.dxf"])


def demo_snapshots(ws,key,files):
    from importlib.util import find_spec
    from uvyazka.cde_publish import read_model
    from uvyazka.cde import inventory
    if not find_spec("ezdxf"):
        return
    name="План насосной.dxf"
    original=next(r for r in inventory(ws,"example",key)["versions"] if r["path"]==name)
    read_model(ws,"example",key,original["version"])
    files[name]=files[name].replace(b"1200",b"1350")
    updated=access(ws,"example",source_id=key,action="pull",paths=[name])["results"][0]
    read_model(ws,"example",key,updated["version"])


def demo_reviews(ws,key,files):
    from datetime import date,timedelta
    from uvyazka.cde_packages import save,seal
    from uvyazka.cde_review import respond
    args=ws,"example",key
    names=["Общие данные","Баланс расходов","Перечень систем","Расчёт напора","Ведомость труб",
           "Параметры насосов","Ведомость арматуры","Узлы крепления","График монтажа","Кабельный журнал",
           "Опоры","Пусконаладка","Перечень сигналов","Старая схема"]
    result=[]
    for rev,indices in [(1,[*range(9),13]),(2,range(13))]:
        lines=[]
        for i in indices:
            path=names[i]+".txt"
            files[path]=f"{names[i]} · Пример {rev if i in range(5,9) else 1}".encode()
            version=access(ws,"example",source_id=key,action="pull",paths=[path])["results"][0]["version"]
            lines.append(dict(kind="main",code=f"НС-{i+1:02}",name=names[i],version=version))
        data=save(*args,title=f"Насосная · Выпуск {rev}",recipient="Служба заказчика",lines=lines,
                  series="НС-РД" if rev==2 else None)
        issue=seal(*args,**data,reason="Учебный комплект")["issue"]
        access(ws,"example",source_id=key,action="publish",issue=issue,recipient="Служба заказчика",reason="Учебная выдача")
        reasons={6:"Уточнить диаметр задвижки",9:"Добавить резервную линию"}
        items=[dict(code=l["code"],version=l["version"],status="returned" if i in reasons and rev==2 else "accepted",
                    reason=reasons.get(i)) for i,l in enumerate(lines) if rev==1 or i not in (4,8,11,12)]
        respond(*args,**data,evidence="Учебный протокол № "+str(rev),answered_on=date.today().isoformat(),
                due=(date.today()+timedelta(days=3)).isoformat(),items=items)
        result.append(data)
    return result


def demo_reissue(ws,key,files,last):
    from uvyazka.cde_packages import save,seal
    from uvyazka.cde import inventory
    args=ws,"example",key
    package=next(p for p in inventory(*args)["packages"] if p["id"]==last["package"])
    line=next(l for l in package["lines"] if l["code"]=="НС-07")
    previous=save(*args,title="Арматура · Монтаж",recipient="Монтажный участок",lines=[line])
    archive=seal(*args,**previous,reason="Учебный комплект")["issue"]
    access(ws,"example",source_id=key,action="publish",issue=archive,recipient="Монтажный участок",reason="Для монтажа")
    for path in ["Ведомость арматуры.txt","Кабельный журнал.txt"]:
        files[path]+=" · Исправлено".encode()
        item=access(ws,"example",source_id=key,action="pull",paths=[path])["results"][0]
        if path==line["path"]:
            version=item["version"]
    link=dict(before=line["code"],after="НС-07а",event=line["review"]["event"],confirm=True)
    data=save(*args,title="Насосная · Исправление 1",recipient=package["recipient"],
              lines=[dict(kind="main",code=link["after"],name=line["name"],version=version)],
              reissue=dict(package=package["id"],basis="Уточнён диаметр задвижки",links=[link]))
    issue=seal(*args,**data,reason="Исправление")["issue"]
    access(ws,"example",source_id=key,action="publish",issue=issue,recipient=package["recipient"],reason="Повторно")


def demo_alignment(ws,key,files,arrays=False,extended=False):
    from io import StringIO
    from math import cos,sin
    from uvyazka.cde_publish import read_model
    try:
        import ezdxf
    except ImportError:
        return
    for rev in (0,1):
        drawing=ezdxf.new("R2010")
        drawing.units=4
        space=drawing.modelspace()
        def xy(x,y):
            return (x*cos(.14)-y*sin(.14)+1100,x*sin(.14)+y*cos(.14)-640) if rev else (x,y)
        for x,y in [(0,0),(16000,0),(0,9200),(16000,9200)]:
            space.add_point((*xy(x,y),12000))
        for i,x in enumerate((2200,5800,9400,13000)):
            space.add_point((*xy(x+(3,8,24,4)[i]*rev,3600+(2,-4,12,6)[i]*rev),12000+rev*(6,-17,4,-3)[i]))
        inner=drawing.blocks.new("Benchmark",base_point=(10,0,20))
        inner.add_point((10,20,30))
        outer=drawing.blocks.new("Frame")
        outer.add_blockref("Benchmark",(20,0,40),dxfattribs={"rotation":90})
        for i,x in enumerate((4300,11400)):
            from math import degrees
            space.add_blockref("Frame",(*xy(x,8250),11950+rev*(13,-6)[i]),
                               dxfattribs={"rotation":degrees(.14)*rev})
        if arrays:
            grid=drawing.blocks.new("ControlGrid")
            grid.add_point((0,0,0))
            space.add_blockref("ControlGrid",(*xy(2000+225*rev,620+80*rev),12000-7*rev),dxfattribs={
                "rotation":degrees(.14+.018)*rev,"row_count":2,"column_count":3+rev,
                "column_spacing":3500+100*rev,"row_spacing":680+45*rev})
        if arrays:
            drawing.add_xref_def("Основа.dxf","SurveyRef")
            space.add_blockref("SurveyRef",(*xy(7500,7450),12000),dxfattribs={"rotation":degrees(.14)*rev})
        if extended:
            for x,y,z in [(16006,9208,12003),(15987,9200,12019)]:
                space.add_point((*xy(x,y),z))
        def box(x,y,w,h):
            space.add_lwpolyline([xy(x,y),xy(x+w,y),xy(x+w,y+h),xy(x,y+h)],close=True)
        box(0,0,16000,9200)
        box(200,200,15600,8800)
        for x in range(0,16000,4000):
            for y in (0,8900):
                box(x,y,300,300)
        for x in [2200,5800,9400,13000]:
            y=3600+(700 if x==9400 and rev else 0)
            box(x-800,y-1700,1600,3400)
            box(x-480,y-1270,960,1530)
            for a in range(6):
                space.add_line(xy(x-400,y-1100+a*180),xy(x+400,y-1100+a*180))
            space.add_circle(xy(x,y+940),490)
            space.add_line(xy(x,y+1430),xy(x,7300))
        box(1200,7300,13600,350)
        for x in (1000,14800):
            space.add_lwpolyline([(*xy(x,5000),0),(*xy(x,6100),-1),(*xy(x+500,6100),0),
                                  (*xy(x+500,5000),-1)],format="xyb",close=True)
        if rev:
            box(14200,600,1100,2300)
        out=StringIO()
        drawing.write(out)
        name="Станция · Координаты.dxf"
        files[name]=out.getvalue().encode()
        v=access(ws,"example",source_id=key,action="pull",paths=[name])["results"][0]
        read_model(ws,"example",key,v["version"])


    if arrays:
        ref=ezdxf.new("R2010")
        ref.units=4
        pin=ref.blocks.new("Slope")
        pin.add_point((100,200,30))
        pin.add_point((300,200,30))
        ref.modelspace().add_blockref("Slope",(0,0,0),dxfattribs={"extrusion":(0,0.6,0.8)})
        if extended:
            ref.add_xref_def("Реперы.dxf","Benchmarks")
            ref.modelspace().add_blockref("Benchmarks",(1000,0,0),dxfattribs={"xscale":1000,"yscale":1000,"zscale":1000})
        out=StringIO()
        ref.write(out)
        files["Основа.dxf"]=out.getvalue().encode()
        v=access(ws,"example",source_id=key,action="pull",paths=["Основа.dxf"])["results"][0]
        read_model(ws,"example",key,v["version"])


        if extended:
            marks=ezdxf.new("R2010")
            marks.units=6
            marks.modelspace().add_point((.35,.2,.01))
            out=StringIO()
            marks.write(out)
            files["Реперы.dxf"]=out.getvalue().encode()
            v=access(ws,"example",source_id=key,action="pull",paths=["Реперы.dxf"])["results"][0]
            read_model(ws,"example",key,v["version"])


def demo_control(ws,key,extended=False):
    from datetime import date
    from uvyazka.cde import inventory
    from uvyazka.cde_alignment import scene
    from uvyazka.cde_coordinates import save
    args=ws,"example",key
    inv=inventory(*args)
    pack=inv["packages"][0]
    copy=pack["copies"][0]
    access(ws,"example",source_id=key,action="copy_event",fields=dict(current=pack["id"],
           previous=copy["previous"],code=copy["code"],kind="notice",evidence="Учебное письмо № 19",
           occurred_on=date.today().isoformat()))
    drawings=[r["version"] for r in inv["versions"] if r["path"]=="Станция · Координаты.dxf"]
    if len(drawings)!=2:
        return
    view=scene(*args,*drawings)
    sources=[]
    for layer in view["layers"]:
        ids=[e["id"] for e in layer["entities"] if e["kind"]=="POINT"]
        sources.append(dict(dataset=layer["dataset"],handles=ids[:3],unit="mm",
                            system="Учебная",heights="Локальная",axes="X вправо, Y вверх"))
    reg=save(*args,version=drawings[0],previous=drawings[1],sources=sources,basis="Учебный пример · лист 2")
    from uvyazka.cde_survey import ingest
    from uvyazka.cde_benchmarks import save as passport
    from datetime import timedelta
    today=date.today()
    mark=passport(*args,name="Рп-1",datum="Локальная",height_m="12,000",accuracy="II",
                  basis="Учебный акт закрепления № 12",since=(today-timedelta(days=30)).isoformat(),
                  until=(today+timedelta(days=120)).isoformat())
    import base64
    points=[e for e in view["layers"][0]["entities"] if e["kind"]=="POINT"]
    if extended:
        near,points=points[8:10],points[:8]+points[10:]
    table=["id;x;y;z;before;after;tolerance_mm;tolerance_h_mm"]
    for i,e in enumerate(points):
        x,y=e["points"][0]
        h=e["id"]
        limit="" if i==3 else "10"
        table.append(f"ГП-{i+1:02};{x};{y};12000;{h};{h};{limit};10")
    original=ingest(*args,registration=reg["id"],filename="Опоры станции.csv",unit="mm",axes="xy",
           content=base64.b64encode("\n".join(table).encode()).decode(),basis="Учебное задание · раздел 4",confirmed=True,
           heights=dict(datum="Локальная",benchmark="Рп-1",before="Рп-1",after="Рп-1",confirmed=True,
                        passport=mark["id"],measured=today.isoformat()))
    if reg.get("grids"):
        revised=passport(*args,name="Рп-1",datum="Локальная",height_m="12,012",accuracy="II",
                         basis="Учебный акт повторной нивелировки № 13",expected=mark["id"],since=today.isoformat(),
                         until=(today+timedelta(days=180)).isoformat())
        corrected=list(table)
        corrected[5]=corrected[5].replace(";12000;",";11994;")
        corrected[6]=corrected[6].replace(";12000;",";11988;")
        corrected[3]=corrected[3].replace("ГП-03;","ГП-03а;")
        if extended:
            for i,e in enumerate(near):
                x,y=e["points"][0]
                h=e["id"]
                row=f"ГП-04{('а','б')[i]};{x};{y};12000;{h};{h};10;10"
                if i==0:
                    corrected[4]=row
                else:
                    corrected.append(row)
        ingest(*args,registration=reg["id"],filename="Контрольная съёмка.csv",unit="mm",axes="xy",
               content=base64.b64encode("\n".join(corrected).encode()).decode(),basis="Учебный каталог № 2",confirmed=True,
               heights=dict(datum="Локальная",benchmark="Рп-1",before="Рп-1",after="Рп-1",confirmed=True,
                            passport=revised["id"],measured=today.isoformat(),previous=original["id"],radius=20 if extended else None,
                            reason="Повторная нивелировка ГП-05 и ГП-06. Проверить новое обозначение ГП-03а."))


def demo_complete(ws,key):
    from uvyazka.cde import inventory
    from uvyazka.cde_packages import save,seal
    args=ws,"example",key
    inv=inventory(*args)
    correction=next(p for p in inv["packages"] if p.get("reissue"))
    parent=next(p for p in inv["packages"] if p["id"]==correction["reissue"]["package"])
    lines=[dict(l,version=next(v["version"] for v in inv["versions"] if v["path"]==l["path"]))
           for l in parent["lines"] if l["code"]!="НС-07"]+correction["lines"]
    data=save(*args,title="Насосная · Полный выпуск",recipient=parent["recipient"],series=parent["series"],
              lines=lines,full=dict(package=parent["id"],basis="Учебная ведомость изменений № 2"))
    issue=seal(*args,**data,reason="Полный выпуск")["issue"]
    result=access(ws,"example",source_id=key,action="publish",issue=issue,recipient=parent["recipient"],
                  reason="Полный выпуск")
    if result["state"]!="published":
        raise RuntimeError("Учебный перевыпуск не опубликован")
    from uvyazka.cde_letters import record
    from datetime import date
    record(*args,**data,expected=0,number="НС-42",issued_on=date.today().isoformat(),
           sender="Учебное проектное бюро",signer="Главный инженер проекта",
           message="Направляем актуальный комплект. Уточнены ведомость арматуры и кабельный журнал. Просим подтвердить получение.")
    return data


def demo_packages(ws,key):
    from uvyazka.cde_packages import save,seal
    from uvyazka.cde import inventory
    versions=inventory(ws,"example",key)["versions"]
    def line(code,name,suffix,kind):
        v=next((x for x in versions if x["path"].endswith(suffix)),None)
        return dict(code=code,name=name,kind=kind,version=v["version"] if v else None)
    base=line("НС-01","План насосной","dxf","main")
    note=line("НС-ПР","Протокол координации","17.txt","attachment")
    ref=dict(kind="reference",code="ГОСТ Р 21.101-2026",name="Требования к документации")
    data=save(ws,"example",key,title="Насосная · План и протокол",recipient="Служба заказчика",lines=[base,note,ref])
    item=seal(ws,"example",key,**data,reason="Учебный комплект")
    access(ws,"example",source_id=key,action="publish",issue=item["issue"],recipient="Служба заказчика",reason="Учебная выдача")
    save(ws,"example",key,title="Насосная · Монтаж",recipient="Монтажный участок",
         lines=[base,line("НС-СО","Спецификация оборудования",".xlsx","attachment"),note])
