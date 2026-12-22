window.UvyazkaEquipmentKit = (() => {
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const statuses = {discrepancy:'Расхождения',ambiguous:'Нужны уточнения',missing:'Не извлечено',match:'Совпадения'};

  function downloadReport(report, data) {
    function cell(value) {
      let text = String(value ?? '');
      if (/^[=+\-@]/.test(text.trimStart()) || /^[\t\r\n]/.test(text)) text="'"+text;
      return '"'+text.replace(/"/g,'""')+'"';
    }
    const measurements = items => items.map(item=>(item.qualifier==='min'?'не менее ':'')+item.value+(item.field==='power'?' кВт':'')).join('\n');
    const evidence = items => items.map(({source})=>`${source.relative_path} · PDF ${source.page_number} · SHA-256 ${source.sha256}${source.ocr?' · OCR':''}`).join('\n');
    const rows = [['Группа', 'Параметр', 'Результат', 'Документ 1', 'Значение 1', 'Основание 1', 'Документ 2', 'Значение 2', 'Основание 2', 'Пояснение', 'Перепроверка источников']];
    for (const item of report.items) rows.push([data.profiles[report.profile],data.fields[item.field],statuses[item.status],
      data.roles[item.left],measurements(item.left_evidence),evidence(item.left_evidence),data.roles[item.right],
      measurements(item.right_evidence),evidence(item.right_evidence),item.reason,
      [item.left,item.right].filter(role=>report.sources[role].stale).map(role=>data.roles[role]).join(', ')]);
    const url = URL.createObjectURL(new Blob(['\ufeff',rows.map(row=>row.map(cell).join(';')).join('\r\n')],{type:'text/csv;charset=utf-8'}));
    const download = document.createElement('a');
    download.href=url;
    download.download=`equipment-kit-${report.run_id.slice(0,12)}.csv`;
    download.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  }

  function parsePages(value, limit) {
    const pages = new Set();
    for (const part of value.split(',')) {
      const m = /^(\d+)(?:\s*[-–—]\s*(\d+))?$/.exec(part.trim());
      if (!m) throw Error('Укажите страницы через запятую. Диапазон можно записать через дефис.');
      const first=Number(m[1]), last=Number(m[2]||m[1]);
      if (!Number.isSafeInteger(last)||first<1||last<first||last-first>=limit) throw Error(`Укажите до ${limit} физических страниц.`);
      for (let page=first;page<=last;page++) pages.add(page);
      if (pages.size>limit) throw Error(`Укажите до ${limit} физических страниц.`);
    }
    return [...pages];
  }

  function mount(host, project, objectId) {
    host.innerHTML = `<details class="equipment-kit"><summary>Найти расхождения в комплекте</summary>
      <div data-kit-body></div><p data-kit-error role="alert"></p></details>`;
    const panel = host.firstElementChild;
    const body = panel.querySelector('[data-kit-body]');
    const errors = panel.querySelector('[data-kit-error]');
    const url = '/api/structure/equipment-kit?' + new URLSearchParams({project_id:project,object_id:objectId});
    const params = new URLSearchParams(location.search);
    const requested = params.get('record')===objectId ? params.get('kit') : null;
    const requestedRun = /^[a-f0-9]{64}$/.test(requested||'') ? requested : null;
    let loaded = false, loading = false;

    async function request(target, options) {
      const response = await fetch(target,options);
      const data = await response.json();
      if (!response.ok) throw Error(data.error || 'Не удалось прочитать сверку оборудования.');
      return data;
    }

    function render(data) {
      const documents = new Map(data.documents.map(doc=>[doc.doc_id,doc]));
      const roles = Object.entries(data.roles);
      body.innerHTML = `<details class="equipment-kit-parameters" ${data.latest?'':'open'}><summary>Источники и страницы</summary>
        <form class="equipment-kit-form"><label>Группа оборудования<select name="profile" required>
        ${Object.entries(data.profiles).map(([id,label])=>`<option value="${esc(id)}">${esc(label)}</option>`).join('')}</select></label>
        <p>Выберите ПД, РД и утверждённое ТЗ. Укажите по каждому источнику физические страницы PDF.</p>
        ${roles.map(([id,label])=>`<fieldset><legend>${esc(id==='tz'?'Утверждённое ТЗ':label)}</legend><label>Документ<select name="${id}" required>
          <option value="">Выберите PDF</option>${data.documents.map(doc=>`<option value="${esc(doc.doc_id)}">${esc(doc.name)} · ${esc(doc.relative_path.split('/').slice(-3,-1).join(' / '))}</option>`).join('')}</select></label>
          <label>Страницы<input name="${id}-pages" required placeholder="3, 5–7" maxlength="120" inputmode="text"></label></fieldset>`).join('')}
        ${data.source_count>data.documents.length?`<p>Показано ${data.documents.length} из ${data.source_count} PDF, начиная с прочитанных.</p>`:''}
        <button type="submit" ${data.documents.length<3?'disabled':''}>Сверить оборудование</button></form></details>
        <div data-kit-report aria-live="polite"></div>`;
      const form = body.querySelector('form');
      const output = body.querySelector('[data-kit-report]');
      const submit = form.querySelector('button');
      if (data.documents.length<3) errors.textContent='Для сверки нужны три зарегистрированных PDF, связанных с объектом.';
      if (data.latest) {
        form.elements.profile.value = data.latest.profile;
        for (const [role, source] of Object.entries(data.latest.sources)) {
          form.elements[role].value = source.doc_id;
          form.elements[role+'-pages'].value = source.pages.join(', ');
        }
        showReport(data.latest);
      }

      function evidenceItem(item) {
        const source = item.source;
        const href = '/api/pdf?' + new URLSearchParams({project_id:project,doc_id:source.doc_id,sha256:source.sha256}) + '#page='+source.page_number;
        const value = (item.qualifier==='min'?'не менее ':'')+item.value+(item.field==='power'?' кВт':'');
        return `<div class="equipment-kit-evidence"><strong>${esc(value)}</strong><small>${esc(item.excerpt)}</small>
          <a data-open-pdf data-filename="${esc(source.name)}" href="${esc(href)}">PDF · стр. ${source.page_number} ↗</a>${source.ocr?' <small>OCR</small>':''}</div>`;
      }

      function showReport(report) {
        const stale = Object.values(report.sources).some(source=>source.stale);
        const ocr = Object.values(report.coverage).some(pages=>pages.some(page=>page.status==='ocr'));
        const href = '/?' + new URLSearchParams({project,register:'objects',record:objectId,kit:report.run_id}) + '#registers';
        output.innerHTML = `<h4>${esc(data.profiles[report.profile]||'Сверка оборудования')}</h4>
          <div class="equipment-kit-actions"><a href="${esc(href)}">Ссылка на сохранённую сверку ↗</a>
          <button type="button" data-kit-download>Скачать ведомость CSV</button></div>
          ${stale?'<p role="status">Источник или его извлечение обновились. Перед использованием повторите сверку.</p>':''}
          ${ocr?'<p>Комплект содержит страницы OCR. Сверьте распознанные строки с PDF.</p>':''}
          <details class="equipment-kit-coverage"><summary>Страницы комплекта</summary><ul>${roles.map(([id,label])=>
            `<li>${esc(label)} · ${esc(report.sources[id].name)}<small>${report.coverage[id].map(page=>esc(`${page.page_number} · ${page.status==='unread'?'без текста':page.status==='ocr'?'OCR':'текст'}${page.truncated?', часть страницы':''}`)).join(' · ')}</small></li>`).join('')}</ul></details>
          <label>Результаты<select data-kit-filter><option value="">Все · ${report.items.length}</option>
            ${Object.entries(statuses).map(([key,label])=>`<option value="${key}" ${key==='discrepancy'&&report.counts[key]?'selected':''}>${esc(label)} · ${report.counts[key]}</option>`).join('')}</select></label>
          <div class="equipment-kit-findings"></div>`;
        const picker = output.querySelector('select');
        const findings = output.querySelector('.equipment-kit-findings');
        output.querySelector('[data-kit-download]').onclick=()=>downloadReport(report,data);
        function filter() {
          findings.innerHTML = report.items.filter(item=>!picker.value||item.status===picker.value).map(item=>`
            <article><h5>${esc(data.fields[item.field])} · ${esc(data.roles[item.left])} ↔ ${esc(data.roles[item.right])}</h5>
              ${item.status==='ambiguous'||item.status==='missing'?`<p>${esc(item.reason)}</p>`:''}<div class="equipment-kit-pair">
                ${[[item.left,item.left_evidence],[item.right,item.right_evidence]].map(([role,items])=>`<section aria-label="${esc(data.roles[role])}">
                  <small>${esc(data.roles[role])}</small>${items.map(evidenceItem).join('')||'<span>Значение не извлечено</span>'}</section>`).join('')}</div></article>`).join('')||'<p>Записей в этом отборе нет.</p>';
        }
        picker.onchange=filter;
        filter();
      }

      form.onsubmit = async event => {
        event.preventDefault();
        submit.disabled=true;
        errors.textContent='';
        try {
          const sources = Object.fromEntries(roles.map(([id])=>{
            const doc = documents.get(form.elements[id].value);
            if (!doc) throw Error('Выберите PDF для каждого источника.');
            const pages = parsePages(form.elements[id+'-pages'].value,data.max_pages);
            if (pages.some(page=>page>doc.page_count)) throw Error(`Страница выходит за пределы файла «${doc.name}».`);
            return [id,{doc_id:doc.doc_id,sha256:doc.sha256,pages}];
          }));
          const token = (await request('/api/structure/config')).write_token;
          if (!host.isConnected) return;
          const report = await request(url,{method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':token},
            body:JSON.stringify({object_id:objectId,profile:form.elements.profile.value,sources})});
          if (host.isConnected) {
            showReport(report);
            form.closest('details').open=false;
            output.scrollIntoView({block:'nearest'});
          }
        } catch (error) {
          if (host.isConnected) UvyazkaLanguage.showError(errors,error,'Сверка оборудования не завершена.');
        } finally { submit.disabled=false; }
      };
    }

    panel.ontoggle = async () => {
      if (!panel.open||loading||loaded) return;
      loading=true;
      errors.textContent='';
      body.textContent='Открываем комплект…';
      try {
        const data = await request(requestedRun ? url+'&run_id='+requestedRun : url);
        if (host.isConnected) {render(data);loaded=true;}
      } catch(error) {
        body.textContent='';
        if (host.isConnected) UvyazkaLanguage.showError(errors,error,'Не удалось открыть комплект.');
      } finally {loading=false;}
    };
    if (requestedRun || requested==='latest') panel.open = true;
  }
  return {mount};
})();
