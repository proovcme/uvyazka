from datetime import date, timedelta
from unittest.mock import patch

import pytest
from tools.cde_demo import webdav,seed,demo_reviews
from uvyazka import cde, cde_packages as packs, cde_publish as pub
from uvyazka.core import Workspace
from uvyazka.cde_review import compare, respond


@pytest.fixture
def store(tmp_path):
    ws=Workspace(tmp_path/"data")
    root=tmp_path/"project"
    root.mkdir()
    ws.create_project("example","Контроль",root)
    with webdav() as (url,files):
        key=seed(ws,url,files)
        yield (ws,"example",key),files


def test_manifest_map(store):
    (ws,project,key),files=store
    args=ws,project,key
    first,second=demo_reviews(ws,key,files)
    data=compare(*args,first["package"],second["package"])
    assert data["counts"]==dict(same=5,replaced=4,added=4,removed=1,edited=0,incomplete=0)
    assert [data["review"][k] for k in ("accepted","returned","pending")]==[7,2,4]
    with pytest.raises(ValueError):
        compare(*args,1,1)
    with pytest.raises(ValueError):
        compare(*args,1,999)
    with patch.object(pub,"role",return_value="blocked"),pytest.raises(ValueError):
        compare(*args,1,2)
    rows=[dict(code="нс-01",kind="main",name="Другое имя",version=data["rows"][0]["after"]["version"]),
          dict(code="НС-02",kind="attachment",name="Файл")]
    draft=packs.save(*args,title="Тест",recipient="ПТО",lines=rows[::-1])
    changes=compare(*args,second["package"],draft["package"])
    assert changes["counts"]["edited"]==changes["counts"]["incomplete"]==1
    assert changes["review"]["pending"]==0


def test_partial_review(store):
    args,files=store
    files["Пояснительная записка.txt"]="Учебная насосная. Редакция 1. Два рабочих насоса.".encode()
    rows=[dict(kind="main",code="А",name="Записка",version=1),
          dict(kind="attachment",code="Б",name="Протокол",version=2),
          dict(kind="reference",code="В",name="Правила")]
    pack=packs.save(*args,title="Тест",recipient="ПТО",lines=rows)
    issue=packs.seal(*args,**pack,reason="Тест")["issue"]
    today=date.today().isoformat()
    params=dict(**pack,answered_on=today,evidence="Протокол")
    a=dict(code="А",version=1,status="accepted")
    b=dict(code="Б",version=2,status="returned")
    with pytest.raises(ValueError):
        respond(*args,**params,items=[a])
    assert cde.access(*args[:2],source_id=args[2],action="publish",issue=issue,recipient="ПТО",reason="Тест")["state"]=="published"
    with patch.object(pub,"role",return_value="reader"),pytest.raises(ValueError):
        respond(*args,**params,items=[a])
    for items in ([a,b],[a,a],[dict(a,version=2)],[dict(a,code="В")],[]):
        with pytest.raises(ValueError):
            respond(*args,**params,items=items)
    e=respond(*args,**params,items=[],due=today,receipt_due=today)
    with pytest.raises(ValueError):
        respond(*args,**params,items=[a])
    e=respond(*args,**params,items=[a],expected_event=e["event"])
    class Tomorrow(date):
        @classmethod
        def today(cls):
            return date.today()+timedelta(days=1)
    with patch("uvyazka.cde_review.date",Tomorrow):
        current=cde.inventory(*args)["packages"][0]
        assert current["review"]["overdue"] and current["review"]["receipt_overdue"]
        assert current["receipt"] is None and current["review"]["pending"]==1
        assert "review" not in current["lines"][2]
        packs.receipt(*args,**pack,received_on=today,evidence="Письмо")
        assert not cde.inventory(*args)["packages"][0]["review"]["receipt_overdue"]
    with pytest.raises(ValueError):
        respond(*args,**params,items=[a],expected_event=e["event"])
    respond(*args,**params,items=[dict(b,reason="Проверить")],expected_event=e["event"])
    rev=cde.inventory(*args)["packages"][0]["review"]
    assert rev["pending"]==0 and rev["accepted"]==rev["returned"]==1 and len(rev["history"])==3


def test_ifc_units(tmp_path):
    ifc=pytest.importorskip("ifcopenshell")
    import ifcopenshell.api
    from uvyazka.model_readers import ifc_data
    from uvyazka.cde_models import _fields,_ifc_values
    from uvyazka.ifc_measures import difference
    model=ifc.file(schema="IFC4")
    project=ifcopenshell.api.run("root.create_entity",model,ifc_class="IfcProject")
    def unit(kind,name,prefix=None):
        return model.createIfcSIUnit(UnitType=kind,Prefix=prefix,Name=name)
    m=unit("LENGTHUNIT","METRE")
    mm=unit("LENGTHUNIT","METRE","MILLI")
    project.UnitsInContext=model.createIfcUnitAssignment([m,unit("AREAUNIT","SQUARE_METRE","MILLI")])
    wall=ifcopenshell.api.run("root.create_entity",model,ifc_class="IfcWall")
    pset=ifcopenshell.api.run("pset.add_pset",model,product=wall,name="Test")
    length=model.createIfcPropertySingleValue("L",None,model.createIfcLengthMeasure(1500.),mm)
    pset.HasProperties=[length,model.createIfcPropertySingleValue("S",None,model.createIfcAreaMeasure(10.)),
        model.createIfcPropertySingleValue("M",None,model.createIfcMassMeasure(2.)),
        model.createIfcPropertySingleValue("W",None,model.createIfcReal(0.))]
    def read():
        path=tmp_path/"example.ifc"
        model.write(str(path))
        rows,report=ifc_data(path)
        assert report["measures"]=={"total":3,"unknown":1}
        return next(r for r in rows if r["category"]=="IfcWall")["properties"]
    x=read()
    measures=x["measures"]["Test"]
    assert measures["S"]["base"]=="0.00001"
    assert measures["M"]["problem"]=="missing" and "W" not in measures
    assert difference(measures["L"],measures["S"])["status"]=="dimension"
    assert difference(measures["M"],measures["M"])["status"]=="unknown"
    length.Unit=None
    length.NominalValue=model.createIfcLengthMeasure(1.5)
    y=read()
    fields=list(_fields(_ifc_values(x),_ifc_values(y),[None,None],("properties",)))
    assert len(fields)==1 and fields[0]["measurement"]["status"]=="equal"
    length.NominalValue=model.createIfcLengthMeasure(1.6)
    assert difference(measures["L"],read()["measures"]["Test"]["L"])["delta"]=="0.1"


