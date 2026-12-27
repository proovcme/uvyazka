"""Synthetic data only. Trace quantities to evidence and preserve human decisions."""
import pytest

from tools.lifecycle_demo import delivery_demo
from uvyazka.engineering_work import EngineeringWork
from uvyazka.im_journal import journal
from uvyazka.im_passport import passport, validate_passport, impacts, review_impact
from uvyazka.lifecycle import Lifecycle
from uvyazka.lifecycle_model import reconcile_volumes, validate
from uvyazka.project_registers import ProjectRegisters


@pytest.fixture
def project(tmp_path):
    return delivery_demo(tmp_path)


def test_act_versus_measurement_and_contract(project):
    plan = Lifecycle(project,"example","volumes")
    first = plan.read()
    report = first["report"]
    assert report["balances"]["pipe"] == dict(budget="6000",earned="4000",balance="1000",volumes=dict(
        contract_project="-2",actual_contract="-2",claimed_actual="2",claimed_contract="0"))
    assert report["steps"][0]["state"]=="blocked"
    assert any("Предъявлено больше" in i["message"] and i["owner"]=="Инженер ПТО" for i in report["issues"])
    work = first["snapshot"]["rows"]["pipe"]
    assert reconcile_volumes(dict(claimed="0",actual="0.000001"))["claimed_actual"]=="-0.000001"
    assert reconcile_volumes(dict(claimed="0"))["claimed_actual"] is None
    with pytest.raises(ValueError):
        validate(dict(work, claimed_source="missing"))
    with pytest.raises(ValueError):
        validate(dict(work, claimed="-1"))
    with pytest.raises(ValueError):
        validate({k:v for k,v in work.items() if k!="unit"})
    work = dict(work,claimed="13")
    plan.save(title="Акт",stage="Монтаж",point="TPR",actor="model",reason="Уточнение",request_id="edit",
              expected_revision=1,records=[work])
    assert any("Предъявлено сверх договора" in r["message"] for r in plan.read()["report"]["issues"])
    assert plan.read(1)["snapshot"]["rows"]["pipe"]["claimed"]=="10"
    page = journal(project,"example",plan_id="volumes")
    entry = page["items"][0]
    assert entry["account"] is None and entry["actor"]=="model" and entry["prior_revision"]==1
    assert entry["changes"][0]["before"]=="10" and entry["changes"][0]["after"]=="13"
    older = page["items"][1]
    more, = journal(project,"example",event_id=older["event_id"],change_offset=older["next_change_offset"])["items"]
    assert more["changes"] and more["changes"]!=older["changes"]


def test_missing_quantity_is_not_zero_and_stale_sources_block_act(project,tmp_path):
    plan = Lifecycle(project,"example","volumes")
    row = plan.read()["snapshot"]["rows"]["pipe"]
    def update(card,revision):
        plan.save(title="Обмер",stage="Монтаж",point="TPR",actor="QA",reason="Уточнение",
                  request_id=f"edit-{revision}",expected_revision=revision,records=[card])
        return plan.read()["report"]
    incomplete = {k:v for k,v in row.items() if k not in ("actual","actual_source")}
    report = update(incomplete,1)
    assert report["balances"]["pipe"]["volumes"]["claimed_actual"] is None
    assert any("Нет объёма · факт" in r["message"] for r in report["issues"])
    aligned = dict(row,contract_quantity="12",claimed="8")
    assert "audit" in update(aligned,2)["stale"]
    step = plan.read()["snapshot"]["rows"]["audit"]
    assert update(step,3)["steps"][0]["state"]=="passed"
    (tmp_path/"sources"/"measurement.txt").write_text("Исправление",encoding="utf-8")
    report = plan.read()["report"]
    assert "pipe" in report["stale"] and report["steps"][0]["state"]=="blocked"
    targets = {i["target"] for i in impacts(project,"example","volumes",4)["items"]}
    assert "Акт № 1" in targets and "Проверка акта" in targets


