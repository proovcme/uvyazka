"""Synthetic workbook, CSV and period reconciliation, no production data."""
import pytest
from openpyxl import Workbook

from tools.lifecycle_demo import periods_demo
from uvyazka.core import Workspace
from uvyazka.im_journal import journal
from uvyazka.im_passport import passport, impacts
from uvyazka.ingest import scan
from uvyazka.lifecycle import Lifecycle
from uvyazka.volume_rows import browse_rows, summarize


def save(plan, revision, selection, request="test"):
    return plan.save(title="Обмер",stage="Монтаж",point="TPR",actor="ПТО",reason="Уточнение участка",
                     request_id=request,expected_revision=revision,records=[],volume_selection=selection)


def test_periods_duplicate_correction_removal_and_history(tmp_path):
    ws = periods_demo(tmp_path)
    plan = Lifecycle(ws,"example","periods")
    state = plan.read(compare_to=2)
    original = plan.read(2)["report"]["external"]["pipe"]["statement"]
    assert original["totals"]["claimed"]=="10"
    stmt = state["report"]["external"]["pipe"]["statement"]
    assert stmt["totals"]["claimed"]==stmt["totals"]["actual"]=="8"
    assert stmt["estimate_cost"]=={"RUB":"5760"}
    assert stmt["project_minus_estimate"]==dict(by_quantity="0",by_rate="240",total="240",currency="RUB")
    assert stmt["sections"]==[dict(scope="ПК 1–2",actual="4",claimed="8",difference="4"),
                              dict(scope="ПК 2–3",actual="4",claimed=None,difference=None)]
    assert "повторное предъявление" in stmt["problems"][0]
    assert state["report"]["steps"][0]["state"]=="blocked"
    assert "check" in state["comparison"]["affected"] and state["workflow"]["changed"]==1
    assert "statements" in state["comparison"]["changes"][0]["fields"]
    changes = journal(ws,"example","plan","periods")["items"][0]["changes"]
    edit = next(i for i in changes if i["field"]=="Акт № 4 · А-2")
    assert (edit["before"]["quantity"],edit["after"]["quantity"])==("6","4")
    lines = state["snapshot"]["statements"]["pipe"]
    assert len(lines)==7
    prior = next(i for i in lines if i["document_number"]=="Акт № 4")
    new = {k:prior[k] for k in ("doc_id","sha256","parser_revision","role","document_number","start","finish")}
    new.update(page_number=10,cells=dict(position="A10",unit="B10",quantity="C10",scope="D10"),
               edition=3,replaces=prior["key"])
    selection = dict(work_id="pipe",volumes_on="2026-04-30",lines=[new],remove=[])
    with pytest.raises(ValueError,match="редакцию"):
        save(plan,3,dict(selection,lines=[dict(new,edition=2)]))
    with pytest.raises(ValueError,match="позицию"):
        save(plan,3,dict(selection,lines=[dict(new,document_number="Другой акт")]))
    assert save(plan,3,selection)==save(plan,3,selection)
    latest = plan.read()
    assert latest["report"]["external"]["pipe"]["statement"]["problems"]==[]
    assert "check" in latest["report"]["stale"]
    links = passport(ws,"example","periods")["edges"]
    assert any(e.get("cells",{}).get("scope")=="D10" and e["target"]=="card:pipe" for e in links)
    save(plan,4,dict(selection,lines=[],remove=[prior["key"]]),"remove")
    assert plan.read()["report"]["external"]["pipe"]["statement"]["totals"]["claimed"]=="4"
    assert plan.read(3)["report"]["external"]["pipe"]["statement"]==stmt
    (tmp_path/"sources"/"Ведомости.xlsx").write_bytes(b"edited")
    assert "pipe" in plan.read()["report"]["stale"]
    assert {i["target"] for i in impacts(ws,"example","periods",5)["items"]}=={"Монтаж линии","Сверить акт"}
    with pytest.raises(ValueError,match="Таблица изменилась"):
        save(plan,5,dict(selection,lines=[new]),"retry")