def test_schematic_overlay():
    from uvyazka.cde_cad_plot import render
    from unittest.mock import Mock,MagicMock
    data=dict(format="DWG",before="a",after="b",next_offset=None,unmatched_before=0,unmatched_after=0,
              counts=dict(same=0,added=1,removed=0,changed=1),
              examples=[dict(identity="<bad>",state="added"),dict(identity="A",state="changed")])
    line=dict(category="LINE",identifiers={"handle":"A"},properties=dict(startPoint=dict(x=0,y=0),endPoint=dict(x=4,y=6)))
    point=dict(category="POINT",identifiers={"handle":"<bad>"},properties=dict(position=dict(x=1,y=4)))
    db=MagicMock()
    db.__enter__.return_value.execute.side_effect=[[(line,)],[(point,),(line,)]]
    with patch("uvyazka.cde_cad_plot.connection",return_value=db),patch("uvyazka.cde_cad_plot.decode_object",side_effect=lambda x:x):
        html=render(Mock(),"example",data)
    assert "<bad>" not in html and "&lt;bad&gt;" in html
    assert html.count("<polyline")==1 and 'id="show-added"' in html
    assert render(None,"example",dict(data,next_offset=500))==""


def test_reissue_and_amendment(store):
    from io import BytesIO
    import json
    from zipfile import ZipFile
    args,files=store
    ws,project,key=args
    _,base=demo_reviews(ws,key,files)
    def original():
        return next(p for p in cde.inventory(*args)["packages"] if p["id"]==base["package"])
    line=original()["lines"][6]
    event=line["review"]["event"]
    link=dict(before=line["code"],after="НС-07а",event=event)
    origin=dict(package=base["package"],basis="Ответ на замечание",links=[link])
    replacement=dict(kind="main",code=link["after"],name=line["name"],version=line["version"])
    def save():
        return packs.save(*args,title="Повтор",recipient=original()["recipient"],lines=[replacement],reissue=origin)
    def update():
        replacement["version"]=cde.access(ws,project,source_id=key,action="pull",paths=[line["path"]])["results"][0]["version"]
    with pytest.raises(ValueError,match="новая редакция"):
        save()
    files[line["path"]]+=b" correction"
    update()
    with pytest.raises(ValueError,match="смену"):
        save()
    link["confirm"]=True
    with pytest.raises(ValueError,match="получател"):
        packs.save(*args,title="Повтор",recipient="Другой",lines=[replacement],reissue=origin)
    draft,other=save(),save()
    assert "successor" not in original()["lines"][6]
    with pytest.raises(ValueError,match="связь"):
        packs.save(*args,**draft,title="Повтор",recipient=original()["recipient"],lines=[replacement])
    issue=packs.seal(*args,**draft,reason="Исправлено")["issue"]
    with pytest.raises(ValueError,match="уже включено"):
        packs.seal(*args,**other,reason="Дубль")
    assert original()["lines"][6]["successor"]["state"]=="shared"
    result=cde.access(ws,project,source_id=key,action="publish",issue=issue,recipient=original()["recipient"],reason="Выдача")
    assert result["state"]=="published"
    assert original()["lines"][6]["successor"]["decision"]=="pending"
    for a,b in ((base,draft),(draft,base)):
        delta=compare(*args,a["package"],b["package"])
        assert delta["counts"]["replaced"]==1
        assert "code" in next(r for r in delta["rows"] if r["status"]=="replaced")["changes"]
    current=next(p for p in cde.inventory(*args)["packages"] if p["id"]==draft["package"])
    with ZipFile(BytesIO(files[current["destination"]])) as archive:
        entry=json.loads(archive.read("manifest.json"))["reissue"]["links"][0]
        assert entry["sha256"]==line["sha256"] and entry["event"]==event
    def correct(l):
        return respond(*args,**base,evidence="Протокол",answered_on=date.today().isoformat(),
            expected_event=original()["review"]["history"][-1]["id"],correction=dict(event=event,reason="Уточнение"),
            items=[dict(code=l["code"],version=l["version"],status="accepted")])
    with pytest.raises(ValueError,match="собран"):
        correct(line)
    second=original()["lines"][9]
    change=correct(second)
    assert original()["review"]["returned"]==1
    assert original()["review"]["history"][0]["id"]==change["correction"]["event"]
    with pytest.raises(ValueError,match="изменился"):
        correct(second)


