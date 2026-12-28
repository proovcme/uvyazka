"""Optional Chrome smoke test of the local dashboard. Uses only synthetic project files."""
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from datetime import date
from zipfile import ZipFile

from playwright.sync_api import sync_playwright
from lifecycle_demo import bi_demo
from cde_demo import webdav, seed
from uvyazka.dashboard import make_handler


def check(page, base):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(10000)
    page.goto(base + "#cde")
    page.locator(".cde [data-open]").click()
    page.get_by_role("checkbox",name="Пояснительная записка.txt").check()
    page.locator("[data-pull]").click()
    page.locator(".cde [role=status]").filter(has_text="Новых редакций 1").wait_for()
    page.get_by_label("История Пояснительная записка.txt").click()
    assert page.locator(".cde-version").count()==2
    with page.expect_download() as downloaded:
        page.locator(".cde-version a").last.click()
    assert "Редакция 1" in downloaded.value.path().read_text(encoding="utf-8")
    page.locator("[data-revision]").click()
    dialog=page.locator(".cde-dialog")
    dialog.locator("[type=file]").set_input_files(dict(name="Пояснения.txt",mimeType="text/plain",buffer=b"Revision 3"))
    dialog.locator("[type=submit]").click()
    for action in ("share","publish"):
        page.locator(f"[data-act={action}]").click()
        if action=="publish":
            dialog.locator("[name=recipient]").fill("ПТО")
        dialog.locator("[name=reason]").fill("Выдача по описи")
        dialog.locator("[type=submit]").click()
    page.locator("[data-phase=published]").wait_for()
    with page.expect_download() as downloaded:
        page.locator("[data-phase=published] a").click()
    assert downloaded.value.path().read_bytes()==b"Revision 3"
    page.locator("[data-pane=access]").click()
    page.locator("[data-manage]").click()
    dialog.locator("[name=account]").fill("engineer")
    dialog.locator("[name=reason]").fill("Проектная группа")
    dialog.locator("[type=submit]").click()
    page.locator(".cde-member").filter(has_text="engineer").wait_for()
    page.locator("[data-pane=packages]").click()
    page.locator("[data-command=create]").click()
    dialog.locator("[name=title]").fill("Монтажный комплект")
    dialog.locator("[name=recipient]").fill("ПТО")
    dialog.locator("[data-code]").fill("НС-01")
    dialog.locator("[data-name]").fill("Протокол")
    dialog.locator("[data-version]").select_option("2")
    dialog.locator("[data-append]").click()
    dialog.locator("[data-code]").last.fill("НС-02")
    dialog.locator("[data-name]").last.fill("Приложение")
    dialog.locator("[data-kind]").last.select_option("attachment")
    dialog.locator("[type=submit]").click()
    page.locator(".pack-card[data-status=gap]").wait_for()
    page.locator("[data-command=edit]").click()
    dialog.locator("[data-version]").last.select_option("4")
    dialog.locator("[type=submit]").click()
    page.locator("[data-command=seal]").click()
    dialog.locator("[name=reason]").fill("Утверждена опись")
    dialog.locator("[type=submit]").click()
    page.locator("[data-command=publish]").click()
    assert dialog.locator("[name=recipient]").input_value()=="ПТО"
    dialog.locator("[name=reason]").fill("Передать в ПТО")
    dialog.locator("[type=submit]").click()
    page.locator("[data-command=receipt]").click()
    dialog.locator("[name=received_on]").fill(date.today().isoformat())
    dialog.locator("[name=evidence]").fill("Квитанция № 1")
    dialog.locator("[type=submit]").click()
    page.locator(".pack-card[data-status=received]").wait_for()
    page.locator("[data-command=review]").click()
    dialog.locator("[name=evidence]").fill("Письмо № 2")
    dialog.locator("[data-response] select").first.select_option("returned")
    dialog.locator("[data-response] input").first.fill("Уточнить марку")
    dialog.locator("[type=submit]").click()
    page.locator(".pack-verdicts").filter(has_text="Ждём ответ · 1").wait_for()
    with page.expect_download() as downloaded:
        page.locator('.pack-card a[href^="/api/structure/cde/file?"]').click()
    with ZipFile(downloaded.value.path()) as archive:
        assert len(archive.namelist())==4 and archive.testzip() is None
    with page.expect_download() as downloaded:
        page.locator('.pack-card a[href^="/api/structure/cde/archive?"]').click()
    with ZipFile(downloaded.value.path()) as archive:
        assert "manifest.json" in archive.namelist() and archive.testzip() is None
        assert any(name.startswith("files/") for name in archive.namelist())
    page.locator("[data-pane=files]").click()
    page.locator('[data-path="01 Проектная документация"]').click()
    page.get_by_role("checkbox",name="ТЗ заказчика.txt").check()
    page.locator("[data-pull]").click()
    page.locator(".cde [data-source]").first.click()
    page.locator(".source-text").wait_for()
    page.goto(base + "#bi")
    page.locator(".rc-delivery").filter(has_text="Комплекты").locator("summary").first.click()
    assert "Уточнить марку" in page.locator(".rc-delivery").filter(has_text="Комплекты").text_content()
    page.locator(".rc-delivery details[open] a").filter(has_text="Монтажный комплект").click()
    page.locator(".pack-card[data-status=received]").wait_for()
    page.goto(base + "#bi")
    register=page.locator(".rc-delivery").filter(has_text="Выдача из СОД")
    register.locator("summary").first.click()
    register.locator("details a").first.click()
    page.locator("[data-phase=published]").first.wait_for()
    page.goto(base + "#bi")
    page.locator("[data-new-rule]").click()
    modal=page.locator(".rc-dialog")
    for key,value in dict(title="Отчёт ПТО",owner="ПТО",recipient="Заказчик",actor="Автор").items():
        modal.locator(f"[name={key}]").fill(value)
    modal.locator("[type=submit]").click()
    page.locator(".rc-task summary").first.click()
    page.locator(".rc-task [data-do]").first.click()
    form=page.locator("form.bi-issue")
    form.locator("[name=distribution]").fill("Внутри проекта")
    assert form.locator("[name=recipient]").input_value()=="Заказчик"
    form.locator("[type=submit]").click()
    page.locator(".edition").wait_for()
    page.locator("[data-mode=control]").click()
    page.locator(".rc-task summary").first.click()
    page.get_by_text("Подтвердить передачу").click()
    modal.locator("[name=evidence]").fill("Письмо № 1")
    modal.locator("[name=actor]").fill("Автор")
    modal.locator("[type=submit]").click()
    modal.wait_for(state="detached")
    page.locator("[data-filter=done]").click()
    page.locator(".rc-task").filter(has_text="Письмо № 1").wait_for()
    page.locator("[data-mode=weekly]").click()
    page.locator("[data-weeks]").select_option("4")
    page.locator("[data-weeks] option[value='4']:checked").wait_for(state="attached")
    page.locator("[data-week-metric=volume]").click()
    assert page.locator(".bi-series button").count()==4
    page.locator("[data-week='2']").click()
    assert "расхождения объёмов" in page.locator("[data-cut]").inner_text()
    page.locator("[data-mode=reports]").click()
    page.locator("[data-new]").click()
    form = page.locator("form.bi-issue")
    for field,value in {"author":"Автор","recipient":"Заказчик","distribution":"Тест",
                        "forecast":"Прогноз <script>test</script>"}.items():
        form.locator(f"[name={field}]").fill(value)
    form.locator("[type=submit]").click()
    page.locator(".edition").filter(has_text="Прогноз <script>test</script>").wait_for()
    with page.expect_download() as downloaded:
        page.locator("[data-html]").click()
    report=downloaded.value.path().read_text(encoding="utf-8")
    assert "Учебный протокол № 17" in report and "&lt;script&gt;" in report and "<script>" not in report
    page.reload()
    assert "Прогноз <script>test</script>" in page.locator(".edition").inner_text()
    page.locator(".rc-questions summary").click()
    page.locator("[data-ask]").first.click()
    for key,value in dict(title="Дополнить ТЗ",owner="ПТО",actor="Автор").items():
        modal.locator(f"[name={key}]").fill(value)
    modal.locator("[type=submit]").click()
    page.locator(".rc-questions a").first.click()
    assert "Дополнить ТЗ" in page.locator(".rc-task[open]").inner_text()
    page.locator("[data-mode=changes]").click()
    page.locator("[data-plan-filter]").select_option("responses")
    page.locator(".bi-protocols summary").click()
    protocol = page.locator(".bi-protocols a").filter(has_text="Учебный протокол № 17")
    assert "lc_protocol=" in protocol.get_attribute("href")
    page.locator("[data-series=review]").click()
    page.locator("button[data-state=gone]").click()
    change = page.locator("article.bi-change")
    assert "расхождение с описью" in change.inner_text()
    assert change.locator("a").count()==2
    with page.expect_download() as downloaded:
        page.locator("[data-export]").click()
    lines = downloaded.value.path().read_text(encoding="utf-8-sig").splitlines()
    assert len(lines)==2 and '"responses";"2";"3"' in lines[1]
    change.locator("a").first.click()
    assert "Спецификация к письму" in page.locator(".lc-grid article h2").inner_text()
    page.goto(base + "&bi_view=repeats#bi")
    assert "ДФ-140" in page.locator("article.bi-repeat").inner_text()
    assert page.locator("article.bi-repeat a").count()==4
    page.locator("[data-mode=summary]").click()
    page.locator("[data-metrics] [data-metric=volume]").click()
    assert page.locator(".bi-detail tbody tr").count() == 2
    page.locator(".bi-bars [data-plan=periods]").click()
    assert page.locator(".bi-detail tbody tr").count() == 1
    assert "Факт 8 · Предъявлено 8 м" in page.locator(".bi-detail").inner_text()
    with page.expect_download() as downloaded:
        page.locator("[data-export]").click()
    lines = downloaded.value.path().read_text(encoding="utf-8-sig").splitlines()
    assert len(lines) == 2 and '"periods";"3"' in lines[1] and '"12";"12";"8";"8";"м"' in lines[1]
    page.locator(".bi-detail td a").click()
    assert page.locator(".lc-grid article h2").inner_text() == "Монтаж линии"
    assert "lc_version=3" in page.url
    page.goto(base + "&lc_plan=responses&lc_tab=supply#lifecycle")
    inbox = page.locator(".response-list")
    inbox.wait_for()
    assert "Решение отклонено" in inbox.inner_text()
    for channel in ("Outlook","Teams","Телемост"):
        source = inbox.locator(".response-source").filter(has_text=channel)
        source.locator("summary").click()
        assert source.locator("p").inner_text()
    assert "Редакция совпала" in inbox.inner_text() and "Файл отсутствует" in inbox.inner_text()
    inbox.locator(".response-inventory summary").click()
    assert "отметка 2 · опись 2" in inbox.inner_text()
    search = page.get_by_label("Поиск обращения")
    search.fill("01-12 2026")
    assert inbox.locator("article:visible").count() == 1 and "Направлено в дело" in inbox.inner_text()
    search.clear()
    inbox.locator("[data-context=resolve]").click()
    assert "исполнении" in page.locator("dialog[open] [name=instruction_step]").inner_text()
    page.keyboard.press("Escape")
    inbox.locator("[data-key=complaint_event][data-context=letter]").click()
    action = page.locator("dialog[open]")
    assert action.locator("[name=depends]:checked").count() == 2
    assert action.locator('[name=response_step] option[value=close_case]').count() == 0
    action.locator("[name=response_step]").select_option("reply_draft")
    for name,value in {"title":"Ответ на отказ","basis":"Обсуждение","assessment":"Направить расчёт",
                       "reply_to_no":"З-38","reply_to_on":"2026-03-03",
                       "event_on":"2026-03-10","reason":"Подготовка ответа"}.items():
        action.locator(f"[name={name}]").fill(value)
    action.locator(".lc-primary").click()
    inbox.locator('[data-status=draft]').wait_for()
    page.locator('[data-pane=claims]').click()
    assert "Доля П-25 по № 44" in page.locator(".claim-list").inner_text()
    page.goto(base + "#overview")
    page.locator('.analysis-summary a[href="#summary"]').click()
    page.locator("#automatic-data [data-source]").first.wait_for()
    page.locator("#query").fill("текстбезсовпадений")
    page.locator("#automatic-data .empty").wait_for()
    page.locator(".analysis-nav a[href='#checks']").click()
    page.locator("#check-status").select_option("question")
    assert not page.locator("[data-check-results] .issue-card").count()
    page.locator("#check-status").select_option("discrepancy")
    page.locator('[data-check-results] [data-fact=act]').click()
    page.locator('#detail [data-source]').first.click()
    page.locator('#detail .source-text').wait_for()
    assert "10 м" in page.locator('#detail .source-text').inner_text()
    page.keyboard.press("Escape")
    page.goto(base + "&lc_plan=claims&lc_tab=supply#lifecycle")
    panel = page.locator(".claim-list")
    panel.wait_for()
    assert "Н-140" in panel.inner_text() and "Н-141" not in panel.inner_text()
    assert "Нарушен согласованный срок" in panel.inner_text()
    panel.locator("[data-do=add-kind]").click()
    dialog = page.locator("dialog[open]")
    assert dialog.locator("[name=depends]:checked").input_value() == "fault"
    for name, value in {"title": "Уточнение", "basis": "Учебная запись", "recipient": "Участок",
                        "event_on": "2026-04-16", "reason": "Проверка уведомления"}.items():
        dialog.locator(f"[name={name}]").fill(value)
    dialog.locator(".lc-primary").click()
    page.locator('[data-version] option[value="2"]').wait_for(state="attached")
    assert "Уточнение" in panel.inner_text()
    assert "Указать документ" in panel.inner_text()
    page.keyboard.press("Control+k")
    assert page.locator(".project-lookup input:focus").count() == 1
    page.keyboard.press("Control+Shift+k")
    page.locator(".screen-finder input").fill("Телемост")
    page.keyboard.press("Enter")
    page.locator(".meeting-work").wait_for()
    page.goto(base + "#documents")
    page.locator(".table-filter-toggle").first.click()
    controls = page.locator(".local-table-controls").first
    controls.locator("input").fill("agreement.txt")
    assert controls.locator("small").inner_text().startswith("1 из ")
    page.keyboard.press("Escape")
    assert controls.locator("input").is_hidden()
    page.locator(".project-table-sort").first.click()
    assert page.locator('th[aria-sort="ascending"]').count()
    page.set_viewport_size({"width": 390, "height": 850})
    page.locator(".section-finder").click()
    page.locator(".screen-finder input").fill("реестры")
    page.keyboard.press("Enter")
    page.locator(".registry-toolbar").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.goto(base + "#map")
    page.locator(".map-filter input").fill("претензии")
    assert page.locator(".screen-map-group:visible li:visible").count() == 1
    assert not errors, errors


