/* Intent: RP/GIP inspect source grids and hand work to an AI client.
   Hierarchy: coverage/action, source navigation, literal cells, independent reading.
   Palette/surfaces: existing paper/ink/accent tokens; depth: borders only.
   Work view: source → selected row/object → pinned conclusion. Fixed inventory and
   next unfinished unit lead; JSON and revision history stay in details, no global completion ring.
   Typography: inherited Segoe, monospace for addresses; spacing: 8/12/16/24px. */
window.UvyazkaStructure = (() => {
  const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const states = {value:'Значение',empty:'Пустая ячейка',absent:'Ячейки нет',formula:'Формула',merged_continuation:'Продолжение объединения',unresolved_empty:'Пустота или отсутствие — не разобрано',unresolved_or_merged:'Объединение / не разобрано',unresolved_merge:'Неясное объединение',question:'Вопрос',unreadable:'Не читается'};
  const comparisons = {matches_literal:'Совпадает буквально',matches_numeric:'Совпадает численно',discrepancy:'Расхождение чтения',question:'Вопрос',unreadable:'Не читается',stale:'Устаревший источник'};
  async function mount(host, project) {
    host.innerHTML = `<section class="structure"><div class="panel structure-head"><div><h2>Листы и таблицы</h2><p>Исходные ячейки, адреса и версии — в общей базе проекта. Чтение человека и модели сохраняется рядом.</p></div><button class="rvt-primary" data-build>Собрать структуру</button><button data-retry hidden>Повторить до 10 неудачных файлов</button><button data-pause hidden>Остановить после порции</button><p data-coverage role="status">Читаем каталог…</p><p data-progress role="status"></p><p data-error role="alert"></p></div><div class="structure-layout"><aside class="panel structure-tree"><label>Состав <select data-kind><option value="sheets">Листы и части</option><option value="tables">Таблицы</option><option value="documents">Файлы и ограничения</option><option value="analyses">Разборы и вопросы</option><option value="tasks">Проверки и продолжение</option></select></label><label>Поиск <input data-query placeholder="Имя, заголовок, источник"></label><div data-catalog></div><button data-more hidden>Ещё</button></aside><div class="panel structure-content"><div data-grid><p class="detail-info">Выберите таблицу слева. Непрочитанный документ не считается ошибкой проекта.</p></div><div data-cell class="structure-cell"></div></div></div></section>`;
    const root=host.firstElementChild, $=s=>root.querySelector(s), alive=()=>root.isConnected;
    const params = new URL(location.href).searchParams;
    const objectId = params.get('project')===project ? params.get('structure_object') : null;
    let kind='sheets',query='',catalogOffset=0,catalogNext=null,tableId='',analysisId='',taskId='',taskData=null,taskOffset=0,rowOffset=0,colOffset=0,gridData=null,selected=null,stop=false,busy=false,catalogGeneration=0,gridGeneration=0;
    const url=(path,params={})=>'/api/structure/'+path+'?'+new URLSearchParams({project_id:project,...params});
    async function get(path,params={}){const r=await fetch(url(path,params)),d=await r.json();if(!r.ok)throw Error(d.error);return d;}
    async function post(path,body){const config=await get('config');if(!alive())throw Error('Проект закрыт');const r=await fetch(url(path),{method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':config.write_token},body:JSON.stringify(body)});const d=await r.json();if(!r.ok)throw Error(d.error);return d;}
    function error(e){if(alive())UvyazkaLanguage.showError($('[data-error]'),e);}
    function coverage(c){$('[data-retry]').hidden=!c.failed_documents;$('[data-coverage]').textContent=`Файлы: ${c.indexed_documents} прочитано, ${c.partial_documents} частично, ${c.pending_documents} ожидают, ${c.failed_documents} не удалось, ${c.unsupported_documents} других форматов, ${c.unhashed_documents} без снимка. Листы / части: ${c.indexed_units} из ${c.total_known_units} известных. Таблиц: ${c.tables}, строк: ${c.stored_rows}. Это покрытие извлечения, не число ошибок проекта.`;}
    async function catalog(append=false){
      const filter = kind==='tasks'&&objectId ? {object_id:objectId} : {};
      const generation=++catalogGeneration,data=await get(kind==='tasks'?'tasks':'catalog',{kind,q:query,offset:catalogOffset,...filter});
      if(!alive()||generation!==catalogGeneration)return;
      if(data.coverage)coverage(data.coverage);catalogNext=data.next_offset;$('[data-more]').hidden=catalogNext===null;
      const html=data.items.map(item=>{
        if(kind==='tasks')return `<button class="structure-entry" data-task-id="${esc(item.task_id)}"><strong>${esc(item.title)}</strong><small>Разобрано ${item.counts.reviewed} из ${item.counts.total} выбранных единиц · перепроверить ${item.counts.needs_recheck}</small><span>${esc(item.scope)}</span></button>`;
        if(kind==='analyses')return `<button class="structure-entry" data-analysis-id="${esc(item.analysis_id)}"><strong>${esc(item.title)}</strong><small>${item.reader==='model'?'Модель':'Человек'} · версия ${item.revision} · ${item.current_sources?'зарегистрированные версии совпадают':'есть устаревшие источники'}</small><span>${esc(item.summary)}</span></button>`;
        if(kind==='documents')return `<article><strong>${esc(item.relative_path)}</strong><small>${esc(({indexed:"Прочитано",ready:"Прочитано",complete:"Прочитано",partial:"Прочитано частично",pending:"Ожидает чтения",failed:"Не удалось прочитать",unsupported:"Нужен отдельный обработчик",unhashed:"Источник ещё не проверен",needs_refresh:"Нужно обновить",source_missing:"Источник недоступен"})[item.status]||"Требует проверки")}</small>${item.progress?.payload?`<details><summary>Диагностика</summary><pre>${esc(item.progress.payload)}</pre></details>`:''}</article>`;
        if(kind==='tables')return `<button class="structure-entry" data-table="${esc(item.table_id)}"><strong>${esc(item.name)}</strong><small>${esc(item.source.relative_path)} · ${esc(item.unit_name)} · ${item.row_count} × ${item.column_count}</small></button>`;
        return `<details class="structure-unit"><summary>${esc(item.name)}<small>${esc(item.source.relative_path)}</small></summary><small>${item.physical_page?'Физическая страница PDF':'Структурная часть, не физическая страница'}</small>${item.table_ids.map((id,n)=>`<button class="structure-entry" data-table="${esc(id)}">Таблица ${n+1}</button>`).join('')||'<p>Таблиц не обнаружено.</p>'}${item.warnings.map(w=>`<p class="structure-warning">${UvyazkaLanguage.errorHtml(w,"Часть структуры источника требует проверки.")}</p>`).join('')}</details>`;
      }).join('')||'<p>Нет записей. Соберите структуру или измените поиск.</p>';
      if(append)$('[data-catalog]').insertAdjacentHTML('beforeend',html);else $('[data-catalog]').innerHTML=html;
    }
    const workStates={pending:'Ожидает',working:'В работе',blocked:'Нужны данные',reviewed:'Разобрано',needs_recheck:'Перепроверить'};
    const objectLink = id => '/?' + new URLSearchParams({project,register:'objects',record:id}) + '#registers';

    function taskSource(src, documents) {
      const doc = documents?.[src.doc_id];
      const name = doc?.relative_path?.split('/').pop() || 'Исходный документ';
      const pdf = doc?.extension==='.pdf' ? '/api/pdf?' + new URLSearchParams({project_id:project,doc_id:src.doc_id,sha256:src.sha256}) + (src.page_number?'#page='+src.page_number:'') : '';
      const reference = {doc_id:src.doc_id,sha256:src.sha256,page_number:src.page_number||1};
      let action = '';
      if (src.table_id) action = `<button type="button" data-table="${esc(src.table_id)}" data-table-row="${src.row_number||1}">Таблица${src.row_number?' · строка '+src.row_number:''} →</button>`;
      else if (pdf) action = `<a href="${esc(pdf)}" target="_blank" rel="noopener">PDF${src.page_number?' · страница '+src.page_number:''} ↗</a>`;
      else if (doc?.index_status==='text_indexed') action = `<button type="button" data-source="${esc(JSON.stringify(reference))}">Читать фрагмент →</button>`;
      return `<li>${src.label?`<strong>${esc(src.label)}</strong> · `:''}<span title="${esc(doc?.relative_path||'')}">${esc(name)}</span> ${action}<details><summary>Версия источника</summary><code>${esc(src.doc_id)} · ${esc(src.sha256)}</code></details></li>`;
    }

    function reviewUnit(unit, data) {
      const reviewed = unit.effective_state==='reviewed';
      const open = data.next_action?.unit_id===unit.id || reviewed || unit.effective_state==='blocked';
      const result = unit.result;
      const sources = unit.sources.map(source=>taskSource(source,data.source_documents)).join('');
      const currentSources = unit.sources.map(source=>taskSource({...source,sha256:data.source_documents?.[source.doc_id]?.sha256},data.source_documents));
      const canRebase = unit.stale_reasons.includes('source_changed') && unit.sources.every(source=>{
        const doc = data.source_documents?.[source.doc_id];
        return doc?.sha256 && doc?.index_status!=='source_missing' && !source.table_id && (!source.page_number||source.page_number<=doc.page_count);
      });
      return `<details class="structure-work-unit" ${open?'open':''}><summary><strong>${esc(workStates[unit.effective_state])}</strong> · ${esc(unit.title)}${reviewed?` · ${esc(checkLabels[unit.outcome])}`:''}</summary>
        ${unit.notes?`<p>${esc(unit.notes)}</p>`:''}${unit.stale_reasons.length?'<p class="structure-warning">Основания изменились. Старый результат сохранён в истории.</p>':''}
        <ul class="structure-work-sources">${sources}</ul>
        ${result?`<button type="button" data-analysis-id="${esc(result.analysis_id)}" data-analysis-reader="${esc(result.reader)}" data-analysis-revision="${result.revision}">Открыть зафиксированный вывод · версия ${result.revision} →</button>`:''}
        <form data-task-update="${esc(unit.id)}"><label>Ход проверки<select name="state"><option value="">Сохранить текущий статус</option><option value="working">Взять в работу</option><option value="blocked">Нужны данные</option><option value="pending">Вернуть в очередь</option></select></label>
          <label>Правка или действие до выпуска<textarea name="notes" maxlength="4000">${esc(unit.notes)}</textarea></label>
          ${canRebase?`<details><summary>Перепривязать источники</summary><ul class="structure-work-sources">${currentSources.join('')}</ul><label class="structure-work-inline"><input type="checkbox" name="rebase"> Я проверил указанные страницы в текущих версиях. Вернуть пункт на сверку.</label></details>`:''}
          <button type="submit">Сохранить ход проверки</button></form>
        ${unit.effective_state==='needs_recheck' && unit.stale_reasons.includes('source_changed') ? '' : `<details><summary>Зафиксировать вывод</summary><form data-conclusion="${esc(unit.id)}">
          <label>Результат<select name="outcome" required><option value="">Выберите результат</option>${Object.entries(checkLabels).filter(([key])=>key!=='unchecked').map(([key,label])=>`<option value="${key}">${esc(label)}</option>`).join('')}</select></label>
          <label>Вывод по указанным источникам<textarea name="conclusion" required maxlength="4000"></textarea></label>
          <button type="submit">Сохранить вывод</button><p data-conclusion-status role="status"></p></form></details>`}
        <details><summary>Привязать готовый разбор</summary><form data-task-update="${esc(unit.id)}"><input type="hidden" name="link_result" value="1">
          <label>ID разбора<input name="analysis_id" required value="${esc(result?.analysis_id||'')}"></label><label>ID пункта<input name="check_id" required value="${esc(result?.check_id||'')}"></label>
          <label>Автор разбора<select name="reader"><option value="model" ${result?.reader==='model'?'selected':''}>Модель</option><option value="human" ${result?.reader==='human'?'selected':''}>Человек</option></select></label>
          <label>Версия<input name="result_revision" type="number" min="1" value="${result?.revision||1}" required></label><button type="submit">Привязать результат</button></form></details></details>`;
    }

    async function loadTask(id,offset=0){
      const generation=++gridGeneration,data=await get('tasks',{task_id:id,unit_offset:offset,...(objectId?{object_id:objectId}:{})});
      if(!alive()||generation!==gridGeneration)return;
      taskId=id;taskOffset=offset;taskData=data;analysisId='';tableId=null;selected=null;$('[data-cell]').innerHTML='';
      const c=data.counts,all=data.units,next=all.find(u=>u.id===data.next_action?.unit_id);
      const exports=['markdown','csv','json'].map(format=>`<a data-report-format="${format}" href="${url('report',{task_id:id,revision:data.revision,format})}" download="${esc(id)}-r${data.revision}.${format==='markdown'?'md':format}">${format==='markdown'?'Ведомость Markdown':format.toUpperCase()}</a>`).join(' · ');
      const statement = format=>esc(url('report',{task_id:id,revision:data.revision,format}));
      const linkParams = new URLSearchParams({project,structure_task:id});
      if (data.object_id) linkParams.set('structure_object',data.object_id);
      $('[data-grid]').innerHTML = `<section class="structure-work">
        ${data.object_id?`<a href="${esc(objectLink(data.object_id))}">← Карточка объекта</a>`:''}
        <h3>${esc(data.title)}</h3><small>Версия ${data.revision} · ${data.actor==='human'?'Человек':'Модель'}</small><p>${esc(data.scope)}</p>
        <a href="?${linkParams}#structure">Ссылка на эту проверку ↗</a>
        <p><a data-statement href="${statement('html')}" target="_blank" rel="noopener">Ведомость сверки ↗</a> ·
          <a data-statement-pdf href="${statement('pdf')}" target="_blank" rel="noopener">PDF с листами источников ↗</a></p>
        <small>Ведомость включает все выбранные пункты сохранённой версии. В PDF добавляются только выбранные страницы из проверенных файлов.</small>
        <p>Выгрузить состав проверки · ${exports}</p>
        <p class="structure-work-count"><strong>Разобрано ${c.reviewed} из ${c.total}</strong> · перепроверить ${c.needs_recheck} · нужны данные ${c.blocked}</p>
        <p>Совпадений ${data.outcomes.match} · расхождений ${data.outcomes.discrepancy} · вопросов ${data.outcomes.question}</p>
        ${next?`<p class="detail-info">Следующий пункт · ${esc(next.title)}</p>`:''}${all.map(unit=>reviewUnit(unit,data)).join('')}
        <div class="structure-pages"><button data-task-page="prev" ${offset?'':'disabled'}>← Единицы</button><span>${all.length?offset+1:0}–${offset+all.length} / ${c.total}</span>
        <button data-task-page="next" ${data.next_unit_offset===null?'disabled':''}>Единицы →</button></div>
        <details><summary>Состояние и точные ссылки</summary><pre>${esc(JSON.stringify(data,null,2))}</pre></details></section>`;
    }
    async function saveTaskForm(form){
      const savedTask=taskId,revision=taskData.revision,values=new FormData(form),patch={unit_id:form.dataset.taskUpdate},button=form.querySelector('button[type=submit]');
      if (values.has('notes')) patch.notes=values.get('notes');
      if(values.get('state'))patch.state=values.get('state');
      if(values.get('link_result')){patch.state='reviewed';patch.result={analysis_id:values.get('analysis_id'),check_id:values.get('check_id'),reader:values.get('reader'),revision:Number(values.get('result_revision'))};}
      if (values.has('rebase')) {
        patch.state='pending';
        const unit = taskData.units.find(unit=>unit.id===patch.unit_id);
        patch.sources=unit.sources.map(source=>({...source,sha256:taskData.source_documents[source.doc_id].sha256}));
      }
      button.disabled=true;
      try{await post('task-update',{task_id:savedTask,updates:[patch],expected_revision:revision,actor:'human',request_id:crypto.randomUUID(),reason:patch.notes||'Человек продолжил проверку в локальной панели'});if(alive()&&taskId===savedTask)await loadTask(savedTask,taskOffset);}
      catch(e){error(e);}finally{if(button.isConnected)button.disabled=false;}
    }
    async function saveConclusion(form) {
      const savedTask = taskId;
      const values = new FormData(form);
      const button = form.querySelector('button');
      const status = form.querySelector('[data-conclusion-status]');
      const payload = {task_id:savedTask,unit_id:form.dataset.conclusion,outcome:values.get('outcome'),
        conclusion:values.get('conclusion').trim(),expected_revision:taskData.revision,actor:'human'};
      const signature = JSON.stringify(payload);
      if (form.dataset.signature!==signature) {
        form.dataset.signature=signature;
        form.dataset.requestId=crypto.randomUUID();
      }
      button.disabled=true;
      status.textContent='Сохраняем вывод…';
      try {
        await post('task-conclusion',{...payload,request_id:form.dataset.requestId});
        if (alive()&&taskId===savedTask) {
          await loadTask(savedTask,taskOffset);
          await catalog();
        }
      } catch (e) {
        if (status.isConnected) UvyazkaLanguage.showError(status,e,'Не удалось сохранить вывод.');
      } finally { button.disabled=false; }
    }
    async function loadAnalysis(id,reference={}){
      const returnTask = taskId;
      const generation=++gridGeneration,data=await get('analysis',{analysis_id:id,...reference});
      if(!alive()||generation!==gridGeneration)return;
      taskId='';analysisId=id;tableId=data.items[0]?.table_id??null;
      gridData={table:tableId?{table_id:tableId,name:data.items[0].title}:null,analyses:data};selected=null;
      const backParams = new URLSearchParams({project,structure_task:returnTask,...(objectId?{structure_object:objectId}:{})});
      const back = returnTask?`<p class="detail-info"><a href="/?${esc(backParams)}#structure">← Вернуться к сверке</a></p>`:'';
      $('[data-cell]').innerHTML='';$('[data-grid]').innerHTML=back+analysesHTML(gridData,!reference.revision);
    }
    async function loadGrid(anchorRow=null){
      taskId='';analysisId='';
      const generation=++gridGeneration,data=await get('table',{table_id:tableId,offset:rowOffset,column_offset:colOffset});
      if(!alive()||generation!==gridGeneration)return;
      gridData=data;selected=null;$('[data-cell]').innerHTML='';
      const card=data.table,source=card.source;
      const original=card.unit_kind==='pdf_page'?`<a href="/api/pdf?${new URLSearchParams({project_id:project,doc_id:source.doc_id,sha256:source.sha256})}" target="_blank" rel="noopener">Открыть исходный PDF ↗</a>`:'';
      $('[data-grid]').innerHTML=`<div class="structure-title"><h3>${esc(card.name)} · ${esc(card.unit_name)}</h3><p>${esc(source.relative_path)}</p><small>SHA-256 <code>${esc(source.sha256)}</code></small>${original}<p class="${data.current_registered_version?'':'structure-warning'}">${data.current_registered_version?'Источник совпадает с сохранённой версией':'Источник изменён или недоступен: требуется новый снимок'}</p><p>Тип: ${esc(card.profile_candidate.types.join(', ')||'не определён')} — предположение по заголовкам. Объединения не дублируют количество, формулы не пересчитаны.</p></div>${data.analyses?.items?.length?analysesHTML(data):''}<div class="structure-grid"><table><tbody>${data.rows.map(row=>`<tr>${row.map(c=>`<td><button class="structure-cell-button" data-cell-id="${esc(c.cell_id)}"><small>${esc(c.locator.cell||`${c.row}:${c.column}`)} · ${esc(states[c.state]||c.state)}</small><span>${c.text===null?'∅':esc(c.text===''?'(пусто)':c.text)}</span>${c.formula?'<small>ƒ · сохранённый результат отдельно</small>':''}${Object.keys(c.readings).length?'<small>Есть чтение</small>':''}</button></td>`).join('')}</tr>`).join('')}</tbody></table></div><div class="structure-pages"><button data-row="prev" ${rowOffset?'':'disabled'}>← Строки</button><span>${card.row_count?rowOffset+1:0}–${Math.min(rowOffset+40,card.row_count)} / ${card.row_count}</span><button data-row="next" ${data.next_offset===null?'disabled':''}>Строки →</button><button data-col="prev" ${colOffset?'':'disabled'}>← Столбцы</button><span>${card.column_count?colOffset+1:0}–${Math.min(colOffset+20,card.column_count)} / ${card.column_count}</span><button data-col="next" ${data.next_column_offset===null?'disabled':''}>Столбцы →</button></div>${data.analyses?.items?.length?'':analysesHTML(data)}`;
      if (anchorRow!==null) {
        const row = $('[data-grid]').querySelectorAll('.structure-grid tr')[anchorRow-rowOffset-1];
        if (row) {
          row.classList.add('structure-anchor-row');
          row.scrollIntoView({block:'nearest'});
        }
      }
    }
    const checkLabels={match:'Совпало',discrepancy:'Расхождение',question:'Вопрос',unchecked:'Не проверено'};
    function checksHTML(a){
      const checks=Array.isArray(a.data?.checks)?a.data.checks.filter(c=>c&&Object.hasOwn(checkLabels,c.status)&&typeof c.title==='string'):[];
      if(!checks.length)return '';
      return `<div class="structure-checks"><p>Результаты по классификации автора разбора.${a.current_sources?'':' Источники изменены: результаты требуют повторной проверки.'}</p><label>Показать<select data-check-filter><option value="">Все результаты</option>${Object.entries(checkLabels).map(([s,label])=>`<option value="${s}">${label}</option>`).join('')}</select></label><ul>${checks.map(c=>`<li data-check-status="${esc(c.status)}"><strong>${esc(checkLabels[c.status])} · ${esc(c.title)}</strong>${typeof c.detail==='string'&&c.detail!==a.summary?`<p>${esc(c.detail)}</p>`:''}</li>`).join('')}</ul></div>`;
    }
    function sourceLinks(a){
      return (a.dependencies||[]).filter(d=>!d.table_id&&d.source?.extension==='.pdf').map(d=>`<a href="/api/pdf?${new URLSearchParams({project_id:project,doc_id:d.source.doc_id,sha256:d.source.sha256})}#page=${d.source.page_number||1}" target="_blank" rel="noopener">${esc(d.source.relative_path)}${d.source.page_number?' · PDF '+d.source.page_number:''} ↗</a>`).join('<br>');
    }
    function analysesHTML(data,editable=true){
      const items=data.analyses?.items||[],existing=items.find(a=>a.reader==='human'&&a.table_id===(data.table?.table_id??null))||items.find(a=>a.table_id===(data.table?.table_id??null));
      return `<section class="structure-analyses"><h3>Разбор и вопросы</h3><p>Пояснения модели и человека сохраняются отдельно от исходных ячеек. Инженерное принятие не выполняется.</p>${items.map(a=>`<article><h4>${esc(a.title)}</h4><small>${a.reader==='model'?'Модель':'Человек'} · версия ${a.revision} · ${a.current_sources?'источники совпадают':'источники изменены'}</small><p class="structure-analysis-summary">${esc(a.summary)}</p>${checksHTML(a)}${sourceLinks(a)}${a.related_tables.map(l=>`<button type="button" data-table="${esc(l.table_id)}">${esc(l.relation)} →</button>`).join(' ')}<details><summary>Структура, связи и основания разбора</summary><pre>${esc(JSON.stringify(a,null,2))}</pre></details></article>`).join('')||'<p>Разбора пока нет. Его может добавить человек или модель через MCP.</p>'}${data.analyses?.next_offset!==null&&data.analyses?.next_offset!==undefined?'<p>Есть другие разборы: доступны через MCP get_project_structure(kind=analyses).</p>':''}${editable?`<details><summary>Добавить или уточнить свой разбор</summary><form data-analysis><label>ID разбора<input name="analysis_id" required value="${esc(existing?.analysis_id||'note-'+(data.table?.table_id||'sources').slice(0,20))}"></label><label>Название<input name="title" required value="${esc(existing?.title||'Разбор '+(data.table?.name||'источников'))}"></label><label>Пояснение и вопросы<textarea name="summary" required>${esc(existing?.summary||'')}</textarea></label><label>Сохранённая структура / сопоставления (JSON)<textarea name="data">${esc(JSON.stringify(existing?.data||{},null,2))}</textarea></label><label>Причина исправления<textarea name="reason"></textarea></label><button type="submit">Сохранить мой разбор</button></form></details>`:''}</section>`;
    }
    function inspect(id){
      selected=gridData.rows.flat().find(c=>c.cell_id===id);if(!selected)return;
      const c=selected,human=c.readings.human;
      const calc=gridData.table.unit_kind==='excel_sheet'&&(c.state==='formula'||c.value_type==='n')?`<form data-calculation><h4>Проверить арифметику</h4><p>Числа, ссылки на этот лист и + − × ÷. Единицы и смысл выражения проверяются отдельно.</p><label>Выражение<input name="expression" value="${esc(c.locator.cell||'')}"></label><button type="submit">Пересчитать с основаниями</button><div data-calculation-output role="status"></div></form>`:'';
      $('[data-cell]').innerHTML=`<h3>Ячейка ${esc(c.locator.cell||`${c.row}:${c.column}`)}</h3><p>Текст и свойства можно выделить и скопировать. Совпадение чтений не утверждает инженерное значение.</p><label>Буквальное значение<textarea readonly>${esc(c.text??'')}</textarea></label><details><summary>Адрес, объединения, формула и свойства</summary><pre>${esc(JSON.stringify(c,null,2))}</pre></details>${Object.values(c.readings).map(r=>`<p><strong>${r.reader==='human'?'Человек':'Модель'} · ${esc(comparisons[r.comparison]||r.comparison)}</strong><br>${esc(r.observed_text??'∅')} · ${esc(({visual_original:"Просмотр оригинала",native_source:"Непосредственно из файла",cached_extraction:"Из сохранённого извлечения"})[r.method]||"Способ не уточнён")} · версия ${r.revision}<br>${esc(r.reason)}</p>`).join('')}${calc}<form data-review><h4>Ваше чтение</h4><label>Значение<textarea name="observed_text">${esc(human?.observed_text??c.text??'')}</textarea></label><label>Состояние<select name="state">${Object.entries(states).map(([id,label])=>`<option value="${id}" ${(human?.state||c.state)===id?'selected':''}>${label}</option>`).join('')}</select></label><label>Откуда прочитано<select name="method"><option value="cached_extraction">Из этой таблицы — не независимое чтение</option><option value="visual_original">Просмотр оригинала</option><option value="native_source">Непосредственно из исходного файла</option></select></label><label>Вопрос или причина исправления<textarea name="reason"></textarea></label><button type="submit">Сохранить чтение в базу проекта</button><span data-review-status role="status"></span></form>`;
    }
    $('[data-catalog]').onclick=e=>{const task=e.target.closest('[data-task-id]');if(task){loadTask(task.dataset.taskId).catch(error);return;}const note=e.target.closest('[data-analysis-id]');if(note){loadAnalysis(note.dataset.analysisId).catch(error);return;}const b=e.target.closest('[data-table]');if(!b)return;tableId=b.dataset.table;rowOffset=colOffset=0;loadGrid().catch(error);};
    $('[data-grid]').onchange=e=>{if(!e.target.matches('[data-check-filter]'))return;const filter=e.target.value;e.target.closest('.structure-checks').querySelectorAll('[data-check-status]').forEach(row=>{row.hidden=!!filter&&row.dataset.checkStatus!==filter;});};
    $('[data-grid]').onclick=e=>{const taskPage=e.target.closest('[data-task-page]');if(taskPage){loadTask(taskId,Math.max(0,taskOffset+(taskPage.dataset.taskPage==='next'?40:-40))).catch(error);return;}const note=e.target.closest('[data-analysis-id]');if(note){const reference=note.dataset.analysisRevision?{revision:note.dataset.analysisRevision,reader:note.dataset.analysisReader}:{};loadAnalysis(note.dataset.analysisId,reference).catch(error);return;}const related=e.target.closest('[data-table]');if(related){tableId=related.dataset.table;const anchor=Number(related.dataset.tableRow||1);rowOffset=Math.floor((anchor-1)/40)*40;colOffset=0;loadGrid(anchor).catch(error);return;}const c=e.target.closest('[data-cell-id]');if(c){inspect(c.dataset.cellId);return;}const row=e.target.closest('[data-row]'),col=e.target.closest('[data-col]');if(row){rowOffset=Math.max(0,rowOffset+(row.dataset.row==='next'?40:-40));loadGrid().catch(error);}if(col){colOffset=Math.max(0,colOffset+(col.dataset.col==='next'?20:-20));loadGrid().catch(error);}};
    $('[data-grid]').onsubmit=async e=>{const conclusion=e.target.closest('[data-conclusion]');if(conclusion){e.preventDefault();return saveConclusion(conclusion);}const taskForm=e.target.closest('[data-task-update]');if(taskForm){e.preventDefault();return saveTaskForm(taskForm);}const form=e.target.closest('[data-analysis]');if(!form)return;e.preventDefault();const savedTable=tableId,savedAnalysis=analysisId,values=new FormData(form),id=values.get('analysis_id'),all=gridData.analyses?.items||[],human=all.find(a=>a.analysis_id===id&&a.reader==='human'),base=human||all.find(a=>a.analysis_id===id),button=form.querySelector('button');button.disabled=true;try{await post('analysis',{analysis_id:id,table_id:savedTable,title:values.get('title'),summary:values.get('summary'),data:JSON.parse(values.get('data')),reader:'human',expected_revision:human?.revision||0,reason:values.get('reason'),related_tables:base?.related_tables||[],evidence_cells:base?.evidence_cells||[],related_sources:base?.related_sources||[],request_id:crypto.randomUUID()});if(alive()&&tableId===savedTable&&analysisId===savedAnalysis){if(savedAnalysis)await loadAnalysis(id);else await loadGrid();}}catch(e){error(e);}finally{if(button.isConnected)button.disabled=false;}};
    $('[data-cell]').onsubmit=async e=>{e.preventDefault();if(!selected)return;
      const calculator=e.target.closest('[data-calculation]');if(calculator){const savedCell=selected.cell_id,savedTable=tableId,button=calculator.querySelector('button'),output=calculator.querySelector('[data-calculation-output]');button.disabled=true;output.textContent='Пересчитываем исходные ячейки…';try{const data=await get('calculate',{table_id:savedTable,expression:new FormData(calculator).get('expression')});if(alive()&&tableId===savedTable&&selected?.cell_id===savedCell&&output.isConnected)output.innerHTML='<strong>Результат: '+esc(data.result?.value??'Не рассчитан')+'</strong><details><summary>Расчёт и основания</summary><pre>'+esc(JSON.stringify(data,null,2))+'</pre></details>';}catch(e){if(output.isConnected)UvyazkaLanguage.showError(output,e);}finally{if(button.isConnected)button.disabled=false;}return;}
      const f=e.target,c=selected,values=new FormData(f),state=values.get('state'),button=f.querySelector('button');button.disabled=true;try{await post('review',{cell_id:c.cell_id,reader:'human',observed_text:['absent','merged_continuation'].includes(state)?null:values.get('observed_text'),state,method:values.get('method'),reason:values.get('reason'),expected_revision:c.readings.human?.revision||0,request_id:crypto.randomUUID()});if(!alive())return;await loadGrid();inspect(c.cell_id);$('[data-review-status]').textContent='Сохранено';}catch(e){error(e);}finally{if(button.isConnected)button.disabled=false;}};
    $('[data-more]').onclick=()=>{catalogOffset=catalogNext;catalog(true).catch(error);};
    $('[data-kind]').onchange=e=>{kind=e.target.value;catalogOffset=0;catalog().catch(error);};
    let debounce;
    $('[data-query]').oninput=e=>{query=e.target.value;catalogOffset=0;catalogGeneration++;clearTimeout(debounce);debounce=setTimeout(()=>{if(alive())catalog().catch(error);},250);};
    $('[data-pause]').onclick=()=>{stop=true;$('[data-pause]').disabled=true;};
    async function runBuild(retry=false){
      if(busy)return;busy=true;stop=false;$('[data-retry]').disabled=true;const started=Date.now();const progressTimer=setInterval(()=>{if(!alive()){clearInterval(progressTimer);return;}$('[data-progress]').textContent=`Обрабатывается порция листов и таблиц · ${Math.floor((Date.now()-started)/1000)} с. Результат сохранится после порции.`;},1000);$('[data-build]').disabled=true;$('[data-pause]').hidden=false;$('[data-pause]').disabled=false;$('[data-error]').textContent='';
      try{do{const result=await post('build',retry?{retry_failed:true,document_limit:10}:{});retry=false;if(!alive())return;coverage(result.coverage);if(!result.coverage.pending_documents)break;if(!result.processed.length)throw Error('Нет прогресса. Проверьте состав и журнал.');}while(!stop&&alive());if(alive()){catalogOffset=0;await catalog();}}
      catch(e){error(e);}finally{busy=false;clearInterval(progressTimer);if(alive()){$('[data-progress]').textContent=stop?'Остановлено между порциями. Сохранённые результаты доступны.':'Обработка порций завершена. Ограничения указаны в покрытии.';$('[data-retry]').disabled=false;$('[data-build]').disabled=false;$('[data-pause]').hidden=true;}}
    };
    $('[data-build]').onclick=()=>runBuild(false);$('[data-retry]').onclick=()=>runBuild(true);
    try{const initial=params.get('structure_table');if((objectId||params.get('structure_task'))&&params.get('project')===project){kind='tasks';$('[data-kind]').value=kind;if(objectId)$('[data-grid]').innerHTML=`<p><a href="${esc(objectLink(objectId))}">← Карточка объекта</a></p><p>Выберите сверку из списка.</p>`;}await catalog();if(alive()&&params.get('project')===project){if(params.get('structure_task'))await loadTask(params.get('structure_task'));else if(params.get('structure_analysis'))await loadAnalysis(params.get('structure_analysis'));else if(initial){tableId=initial;await loadGrid();}}}catch(e){error(e);}
  }
  return {mount};
})();