def test_alignment_dxf(store):
    pytest.importorskip("ezdxf")
    from tools.cde_demo import demo_alignment
    from uvyazka.cde_alignment import render,scene,primitive
    args,files=store
    demo_alignment(args[0],args[2],files)
    a,b=cde.inventory(*args)["versions"][:2]
    versions=(a["version"],b["version"])
    data=scene(*args,*versions)
    assert [l["unit"] for l in data["layers"]]==["mm","mm"]
    for layer in data["layers"]:
        assert len(layer["entities"])==layer["total"]-2
        assert layer["blocks"]["nested"]==2
        assert layer["blocks"].get("skipped",0)==0
    for layer in data["layers"]:
        assert any(e["kind"]=="LWPOLYLINE" and len(e["points"])==5 for e in layer["entities"])
    points=[e for e in data["layers"][0]["entities"] if e.get("blocks")]
    assert [e["points"][0][0] for e in points]==pytest.approx([4300,11400])
    assert points[0]["z"]==12000 and len(points[0]["blocks"])==2
    data["layers"][0]["source"]["path"]="</script><img src=x>"
    with patch("uvyazka.cde_alignment.scene",return_value=data):
        html=render(*args,*versions,offline=True)
        assert "</script><img" not in html and 'src="/alignment.js"' not in html
    with patch.object(pub,"role",return_value="blocked"),pytest.raises(ValueError):
        scene(*args,*versions)
    item=dict(category="LWPOLYLINE",evidence={"block":"*Paper_Space"},properties={"points":[[0,0,0,0,0],[1,1,0,0,0]]})
    assert primitive(item,"DXF") is None
    item["evidence"]["block"]="*Model_Space"
    item["properties"]["points"][0][-1]=1.
    item["identifiers"]={"handle":"A"}
    assert primitive(item,"DXF")["arcs"]==1


def test_holders_and_recall(store):
    from tools.cde_demo import demo_reissue
    args,files=store
    ws,project,key=args
    _,base=demo_reviews(ws,key,files)
    demo_reissue(ws,key,files,base)
    def copies():
        return cde.inventory(*args)["packages"][0]["copies"]
    first,second=copies()
    assert first["recipient"]!=second["recipient"]
    current=cde.inventory(*args)["packages"][0]["id"]
    fields=dict(current=current,previous=first["previous"],code=first["code"],
                occurred_on=date.today().isoformat(),evidence="Письмо № 15")
    def record(kind,**extra):
        return cde.access(ws,project,source_id=key,action="copy_event",fields={**fields,"kind":kind,**extra})
    with patch.object(pub,"role",return_value="editor"),pytest.raises(ValueError):
        record("notice")
    with pytest.raises(ValueError):
        record("recall")
    with pytest.raises(ValueError):
        record("notice",occurred_on="2020-01-01")
    with pytest.raises(ValueError):
        record("notice",code="Чужой")
    record("notice")
    assert copies()[0]["state"]=="notified"
    with pytest.raises(ValueError):
        record("notice")
    record("recall",evidence="Акт")
    assert [r["state"] for r in copies()]==["recalled","open"]
    assert copies()[0]["recall"]["sha256"]==first["sha256"]
    assert cde.inventory(*args)["packages"][0]["receipt"] is None


def test_complete_issue_and_recall(store):
    from tools.cde_demo import demo_reissue,demo_complete
    from uvyazka.cde_distribution import record
    from io import BytesIO
    from zipfile import ZipFile
    args,files=store
    ws,project,key=args
    _,base=demo_reviews(ws,key,files)
    demo_reissue(ws,key,files,base)
    def latest():
        return cde.inventory(*args)["packages"][0]
    correction=latest()
    fields=dict(title="Полный",recipient=correction["recipient"],series="НС-РД",
                full=dict(package=base["package"],basis="Контроль"))
    with pytest.raises(ValueError,match="не хватает"):
        packs.save(*args,**fields,lines=correction["lines"])
    for bad in (dict(recipient="Другой"),dict(series="Другой")):
        with pytest.raises(ValueError):
            packs.save(*args,**{**fields,**bad},lines=correction["lines"])
    info=demo_complete(ws,key)
    package=latest()
    from uvyazka import cde_letters
    letter=package["letters"][0]
    html=cde_letters.render(*args,letter["id"])
    assert "НС-07а" in html and "НС-42" in html and "аннулировать" in html
    assert "Монтажный участок" not in html and letter["sha256"] in html
    sent=dict(**info,expected=letter["id"],sent_on=date.today().isoformat(),evidence="Реестр")
    with patch.object(pub,"role",return_value="editor"),pytest.raises(ValueError):
        cde_letters.record(*args,**sent)
    with pytest.raises(ValueError):
        cde_letters.record(*args,**dict(sent,expected=0))
    cde_letters.record(*args,**sent)
    assert latest()["letters"][0]["dispatch"]["evidence"]=="Реестр" and not latest()["receipt"]
    with pytest.raises(ValueError):
        cde_letters.record(*args,**sent)
    assert package["full"]["required"]==13 and package["full"]["retained"]==12
    assert {p["previous"] for p in package["copies"]}=={base["package"],correction["id"]}
    with ZipFile(BytesIO(files[package["destination"]])) as archive:
        assert archive.testzip() is None
        assert len([n for n in archive.namelist() if n.endswith(".txt")])>=13
    today=date.today().isoformat()
    row=dict(current=package["id"],previous=base["package"],code="НС-РД",occurred_on=today,evidence="Акт")
    record(*args,**row,kind="notice")
    with pytest.raises(ValueError,match="получение"):
        record(*args,**row,kind="recall")
    packs.receipt(*args,**info,received_on=today,evidence="Получено")
    record(*args,**row,kind="recall")
    assert [c["state"] for c in latest()["copies"]]==["recalled","open"]
    old=next(p for p in cde.inventory(*args)["packages"] if p["id"]==base["package"])
    assert old["annulled"]["package"]==package["id"]
    lines=package["lines"]
    with pytest.raises(ValueError,match="не хватает"):
        packs.save(*args,**fields,lines=lines[:-1]+[dict(lines[-1],kind="reference",version=None)])
    draft=packs.save(*args,**fields,lines=lines)
    demo_complete(ws,key)
    assert {c["previous"] for c in latest()["copies"]}=={correction["id"],package["id"]}
    with pytest.raises(ValueError,match="Пересоберите"):
        packs.seal(*args,**draft,reason="Контроль")