def check_profiles(browser,server,workspace):
    from uvyazka.project_time import read
    from uvyazka.model_delivery import check as save_check
    data=read(workspace,"example")
    sample=next((m for m in data["models"] if m["counts"].get("elements")),None)
    if not sample:
        return
    save_check(workspace,"example",dataset=sample["dataset"],fields=["native_id"],section="elements",
               minimum=1,basis="Учебный профиль",expected=(sample["check"] or {}).get("id",0))
    page=browser.new_page()
    page.set_default_timeout(10000)
    page.goto(f"http://127.0.0.1:{server.server_port}/?project=example&bi_view=time&tm_view=profiles#bi")
    page.locator(".tm-editor summary").first.click()
    f=page.locator("form[data-profile='0']")
    f.locator("[name=discipline]").fill("ГП")
    f.locator("[name=stage]").fill("РД")
    f.locator("[name=reason]").fill("Учебная поставка")
    f.locator("[name=rules]").first.check()
    f.locator("button").click()
    run=page.locator("form[data-run]").first
    run.locator("select").select_option(index=1)
    run.locator("button").click()
    page.locator(".tm-profile > details[open]").first.wait_for()
    page.locator("[data-track=delivery]").click()
    page.locator("[data-step='-1']").click()
    page.locator("[data-from]").wait_for()
    assert not page.locator("form[data-run]").count()
    page.set_viewport_size({"width":390,"height":850})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