def test_register_before_and_after_include_deleted_values(project):
    registers = ProjectRegisters(project, "example")
    fields = [dict(id="length",label="Длина")]
    for revision,value in enumerate(["12","10","0",None]):
        registers.save("lengths","Обмер",fields,[dict(id="p",cells=[value])] if value else [],
                       expected_revision=revision, reason="Обмер")
    entries = [r for r in journal(project,"example","register")["items"] if r["key"]==["lengths","p"]]
    assert [(r["changes"][0]["before"],r["changes"][0]["after"]) for r in entries]==[
        ("0",None),("10","0"),("12","10")]
    assert all(r["reason"]=="Обмер" and not r["account"] for r in entries)


def test_passport_calculation_task_and_messages(project):
    plan = Lifecycle(project,"example","volumes")
    source = dict(plan.read()["snapshot"]["rows"]["rd"]["document"],reason="Учебная величина")
    def q(v,u):
        return dict(value=str(v),unit=u)
    EngineeringWork(project,"example").run("load","Нагрузка","electrical_current",
        dict(input_power=q(12,"kW"),voltage=q(400,"V"),power_factor=q(.8,"1"),phases=3),
        "Учебный расчёт",[source],[],"first")
    plan.save(title="Расчёт",stage="Монтаж",point="TPR",actor="QA",reason="Проверка",request_id="calc",
              expected_revision=1,records=[dict(id="calc",kind="calculation",title="Ток",basis="Учебный пример",
                                               calculation_id="load",depends=["rd"])])
    book = passport(project,"example","volumes")
    assert not book["broken"] and not book["unknown"]
    assert book["nodes"]["calculation:load:1"]["method"]=="electrical_current"
    assert any(e["target"]=="calculation:load:1" and e["locator"]=="Строка 2" for e in book["edges"])
    assert any(e["target"]=="card:pipe" and e.get("quantities")==["claimed"] for e in book["edges"])
    assert "card:calc" not in passport(project,"example","volumes",1)["nodes"]
    book["edges"].append(dict(source="object",target="card:calc",kind="unknown"))
    del book["nodes"]["card:pipe"]
    issues = validate_passport(book)
    assert len(issues["unknown"])==1 and issues["broken"]
    messages = passport(project,"example","recheck")
    assert {e["channel"] for e in messages["edges"] if e["kind"]=="message"}=={"teams","telemost","outlook"}
    assert passport(project,"example","brief")["nodes"]["task:validation:2"]["revision"]==2


def test_impacts_are_scoped_rechecked_and_do_not_approve(project,tmp_path):
    plan = Lifecycle(project,"example","brief")
    def check():
        return impacts(project,"example","brief",1)
    first = check()
    item = next(i for i in first["items"] if i["kind"]=="Протокол")
    assert item["path"][0]=="brief.txt"
    assert not impacts(project,"example","volumes",1)["items"]
    args = dict(revision=1,key=item["key"],expected=0,outcome="unaffected",actor="QA",reason="Проверено")
    with pytest.raises(ValueError):
        review_impact(plan,**dict(args,reason=" "))
    with pytest.raises(ValueError):
        review_impact(plan,**dict(args,outcome="corrected"))
    review_impact(plan,**args)
    assert check()["pending"]==first["pending"]-1
    with pytest.raises(ValueError):
        review_impact(plan,**args)
    proof = project.find_documents("example","decision.txt")["documents"][0]
    anchor = dict(doc_id=proof["doc_id"],sha256=proof["sha256"],locator="Строка 1",edition="1")
    review_impact(plan,**dict(args,expected=1,outcome="corrected",document=anchor))
    assert plan.read()["decisions"][0]["needs_review"]
    (tmp_path/"sources"/"decision.txt").write_text("Другая редакция",encoding="utf-8")
    assert next(i for i in check()["items"] if i["key"]==item["key"])["stale"]
    (tmp_path/"sources"/"brief.txt").write_text("Снова изменён",encoding="utf-8")
    assert all(i["review"] is None for i in check()["items"])
    with pytest.raises(ValueError):
        review_impact(plan,**dict(args,expected=2))
    assert len(journal(project,"example","impact")["items"])==2