def test_dwg_model_space_points():
    from uvyazka.cde_alignment import primitive
    from uvyazka.cde_points import expand
    from math import pi
    def make(h,kind,owner="",**props):
        return dict(category=kind,identifiers=dict(handle=h),properties=dict(ownerBlockRecordSoftId=owner,**props))
    blocks=[make("1F","blocks",name="*Model_Space"),make("2","blocks",name="*D1"),
            make("3","blocks",name="Pin",basePoint=dict(x=1,y=2,z=3))]
    point=make("A","POINT","1F",position=dict(x=1,y=2,z=0))
    assert primitive(point,"DWG")["z"]==0
    assert primitive(make("B","POINT","1F",position=dict(x=1,y=2)),"DWG")["z"] is None
    rows=[point,make("D","POINT","2",position=dict(x=0,y=0,z=0)),
          make("C","POINT","3",position=dict(x=2,y=3,z=4)),
          make("I","INSERT","1F",name="Pin",rotation=pi/2,xScale=-2,yScale=3,zScale=4,
               insertionPoint=dict(x=10,y=20,z=30)),
          make("J","INSERT","3",name="Pin",insertionPoint=dict(x=10,y=20,z=30))]
    direct,instances,counts=expand(blocks,rows,"DWG")
    assert len(direct)==2 and len(instances)==1 and counts["skipped"]==1
    assert instances[0]["id"]=="I/C" and instances[0]["points"][0]==pytest.approx((7,18))
    assert instances[0]["z"]==34


def test_grid_matches_cad_instances():
    ezdxf = pytest.importorskip('ezdxf')
    from uvyazka.cde_points import expand
    doc=ezdxf.new()
    b=doc.blocks.new("A",base_point=(1,2,3))
    mark=b.add_point((4,5,6))
    ins=doc.modelspace().add_blockref("A",(10,20,30),dxfattribs=dict(rotation=35,
        xscale=-2,yscale=3,zscale=4,row_count=2,column_count=3,row_spacing=-80,column_spacing=45))
    expected=[i.matrix44().transform(mark.dxf.location) for i in ins.multi_insert()]
    block=dict(properties=dict(name="A",basePoint=[1,2,3]),identifiers=dict(handle="F"))
    params=dict(ins.dxf.all_existing_dxf_attribs(),insert=[10,20,30])
    items=[dict(category="INSERT",identifiers=dict(handle="A"),properties=params,evidence=dict(block="*Model_Space")),
           dict(category="POINT",identifiers=dict(handle="D"),properties=dict(location=[4,5,6]),evidence=dict(block="A"))]
    _,nested,counts=expand([block],items,"DXF")
    assert counts["arrays"]==1 and len(nested)==6 and nested[5]["id"]=="A[2:3]/D"
    for row,p in zip(nested,expected):
        assert [*row["points"][0],row["z"]]==pytest.approx(list(p))
    for normal in ((0,.6,.8),(0,0,-1),(.001,.002,1)):
        ins.dxf.extrusion=params["extrusion"]=normal
        expected=[i.matrix44().transform(mark.dxf.location) for i in ins.multi_insert()]
        _,nested,counts=expand([block],items,"DXF")
        assert counts["tilted"]==1
        for row,p in zip(nested,expected):
            assert [*row["points"][0],row["z"]]==pytest.approx(list(p))
    params["column_spacing"]=0
    assert expand([block],items,"DXF")[2]["skipped"]==1
    params.update(column_spacing=45,column_count=30001)
    with pytest.raises(ValueError):
        expand([block],items,"DXF")