def check_holders(browser,server,workspace,key,files):
    from cde_demo import demo_reviews,demo_reissue
    from uvyazka.cde import inventory
    _,base=demo_reviews(workspace,key,files)
    demo_reissue(workspace,key,files,base)
    current=inventory(workspace,"example",key)["packages"][0]
    page=browser.new_page(viewport={"width":390,"height":850})
    page.goto(f"http://127.0.0.1:{server.server_port}/?project=example&package={current['id']}#cde")
    group=page.locator(".copy-register").first
    for name in ("Учесть уведомление","Подтвердить отзыв"):
        group.locator(".copy-holder").first.get_by_role("button",name=name).click()
        page.fill('.cde-dialog [name="occurred_on"]',date.today().isoformat())
        page.fill('.cde-dialog [name="evidence"]',"Учебная запись")
        page.click('.cde-dialog [type=submit]')
    page.locator(".copy-register summary").filter(has_text="отозвано 1 из 2").wait_for()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    card=page.locator(f'[data-pack-id="{current["id"]}"]')
    card.locator("summary").filter(has_text="Сопроводительные письма").click()
    card.locator("[data-command=letter]").click()
    for field,value in (("sender","Учебный проект"),("number","17т"),("signer","ГИП")):
        page.fill(f".cde-dialog [name={field}]",value)
    page.click(".cde-dialog [type=submit]")
    with page.expect_popup() as preview:
        card.get_by_text("Исх. № 17т",exact=False).first.click()
    preview.value.wait_for_selector("table")
    assert "Монтажный участок" not in preview.value.locator("body").inner_text()
    preview.value.close()
    card.locator("[data-command=dispatch]").click()
    page.fill(".cde-dialog [name=sent_on]",date.today().isoformat())
    page.fill(".cde-dialog [name=evidence]","Учебная квитанция")
    page.click(".cde-dialog [type=submit]")
    card.get_by_text("Учебная квитанция",exact=False).wait_for()
    from unittest.mock import patch
    from uvyazka.outlook_mail import make_reference
    mail=dict(direction="out",sent_at=date.today().isoformat()+"T09:00:00+03:00",subject="17б",
              to=current["recipient"],reference=make_reference(b"a",b"b"),has_attachments=True,
              message_id="<test@demo.invalid>",recipients=[dict(type=1,name=current["recipient"],address="test@demo.invalid")])
    def export(op,request,timeout):
        destination=Path(request["directory"])/"0"
        destination.mkdir()
        (destination/"0").write_bytes(files[current["destination"]])
        return [dict(mail,attachments=[dict(number=0,name="copy.zip",file="0",method=1)])]
    with patch("uvyazka.cde_outlook.OutlookMail") as factory:
        factory.return_value.search.return_value=dict(messages=[mail],matched=1,complete=True)
        factory.return_value.worker.side_effect=export
        card.locator("[data-command=letter]").click()
        page.fill(".cde-dialog [name=number]","17б")
        page.click(".cde-dialog [type=submit]")
        card.locator("[data-command=outlook]").click()
        page.click("[data-search-mail]")
        page.click("[data-check-mail]")
        page.locator("[data-proof]").filter(has_text="ZIP совпадает").wait_for()
        page.click(".cde-dialog [type=submit]")
        card.get_by_text("ZIP проверен",exact=False).wait_for()
        assert not inventory(workspace,"example",key)["packages"][0]["receipt"]
    with patch("uvyazka.cde_replies.OutlookMail") as inbox:
        message=dict(reference=make_reference(b"x",b"y"),direction="in",received_at=date.today().isoformat()+"T11:00:00+03:00",
                     subject="Ответ",message_id="<reply@demo.invalid>",in_reply_to=mail["message_id"],
                     sender_address="test@demo.invalid",body="Получили. <script>throw 1</script>")
        failure=dict(message,reference=make_reference(b"x",b"n"),message_class="REPORT.IPM.Note.NDR",
                     body="Final-Recipient: rfc822; test@demo.invalid\nAction: failed\nStatus: 5.2.2")
        from uvyazka.outlook_dsn import extract
        extract(failure,[dict(mime_type="message/delivery-status",number=2)],lambda *_:
                b"Reporting-MTA: dns; mail.demo.invalid\n\nFinal-Recipient: rfc822; test@demo.invalid\nAction: failed\nStatus: 5.2.2\n"
                b"\nFinal-Recipient: rfc822; other@demo.invalid\nAction: delayed\nStatus: 4.4.1")
        inbox.return_value.search.return_value=dict(messages=[message,failure],matched=2,complete=True)
        inbox.return_value.read.side_effect=lambda ref,**kw: failure if ref==failure["reference"] else message
        card.locator("[data-command=reply]").click()
        page.locator("[data-answers] .cde-delivery-log").filter(has_text="Ящик переполнен").wait_for()
        page.click("[data-answers] .cde-dsn summary")
        assert "test@demo.invalid" in page.locator("[data-answers] .cde-dsn .target").inner_text()
        assert "Задержка" in page.locator("[data-answers] .cde-dsn").inner_text()
        assert page.locator("[data-answers] option").count()==2
        page.select_option("[data-answers] select",index=1)
        page.wait_for_selector("[data-check-reply] pre")
        assert page.locator("[data-check-reply] script").count()==0
        page.fill(".cde-dialog [name=incoming]","ВХ-42")
        page.fill(".cde-dialog [name=received_on]",date.today().isoformat())
        page.fill(".cde-dialog [name=evidence]","Подтверждение получателя")
        page.check("[data-check-reply] [type=checkbox]")
        page.click(".cde-dialog [type=submit]")
        card.locator("summary").filter(has_text="Ответ Outlook").wait_for()
    page.locator(f'[data-pack-id="{current["id"]}"] [data-command=full]').click()
    assert page.locator(".cde-dialog [data-line]").count()==13
    page.fill('.cde-dialog [name="basis"]',"Контроль")
    page.click('.cde-dialog [type=submit]')
    page.locator(".pack-origin").filter(has_text="Полный перевыпуск").wait_for()
    assert inventory(workspace,"example",key)["packages"][0]["full"]["required"]==13
    page.click("[data-pane=benchmarks]")
    page.click("[data-mark='0']")
    for field,value in (("name","Рп-1"),("datum","БС"),("height_m","15,125"),("accuracy","II"),
                        ("since",date.today().isoformat()),("until",date.today().isoformat()),("basis","Протокол")):
        page.fill(f".cde-dialog [name={field}]",value)
    page.click(".cde-dialog [type=submit]")
    page.locator("[data-mark='1']").wait_for()
    assert inventory(workspace,"example",key)["surveys"][0]["vertical"]["outdated"]
    page.close()