def test_csv_units_formulas_duplicates_and_atomicity(tmp_path):
    root = tmp_path/"sources"
    root.mkdir()
    (root/"work.csv").write_text("Позиция;Ед;Количество\nW;м;2,25\nB;кг;1\n",encoding="utf-8")
    book = Workbook()
    book.active.append(["X","м","=1+1"])
    book.save(root/"rows.xlsx")
    book.close()
    ws = Workspace(tmp_path/"state")
    ws.create_project("p","Example",root)
    scan(ws,"p")
    plan = Lifecycle(ws,"p")
    plan.save(title="Обмер",stage="Монтаж",point="TPR",actor="ПТО",reason="Проверка",request_id="plan",
              expected_revision=0,records=[dict(id=k,kind="work",title=k,basis="Тест",unit="м",
                                                owner="ПТО",quantity="10") for k in ["a","b"]])

    def page(name,query):
        doc = ws.find_documents("p",name)["documents"][0]
        return browse_rows(ws,"p",doc["doc_id"],doc["sha256"],query=query)
    def spec(sheet,num,cells):
        return dict(role="quantity",document_number="ВОР",edition=1,page_number=num,cells=cells,
                    **{k:sheet[k] for k in ("doc_id","sha256","parser_revision")})
    csv = page("work.csv","2,25")
    assert len(csv["items"])==1 and csv["items"][0]["row_number"]==2
    xlsx = page("rows.xlsx","")
    assert not xlsx["items"][0]["cells"]["C1"]["usable"]
    formula = spec(xlsx,1,dict(position="A1",unit="B1",quantity="C1"))
    first = spec(csv,2,dict(position="1",unit="2",quantity="3"))
    selection = dict(work_id="a",volumes_on="2026-04-30",lines=[first],remove=[])
    for invalid in [formula, dict(first,parser_revision="missing"),dict(first,quantity="123"),
                    dict(first,page_number=100),dict(first,cells=dict(position="3",unit="2",quantity="3"))]:
        with pytest.raises(ValueError):
            save(plan,1,dict(selection,lines=[first,invalid]))
    assert plan.read()["head"]==1
    save(plan,1,selection)
    state = plan.read()["report"]["external"]["a"]["statement"]
    assert state["totals"]["quantity"]=="2.25"
    assert "в карточке 10" in state["problems"][0]
    with pytest.raises(ValueError,match="уже учтена"):
        save(plan,2,dict(selection,work_id="b",lines=[dict(first,document_number="Другая ВОР")]),"dup")
    save(plan,2,dict(selection,lines=[dict(first,page_number=3)]),"incompatible")
    report = plan.read()["report"]
    assert report["external"]["a"]["statement"]["totals"]["quantity"] is None
    assert any("сверить единицы" in i["message"] for i in report["issues"])


def test_cutoff_unknown_zero_and_early_claim():
    work = dict(volumes_on="2026-03-31",unit="м",rate="12.5",currency="RUB",quantity="3")
    base = dict(unit="м",scope="Участок А",quantity="0",position="1",document_number="1")
    act = dict(base,role="claimed",start="2026-03-01",finish="2026-03-31")
    measure = dict(base,role="actual",start="2026-04-01",finish="2026-04-30")
    estimate = dict(role="estimate",unit="м",currency="RUB",quantity="2",rate="10")
    result = summarize(work,[act,measure,estimate])
    assert result["totals"]==dict(claimed="0",actual=None,estimate="2")
    assert result["project_minus_estimate"]==dict(by_quantity="12.5",by_rate="5.0",total="17.5",currency="RUB")
    partial = summarize(dict(work,volumes_on="2026-04-10"),[act,measure])
    assert any("внутри периода" in p for p in partial["problems"])
    later = summarize(dict(work,volumes_on="2026-05-01"),[act,measure])
    assert later["sections"][0]["difference"]=="0"
    assert any("На 2026-03-31 нет обмера" in p for p in later["problems"])
    mixed = summarize(work,[estimate,dict(estimate,currency="EUR")])
    assert mixed["project_minus_estimate"] is None and mixed["estimate_cost"]=={"RUB":"20","EUR":"20"}