@pytest.mark.parametrize("retry",[False,True])
def test_outlook_letter(store,retry):
    from tools.cde_demo import demo_reissue,demo_complete
    from uvyazka.cde_outlook import check
    from uvyazka.outlook_mail import make_reference
    from pathlib import Path
    args,files=store
    ws,project,key=args
    _,base=demo_reviews(ws,key,files)
    demo_reissue(ws,key,files,base)
    current=demo_complete(ws,key)
    def latest():
        return cde.inventory(*args)["packages"][0]
    p=latest()
    today=date.today().isoformat()
    mail=dict(direction="out",sent_at=today+"T12:00:00+03:00",subject="НС-42",to=p["recipient"],
              reference=make_reference(b"a",b"b"),message_id="<example@demo.invalid>",has_attachments=True,
              recipients=[dict(type=1,name=p["recipient"],address="test@demo.invalid")])
    data=dict(package=p["id"],query="НС-42",expected=p["letters"][0]["id"],reference=mail["reference"])
    content=b"wrong"
    def export(op,request,timeout):
        folder=Path(request["directory"])/"0"
        folder.mkdir()
        (folder/"0").write_bytes(content)
        return [dict(mail,attachments=[dict(number=0,name="copy.zip",file="0",method=1)])]
    with patch("uvyazka.cde_outlook.OutlookMail") as factory:
        factory.return_value.search.return_value=dict(messages=[mail],matched=1,complete=True)
        factory.return_value.worker.side_effect=export
        assert not check(*args,**data)["archive"]
        with pytest.raises(ValueError):
            check(*args,**data,confirm=True)
        content=files[p["destination"]]
        mail["to"]=p["recipient"]+" 2"
        assert not check(*args,**data)["recipient_match"]
        with pytest.raises(ValueError):
            check(*args,**data,confirm=True)
        mail["to"]=p["recipient"]
        assert check(*args,**data)["archive"] and not latest()["letters"][0]["dispatch"]
        with patch.object(pub,"role",return_value="reader"),pytest.raises(ValueError):
            check(*args,**data,confirm=True)
        check(*args,**data,confirm=True)
        assert not latest()["receipt"]
        with pytest.raises(ValueError):
            check(*args,**data,confirm=True)
        with pytest.raises(ValueError):
            packs.receipt(*args,**current,received_on=today,evidence="Квитанция")
        from uvyazka.cde_replies import review
        reply=dict(direction="in",received_at=today+"T13:00:00+03:00",subject="Ответ",
                   reference=make_reference(b"c",b"d"),message_id="<receipt@demo.invalid>",
                   in_reply_to=mail["message_id"],sender_address="other@demo.invalid",body="Получили")
        request=dict(package=p["id"],expected=data["expected"])
        with patch("uvyazka.cde_replies.OutlookMail") as inbox:
            inbox.return_value.search.return_value=dict(messages=[reply],matched=1,complete=True)
            inbox.return_value.read.return_value=reply
            assert not review(*args,**request)["messages"][0]["verified"]
            with pytest.raises(ValueError):
                review(*args,**request,reference=reply["reference"])
            reply.update(sender_address="test@demo.invalid",in_reply_to="<example@demo.invalid.x>")
            assert not review(*args,**request)["messages"]
            reply.update(in_reply_to=mail["message_id"])
            reply["auto_submitted"]="auto-replied"
            assert review(*args,**request)["notices"][0]["kind"]=="auto"
            with pytest.raises(ValueError):
                review(*args,**request,reference=reply["reference"])
            reply.pop("auto_submitted")
            reply.update(message_class="REPORT.IPM.Note.NDR",in_reply_to="",original_id=mail["message_id"],
                         body="Final-Recipient: rfc822; test@demo.invalid\nAction: failed\nStatus: 5.1.1")
            result=review(*args,**request,monitor=True)
            assert result["messages"]==[] and result["notices"][0]["code"]=="5.1.1"
            notice=latest()["letters"][0]["checks"][0]["notices"][0]
            assert notice["kind"]=="failed" and notice["recipient"]=="test@demo.invalid" and "body" not in notice
            if retry:
                from uvyazka.cde_letters import record
                p=latest()
                failure=p["letters"][0]["failure"]
                assert p["delivery"]==dict(status="failed",attempts=1)
                new=dict(**request,revision=p["revision"],issued_on=today,number="НС-42/2",sender="ПТО",
                         signer="ГИП",message="Повторно направляем комплект")
                why=dict(check=failure["check"],index=0,reason="Уточнён адрес")
                with pytest.raises(ValueError):
                    record(*args,**new,retry=dict(why,check=0))
                lid=record(*args,**new,retry=why)["letter"]
                assert latest()["delivery"]==dict(status="retry_pending",attempts=1)
                with pytest.raises(ValueError):
                    record(*args,**new,retry=why)
                request["expected"]=data["expected"]=lid
                mail.update(reference=make_reference(b"e",b"f"),sent_at=today+"T14:00:00+03:00")
                data["reference"]=mail["reference"]
                with pytest.raises(ValueError):
                    check(*args,**data,confirm=True)
                mail.update(message_id="<resend@demo.invalid>")
                mail["recipients"][0]["address"]="second@demo.invalid"
                with pytest.raises(ValueError):
                    check(*args,**data,confirm=True)
                check(*args,**data,confirm=True,basis="Реестр проекта")
                assert latest()["delivery"]==dict(status="resent",attempts=2)
                assert latest()["letters"][0]["retry"]["letter"]==p["letters"][0]["id"]
                reply.update(received_at=today+"T15:00:00+03:00",sender_address="second@demo.invalid",
                             reference=make_reference(b"g",b"h"),original_id="")
            reply.update(message_class="IPM.Note",body="Получили",in_reply_to=mail["message_id"])
            assert review(*args,**request,reference=reply["reference"])["body"]=="Получили"
            assert not latest()["receipt"]
            ack=dict(request,reference=reply["reference"],confirm=True,incoming="П-17",received_on=today,evidence="Квитанция")
            with patch.object(pub,"role",return_value="editor"),pytest.raises(ValueError):
                review(*args,**ack)
            review(*args,**ack)
            assert "body" not in latest()["receipt"]["reply"]
            with pytest.raises(ValueError):
                review(*args,**ack)
        assert latest()["receipt"]["letter"]==data["expected"]