def check_alignment(browser,server,workspace,key,files):
    from importlib.util import find_spec
    if not find_spec("ezdxf"):
        return
    from cde_demo import demo_alignment
    from uvyazka.cde import inventory
    import json
    demo_alignment(workspace,key,files)
    a,b=inventory(workspace,"example",key)["versions"][:2]
    page=browser.new_page()
    errors=[]
    page.on("pageerror",lambda e: errors.append(str(e)))
    url=f"http://127.0.0.1:{server.server_port}/api/structure/cde/alignment"
    page.goto(f"{url}?project_id=example&source_id={key}&version={a['version']}&previous={b['version']}")
    page.locator("#apply").click()
    page.locator("#lens").click()
    assert page.locator("#lens").get_attribute("aria-pressed")=="true"
    page.locator("#lens").click()
    page.locator("#register").click()
    for i in range(2):
        for field,value in (("axes","XY"),("heights","БС"),("system","Учебная")):
            page.fill(f'#sheet [name="{field}{i}"]',value)
    page.fill('#sheet [name="basis"]',"Контрольные пары")
    page.click("#sheet button[type=submit]")
    page.locator("#history summary").wait_for()
    page.reload()
    page.locator("#history summary").click()
    page.locator("#history button").click()
    page.locator("#apply").click()
    with page.expect_download() as save:
        page.locator("#export").click()
    result=json.loads(Path(save.value.path()).read_text(encoding="utf-8"))
    assert result["errorC"]<1e-6 and abs(result["angle"]+.14)<1e-8
    view=json.loads(page.locator("#data").text_content())
    handle=next(e["id"] for e in view["layers"][0]["entities"] if e["kind"]=="POINT")
    page.click("#surveyTab")
    page.click("#import")
    sample=f"id;x;y\n{handle};-1000;-2000".encode()
    page.set_input_files("#survey [name=file]",dict(name="gps.csv",mimeType="text/csv",buffer=sample))
    for field,value in (("unit","mm"),("axes","xy")):
        page.select_option(f"#survey [name={field}]",value)
    page.fill("#survey [name=default]","1")
    page.fill("#survey [name=basis]","Тест")
    page.check("#survey [name=confirmed]")
    page.click("#survey button[type=submit]")
    page.click("#pointCard button")
    for field,value in (("number","17"),("document","Протокол"),("signer","Эксперт"),
                        ("issued_on",date.today().isoformat())):
        page.fill(f"#approval [name={field}]",value)
    page.click("#approval button[type=submit]")
    page.locator("#pointCard p").filter(has_text="Протокол № 17").wait_for()
    assert inventory(workspace,"example",key)["surveys"][0]["pending"]==0
    with page.expect_download() as exported:
        page.click("#surveyCsv")
    csv=Path(exported.value.path()).read_text(encoding="utf-8-sig")
    assert "Протокол" in csv and "Превышение" in csv and "gps.csv" in csv
    page.click("#import")
    mark=next(e["id"].split("/")[-1] for e in view["layers"][0]["entities"] if e.get("blocks"))
    sample=f"id;x;y;z;tolerance_h_mm\n{mark};4300;8250;12000;10".encode()
    page.set_input_files("#survey [name=file]",dict(name="h.csv",mimeType="text/csv",buffer=sample))
    page.check("#heightCheck")
    for k in ("datum","benchmark","before","after"):
        page.fill(f"#survey [name={k}]","БС" if k=="datum" else "Рп-1")
    page.check("#survey [name=meaning]")
    page.click("#survey button[type=submit]")
    page.wait_for_selector("#matches select")
    assert page.locator("#matches select").count()==2
    for option in page.locator("#matches select").all():
        option.select_option(index=1)
    page.click("#survey button[type=submit]")
    page.wait_for_selector("#bars button")
    assert "+13" in page.locator("#pointCard").inner_text()
    page.click("#xyMode")
    page.click("#bars button")
    assert page.locator("#hMode").get_attribute("aria-pressed")=="true"
    page.click("#surveyTab")
    page.locator("#diff").click()
    assert "Только сейчас · 1" in page.locator("#legend").inner_text()
    page.set_viewport_size({"width":390,"height":850})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator(".pair select").first.select_option(index=0)
    assert page.locator("#apply").is_disabled() and page.locator("#export").is_disabled()
    assert not errors,errors
    page.close()


if __name__ == "__main__":
    with TemporaryDirectory() as root, sync_playwright() as pw, webdav() as (url,files):
        workspace = bi_demo(Path(root))
        key=seed(workspace,url,files)
        with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(workspace)) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                browser = pw.chromium.launch(channel="chrome", headless=True)
                check(browser.new_page(), f"http://127.0.0.1:{server.server_port}/?project=example")
                check_alignment(browser,server,workspace,key,files)
                check_holders(browser,server,workspace,key,files)
                check_profiles(browser,server,workspace)
                browser.close()
                print("Project UI OK")
            finally:
                server.shutdown()
                worker.join()