def test_grid_and_repeat_comparisons(store):
    pytest.importorskip("ezdxf")
    from tools.cde_demo import demo_reissue,demo_alignment,demo_control
    from uvyazka.cde_alignment import scene
    from uvyazka.cde_grid_delta import compare as grid_compare
    args,files=store
    ws,project,key=args
    _,base=demo_reviews(ws,key,files)
    demo_reissue(ws,key,files,base)
    demo_alignment(ws,key,files,arrays=True)
    demo_control(ws,key)
    inv=cde.inventory(*args)
    reg=inv["alignments"][0]
    assert reg["grid_counts"]==dict(same=6,added=2,groups=1)
    import json
    from zipfile import ZipFile
    package=packs.save(*args,title="Опоры",recipient="ПТО",lines=[
        dict(code="ГП",name="План",kind="main",version=reg["version"])])
    issue=packs.seal(*args,**package,reason="Испытание")["issue"]
    cfg=cde.inventory(*args)["packages"][0]["baseline"]
    assert cfg["status"]=="incomplete" and len(cfg["configuration"]["checks"])==2
    assert "Xref" in cfg["configuration"]["gaps"][0]
    with ZipFile(pub.issue_file(*args,issue)[0]) as z:
        manifest=json.loads(z.read("manifest.json"))
        assert manifest["configuration_sha256"]==cfg["baseline"] and "checks" not in manifest
    view=scene(*args,reg["version"],reg["previous"])
    m=view["registrations"][0]["grids"][0]
    assert m["shift"]==pytest.approx([225,80])
    assert m["angle"]==pytest.approx(1.031324,abs=1e-5)
    pt=next(e for e in view["layers"][1]["entities"] if e.get("arrays"))
    pt["points"][0]=[pt["points"][0][0]+10,pt["points"][0][1]]
    diff=grid_compare(view["layers"],reg)[0]
    assert sum(c["state"]=="moved" for c in diff["cells"])==1
    current,old=view["surveys"]
    assert old["vertical"]["outdated"] and not current["vertical"]["outdated"]
    repeat=current["recheck"]
    assert repeat["counts"]==dict(resolved=1,new=1,same=13,unpaired=2)
    assert repeat["previous"]==old["id"] and repeat["before"]["id"]!=repeat["after"]["id"]
    assert "rows" not in inv["surveys"][0]["recheck"]
    from uvyazka.cde_recheck import decide
    opt=repeat["proposals"][0]
    req=dict(survey=current["id"],before=opt["before"]["line"],after=opt["after"]["line"],reason="Акт переименования")
    with pytest.raises(ValueError):
        decide(*args,**dict(req,before=999),decision="accept",expected=0)
    accepted=decide(*args,**req,decision="accept",expected=0)
    assert accepted["counts"]==dict(resolved=1,new=1,same=14)
    changed=cde.inventory(*args)["packages"][0]["baseline"]
    assert changed["status"]=="changed" and changed["changes"][0]["kind"]=="check"
    with pytest.raises(ValueError,match="Зависимости"):
        cde.access(ws,project,source_id=key,action="publish",issue=issue,recipient="ПТО",reason="Проверка")
    with pytest.raises(ValueError):
        decide(*args,**req,decision="open",expected=0)
    reset=decide(*args,**req,decision="open",expected=accepted["history"][-1]["id"])
    assert reset["counts"]["unpaired"]==2
    rejected=decide(*args,**req,decision="reject",expected=reset["history"][-1]["id"])
    assert rejected["pair_counts"]=={"reject":1} and len(rejected["history"])==3
    from uvyazka.cde_point_map import render
    doc=render(*args,reg["version"])
    assert "Карта точек" in doc and "controlgrid" in doc and "<!--payload-->" not in doc
    assert 'src="/point-map.js"' not in doc
    assert 'src="/point-map.js"' in render(*args,reg["version"],offline=False)
    compared=render(*args,reg["version"],previous=reg["previous"])
    assert compared.count('"added": true')==2 and '"common": 16' in compared
    assert len(view["refs"])==2
    ext=next(r for r in view["options"] if r["path"]=="Основа.dxf")
    pins={r["key"]:dict(version=ext["version"],dataset=ext["dataset"]) for r in view["refs"]}
    linked=scene(*args,reg["version"],reg["previous"],xref=pins)
    pts=[e for e in linked["layers"][0]["entities"] if "surveyref" in e.get("blocks",[])]
    assert len(pts)==2 and pts[0]["z"]==pytest.approx(12144)
    assert pts[0]["points"][0]==pytest.approx((7400,7308))
    with pytest.raises(ValueError):
        scene(*args,reg["version"],reg["previous"],xref={"0:wrong":ext})
    from uvyazka.cde_coordinates import save
    saved=save(*args,version=reg["version"],previous=reg["previous"],sources=reg["sources"],
               basis="По ведомости",expected=reg["id"],xref=pins)
    assert saved["xref"]==pins and scene(*args,reg["version"],reg["previous"])["xref"]==pins
    assert all(r["change"] is None for r in repeat["rows"] if r["state"]=="unpaired")


def test_geometry_and_xref_tree(store):
    pytest.importorskip("ezdxf")
    from tools.cde_demo import demo_reissue,demo_alignment,demo_control
    from uvyazka.cde_alignment import scene
    from uvyazka.cde_recheck import decide
    from uvyazka.cde_coordinates import save
    args,files=store
    ws,project,key=args
    _,base=demo_reviews(ws,key,files)
    demo_reissue(ws,key,files,base)
    demo_alignment(ws,key,files,arrays=True,extended=True)
    demo_control(ws,key,extended=True)
    reg=cde.inventory(*args)["alignments"][0]
    def show(pins=None):
        return scene(*args,reg["version"],reg["previous"],xref=pins)
    view=show()
    survey=view["surveys"][0]
    report=survey["recheck"]
    a,b=[p for p in report["proposals"] if p["method"]=="xy"]
    assert report["conflicts"]==2 and a["distance"]==pytest.approx(10) and b["distance"]==pytest.approx(13)
    req=dict(survey=survey["id"],before=a["before"]["line"],reason="Ведомость")
    accepted=decide(*args,**req,after=b["after"]["line"],decision="accept",expected=0)
    assert accepted["pair_counts"]["blocked"]==1 and not accepted["conflicts"]
    event=accepted["history"][-1]
    assert event["method"]=="xy" and event["radius"]==20
    with pytest.raises(ValueError):
        decide(*args,**req,after=a["after"]["line"],decision="accept",expected=event["id"])
    undone=decide(*args,**req,after=b["after"]["line"],decision="open",expected=event["id"])
    assert undone["conflicts"]==2
    def pin(name):
        row=next(o for o in view["options"] if o["path"]==name)
        return dict(version=row["version"],dataset=row["dataset"])
    root=view["refs"][0]["key"]
    pins={root:pin("Основа.dxf")}
    child=show(pins)["refs"][1]
    assert child["parent"]==root
    with pytest.raises(ValueError,match="Цикл"):
        show({**pins,child["key"]:pins[root]})
    pins[child["key"]]=pin("Реперы.dxf")
    full=show(pins)
    parent,leaf=full["refs"][:2]
    assert parent["placed"]==3 and parent["direct"]==2
    assert leaf["placed"]==leaf["direct"]==1 and leaf["unit_warning"]
    p=next(e for e in full["layers"][0]["entities"] if len(e.get("dependencies",[]))==2)
    assert p["points"][0]==pytest.approx([8850,7650]) and p["z"]==pytest.approx(12010)
    saved=save(*args,version=reg["version"],previous=reg["previous"],sources=reg["sources"],
               expected=reg["id"],basis="По ведомости",xref=pins)
    from uvyazka.cde_survey import ingest
    import base64
    csv=f"id;x;y;before;after\nA;8850;7650;{p['id']};{reg['sources'][1]['handles'][0]}"
    linked=ingest(*args,registration=saved["id"],filename="Опоры.csv",unit="mm",axes="xy",
                  confirmed=True,basis="Тест",content=base64.b64encode(csv.encode()).decode())
    assert linked["xref_lines"]=={root:[2],leaf["key"]:[2]}
    package=packs.save(*args,title="Тест Xref",recipient="ПТО",lines=[
        dict(code="ГП",name="План",kind="main",version=reg["version"])])
    packs.seal(*args,**package,reason="Проверка вложений")
    cfg=cde.inventory(*args)["packages"][0]["baseline"]
    assert len(cfg["configuration"]["sources"])==4
    files["Реперы.dxf"]+=b"\n"
    cde.access(ws,project,source_id=key,action="pull",paths=["Реперы.dxf"])
    stale=cde.inventory(*args)
    assert "Benchmarks" in stale["alignments"][0]["outdated"]
    assert "Benchmarks" in stale["surveys"][0]["outdated"]
    impact=stale["packages"][0]["baseline"]
    assert impact["status"]=="changed" and cfg["baseline"]==impact["baseline"]
    assert next(r for r in impact["changes"] if r["kind"]=="check")["lines"]==[2]


def test_control_points():
    from uvyazka.cde_survey import parse,evaluate
    data=("Точка;X;Y;Отметка;Допуск_мм\nA;0,2;0,1;11;5\nB;0;0;;0\nC;0;0;;\n"
          "D;1;2;;1\nE;0;0;;1\nE;2;3;;1\nF;1;2;;-1\nG;;3;;1")
    reg=dict(result=dict(angle=0),sources=[dict(points=[[0,0]],unit="mm",handles=["B","C"])]*2)
    layer=dict(entities=[dict(kind="POINT",id=h,points=[p]) for h,p in
                         [("A",[103,204]),("B",[0,0]),("C",[0,0])]])
    rows=evaluate(parse(data.encode("cp1251")),reg,[layer,layer],"m","yx",None)
    assert [r["status"] for r in rows]==["within","within","unknown","missing"]+["invalid"]*4
    assert rows[0]["height"]==11 and rows[0]["readings"][1]["distance"]==5
    assert rows[1]["anchor"] and rows[1]["limit"]==0
    assert rows[2]["limit"] is None


def test_vertical_controls_and_instances(store):
    import base64
    pytest.importorskip("ezdxf")
    from tools.cde_demo import demo_alignment
    from uvyazka.cde_alignment import scene,render
    from uvyazka.cde_coordinates import save
    from uvyazka.cde_survey import ingest,report,decide
    args,files=store
    ws,project,key=args
    demo_alignment(ws,key,files)
    a,b=cde.inventory(*args)["versions"][:2]
    view=scene(*args,a["version"],b["version"])
    sources=[]
    for layer in view["layers"]:
        ids=[e["id"] for e in layer["entities"] if e["kind"]=="POINT"]
        sources.append(dict(dataset=layer["dataset"],handles=ids[:3],unit="mm",
                            axes="CAD",system="Локальная",heights="БС"))
    reg=save(*args,sources=sources,basis="Учебный лист",previous=b["version"],version=a["version"])
    mark=ids[-1].split("/")[-1]
    raw=(f"id;x;y;z;tolerance_h_mm\n{mark};4,3;8,25;12;10\n{ids[1]};16;0;;0\n"
         f"{ids[0]};0;0;12;0\n{ids[5]};5,8;3,6;12;\n").encode()
    vertical=dict(datum="БС",benchmark="A",before="A",after="A",confirmed=True,limit=17)
    fields=dict(registration=reg["id"],filename="points.csv",content=base64.b64encode(raw).decode(),
                heights=vertical,unit="m",axes="xy",confirmed=True,basis="Контроль")
    candidates=ingest(*args,**fields)["candidates"]
    assert len(candidates)==2 and len(candidates[0]["options"])==2
    assert not cde.inventory(*args)["surveys"]
    fields["choices"]={r["key"]:r["options"][0]["path"] for r in candidates}
    for bad in (dict(after="C"),dict(datum="МСК"),dict(confirmed=False),dict(limit=-1)):
        with pytest.raises(ValueError):
            ingest(*args,**dict(fields,heights={**vertical,**bad}))
    catalog=ingest(*args,**fields)
    assert catalog["nested"]==1 and catalog["pending"]==1
    assert catalog["vertical"]["counts"]==dict(exceeded=1,missing=1,within=2)
    rows=catalog["rows"]
    assert rows[0]["vertical"]["delta"]==[0,13] and rows[3]["vertical"]["delta"]==[0,-17]
    assert rows[2]["vertical"]["limit"]==0 and rows[0]["status"]=="unknown"
    evidence=dict(survey=catalog["id"],line=2,document="Решение",number="4",
                  issued_on=date.today().isoformat(),signer="Проектировщик")
    with pytest.raises(ValueError):
        decide(*args,**evidence)
    decide(*args,**evidence,axis="h")
    assert report(*args,catalog["id"])["pending"]==0
    from uvyazka.cde_benchmarks import save as passport
    today=date.today().isoformat()
    props=dict(name="A",datum="БС",height_m="12,25",accuracy="II",basis="Акт",since=today,until=today)
    with patch.object(pub,"role",return_value="editor"),pytest.raises(ValueError):
        passport(*args,**props)
    mark=passport(*args,**props)
    with pytest.raises(ValueError):
        ingest(*args,**fields)
    fields["heights"]=dict(vertical,passport=mark["id"],measured=today)
    bound=ingest(*args,**fields)
    assert bound["vertical"]["passport"]["height_m"]==12.25
    assert not report(*args,bound["id"])["vertical"]["outdated"]
    passport(*args,**dict(props,expected=mark["id"],height_m=12.3))
    stale=report(*args,bound["id"])
    assert stale["vertical"]["outdated"] and not stale["outdated"]
    with pytest.raises(ValueError):
        decide(*args,**dict(evidence,survey=bound["id"]),axis="h")
    with pytest.raises(ValueError):
        ingest(*args,**fields)
    assert '"actor":' not in render(*args,a["version"],b["version"],offline=True)


def test_registration_recalculation_and_stale(store):
    pytest.importorskip("ezdxf")
    from tools.cde_demo import demo_alignment
    from uvyazka.cde_alignment import scene,render
    from uvyazka.cde_coordinates import save
    ws,project,key=args=store[0]
    files=store[1]
    demo_alignment(ws,key,files)
    a,b=cde.inventory(*args)["versions"][:2]
    data=scene(*args,a["version"],b["version"])
    sources=[]
    for layer in data["layers"]:
        assert all(e["focus"] for e in layer["entities"])
        ids=[e["id"] for e in layer["entities"] if e["kind"]=="POINT"]
        sources.append(dict(dataset=layer["dataset"],handles=ids[:3],unit="mm",
                            axes="CAD",system="Локальная",heights="Не установлена"))
    params=dict(sources=sources,basis="Учебный лист",previous=b["version"],version=a["version"])
    with patch.object(pub,"role",return_value="reader"),pytest.raises(ValueError):
        save(*args,**params)
    v=save(*args,**params)
    assert v["result"]["angle"]==pytest.approx(-.14)
    assert v["result"]["errorC"]<1e-6
    import base64
    from uvyazka.cde_survey import ingest,decide,report
    raw=f"id,x,y\n{ids[4]},0,0\n{ids[5]},100,200\n".encode()
    fields=dict(registration=v["id"],filename="gps.csv",unit="mm",axes="xy",default=1,
                content=base64.b64encode(raw).decode(),basis="Программа",confirmed=True)
    for wrong in (dict(confirmed=False),dict(unit="ft"),dict(default=-1),dict(content="!")):
        with pytest.raises(ValueError):
            ingest(*args,**{**fields,**wrong})
    with patch.object(pub,"role",return_value="reader"),pytest.raises(ValueError):
        ingest(*args,**fields)
    catalog=ingest(*args,**fields)
    assert catalog["counts"]==dict(exceeded=2)
    note=dict(survey=catalog["id"],line=2,document="Решение",number="1",
              issued_on=date.today().isoformat(),signer="Проектировщик")
    with patch.object(pub,"role",return_value="editor"),pytest.raises(ValueError):
        decide(*args,**note)
    decide(*args,**note)
    with pytest.raises(ValueError,match="уже"):
        decide(*args,**note)
    summary=cde.inventory(*args)["surveys"][0]
    assert summary["pending"]==1 and summary["counts"]["exceeded"]==2
    page=report(*args,catalog["id"],limit=1)
    assert len(page["rows"])==1 and page["rows"][0]["decision"]["number"]=="1"
    assert page["total"]==2 and page["frame"]["system"]=="Локальная"
    with patch.object(pub,"role",return_value="blocked"),pytest.raises(ValueError):
        report(*args,catalog["id"])
    assert cde.inventory(ws,project)["alignments"][0]["outdated"] is None
    with pytest.raises(ValueError,match="обновлена"):
        save(*args,**params)
    html=render(*args,a["version"],b["version"],offline=True)
    assert '"editor":false' in html and '"actor":' not in html
    files[a["path"]]+=b"\n"
    cde.access(ws,project,source_id=key,action="pull",paths=[a["path"]])
    assert cde.inventory(*args)["alignments"][0]["outdated"]
    assert cde.inventory(*args)["surveys"][0]["outdated"]
    with pytest.raises(ValueError,match="актуальная"):
        decide(*args,**dict(note,line=3))
    with pytest.raises(ValueError,match="актуальная"):
        ingest(*args,**fields)
    with pytest.raises(ValueError,match="редакция"):
        save(*args,**params,expected=v["id"])


def test_registration_skips_intermediate_revision():
    from uvyazka.cde_coordinates import _outdated
    pair=[dict(version=k,dataset=str(k)) for k in (1,3)]
    history={k:dict(version=k,previous=k-1,snapshot=dict(dataset_id=str(k))) for k in (1,2,3)}
    assert _outdated(pair,history) is None
    history[4]=dict(version=4,previous=3)
    assert _outdated(pair,history)


@pytest.mark.parametrize("fmt",["DWG","DXF"])
@pytest.mark.parametrize("bulge",[1,-1,.5,-2])
def test_polyline_arc(fmt,bulge):
    from uvyazka.cde_alignment import polyline
    attr=dict(points=[[0,0,0,0,bulge],[4,0,0,0,-1]],
              vertices=[dict(x=0,y=0,bulge=bulge),dict(x=4,y=0,bulge=-1)])
    points,arcs=polyline(attr,fmt)
    assert arcs==1 and points[len(points)//2]==pytest.approx([2,-2*bulge])
    attr.update(flags=1,flag=1)
    points,arcs=polyline(attr,fmt)
    assert arcs==2 and points[-1]==points[0] and points[-37]==pytest.approx([2,-2])
