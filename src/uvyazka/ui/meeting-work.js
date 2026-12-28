(() => {
  const statuses = {open:'В работе', waiting:'Ждём ответ', review:'На проверке', paused:'На паузе', agreed:'Согласовано', done:'Выполнено'};
  const groups = {open:'Открытые', overdue:'Просрочено', undated:'Без срока', unowned:'Без ответственного', agenda:'К совещанию', proposals:'На подтверждение', closed:'Закрытые'};
  const fields = {name:'Поручение', topic:'Тема', owner:'Ответственный', due:'Срок', status:'Статус', next_action:'Следующее действие', agenda:'К совещанию'};
  const closed = task => ['agreed', 'done'].includes(task.status);
  const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[char]);
  const display = (key, value) => (key === 'status' ? statuses[value] : key === 'agenda' ? (value ? 'Да' : 'Нет') : value) || '—';
  const localDate = date => `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`;

  async function mount(target, project) {
    const root = document.createElement('section');
    root.className = 'meeting-work';
    target.replaceChildren(root);
    root.innerHTML = `<div class="meeting-command"><div class="meeting-links"></div><div class="meeting-controls">
      <button type="button" data-action="new">Новое дело</button><button type="button" data-action="material" class="meeting-primary">Добавить материал</button>
      </div></div><div role="status" class="meeting-feedback"></div><div class="meeting-jobs"></div>
      <div class="meeting-board"><nav class="meeting-filters" aria-label="Отбор поручений"></nav>
      <div class="meeting-query"><label>Поиск <input type="search" placeholder="Поручение или тема"></label>
      <label>Ответственный <select aria-label="Ответственный"></select></label></div>
      <div class="meeting-rows"><p class="meeting-empty">Загружаем дела…</p></div></div>
      <dialog class="meeting-dialog" aria-labelledby="meeting-dialog-title"></dialog>`;
    const find = selector => root.querySelector(selector);
    const dialog = find('dialog');
    const filters = find('.meeting-filters');
    const search = find('input[type="search"]');
    const owner = find('.meeting-query select');
    const day = new Date(), today = localDate(day);
    day.setDate(day.getDate() + 7);
    const agendaLimit = localDate(day);
    let active = 'open', snapshot, runtime, timer, handoff, pendingImport;

    function path(route, params = {}) {
      return route + '?' + new URLSearchParams({project_id:project, ...params});
    }
    async function request(url, options) {
      const response = await fetch(url, options);
      const data = await response.json();
      if (!response.ok) throw Error(data.error || 'Операцию не удалось завершить.');
      return data;
    }
    function write(action, data) {
      return request(path('/api/meetings/' + action), {method:'POST', headers:{'Content-Type':'application/json','X-Uvyazka-Token':runtime.write_token}, body:JSON.stringify(data)});
    }
    const registerUrl = (register, record) => '/?' + new URLSearchParams({project, register, ...(record ? {record} : {})}) + '#registers';
    function sourceLinks(anchor) {
      if (!anchor) return '';
      if (anchor.communications) return anchor.items.map(sourceLinks).join('<br>');
      const locator = anchor.locator;
      const label = locator.sheet ? `${locator.sheet}, строка ${locator.row}` : locator.pdf_page ? `Страница ${locator.pdf_page}` : `Фрагмент ${anchor.block}`;
      const payload = {doc_id:anchor.doc_id, sha256:anchor.sha256, parser_revision:anchor.parser, page_number:anchor.block};
      return `<button type="button" class="meeting-link" data-source="${escape(JSON.stringify(payload))}">${escape(label)}</button>
        <a href="${escape(registerUrl(anchor.register||'protocols', anchor.record||anchor.protocol_id))}">${escape(anchor.channel||'Карточка протокола')} ${escape(locator.start||'')}</a>`;
    }
    function matchingTasks(tasks, selection) {
      if (selection === 'closed') return tasks.filter(closed);
      const open = tasks.filter(task => !closed(task));
      if (selection === 'undated') return open.filter(task => !task.due);
      if (selection === 'unowned') return open.filter(task => !task.owner?.trim());
      if (selection === 'overdue') return open.filter(task => task.status !== 'paused' && task.due && task.due < today);
      if (selection === 'agenda') return open.filter(task => task.agenda || task.status === 'waiting' ||
        (task.status !== 'paused' && task.due && task.due <= agendaLimit));
      return open;
    }
    function taskRow(task) {
      const overdue = task.due && task.due < today && !closed(task) && task.status !== 'paused';
      return `<article class="meeting-row"><div class="meeting-subject">
        <button type="button" class="meeting-title" data-edit="${escape(task.id)}">${escape(task.name)}</button>
        ${task.topic ? `<small>${escape(task.topic)}</small>` : ''}
        ${task.next_action ? `<p>${escape(task.next_action)}</p>` : ''}</div>
        <div class="meeting-owner">${escape(task.owner || 'Без ответственного')}</div>
        <div class="meeting-due ${overdue ? 'meeting-late' : ''}">${escape(task.due || 'Без срока')}${overdue ? '<small>Просрочено</small>' : ''}</div>
        <div class="meeting-state"><span>${escape(statuses[task.status])}</span>
        <button type="button" class="meeting-link" data-history="${escape(task.id)}">История</button>
        <a class="meeting-link" href="/?${escape(new URLSearchParams({project,register:'meeting-actions',record:task.id}))}#registers">Связи</a></div></article>`;
    }
    function proposedRow(proposal) {
      const {after, before, source, id} = proposal;
      const changes = ['status','owner','due','topic','agenda'].filter(key => before && before[key] !== after[key]);
      const summary = before ? changes.map(key => `${fields[key]}: ${display(key,before[key])} → ${display(key,after[key])}`).join(' · ') :
        [after.owner || 'Без ответственного', after.due || 'Без срока', statuses[after.status]].join(' · ');
      return `<article class="meeting-proposal"><div class="meeting-subject"><small>${before ? 'Изменение' : 'Новое поручение'}${after.topic ? ' · ' + escape(after.topic) : ''}</small>
        <h2>${escape(after.name)}</h2>${summary ? `<p>${escape(summary)}</p>` : ''}
        ${after.next_action ? `<p>${escape(after.next_action)}</p>` : ''}
        ${proposal.proposed_by ? `<small>${escape(proposal.proposed_by)}</small>` : ''}
        ${proposal.reason ? `<p class="meeting-reason">${escape(proposal.reason)}</p>` : ''}
        <div class="meeting-source">${sourceLinks(source)}</div></div><div class="meeting-decisions">
        <button type="button" data-accept="${id}" class="meeting-primary">Подтвердить</button>
        <button type="button" data-amend="${id}">Уточнить</button>
        <button type="button" class="meeting-link" data-dismiss="${id}">Отклонить</button></div></article>`;
    }
    const availableRegisters = new Set();
    fetch('/api/project-registers/list?' + new URLSearchParams({project_id:project}))
      .then(r=>r.ok?r.json():null).then(data=>{
        for(const entry of data?.registers || []) availableRegisters.add(entry.id);
        if(snapshot && root.isConnected) paint();
      }).catch(()=>{});
    function paint() {
      if (!snapshot) return;
      const {tasks, proposals, protocol_count:count, imports} = snapshot;
      find('.meeting-links').innerHTML = `<a href="${escape(registerUrl('protocols'))}">Протоколы · ${count}</a>${tasks.length ? ` <a href="${escape(registerUrl('meeting-actions'))}">Реестр дел</a>` : ''}`;
      if(availableRegisters.has('meeting-log')) find('.meeting-links').insertAdjacentHTML('afterbegin','<a href="#calendar">Календарь</a>');
      for(const [id,title] of [['vks-materials','Записи ВКС'],['meeting-weekly-schedule','График и ссылки'],['meeting-log','Совещания по датам'],['minutes-items','Пункты протоколов']]){
        if (availableRegisters.has(id)) find('.meeting-links').insertAdjacentHTML('beforeend', ` <a href="${escape(registerUrl(id))}">${title}</a>`);
      }
      filters.innerHTML = Object.entries(groups).map(([key,label]) => {
        const total = key === 'proposals' ? proposals.length : matchingTasks(tasks,key).length;
        return `<button type="button" data-filter="${key}" aria-pressed="${active === key}">${label} <span>${total}</span></button>`;
      }).join('');
      const selectedOwner = owner.value;
      const names = [...new Set([...tasks.map(task => task.owner), ...proposals.map(proposal => proposal.after.owner)].filter(Boolean))].sort((a,b) => a.localeCompare(b,'ru'));
      owner.innerHTML = '<option value="">Все</option><option value="unassigned">Без ответственного</option>' +
        names.map(name => `<option value="owner:${escape(name)}">${escape(name)}</option>`).join('');
      owner.value = [...owner.options].some(option => option.value === selectedOwner) ? selectedOwner : '';
      const words = search.value.toLowerCase().trim().split(/\s+/);
      const visible = task => (!owner.value || owner.value === (task.owner ? 'owner:' + task.owner : 'unassigned')) &&
        words.every(word => [task.name,task.topic,task.next_action].join(' ').toLowerCase().includes(word));
      const html = active === 'proposals' ? proposals.filter(proposal => visible(proposal.after)).map(proposedRow) :
        matchingTasks(tasks,active).filter(visible).sort((a,b) => (a.due || '9999').localeCompare(b.due || '9999')).map(taskRow);
      find('.meeting-rows').innerHTML = html.join('') || `<p class="meeting-empty">${proposals.length && active === 'open' && !tasks.length ?
        'Подтвердите предложения, чтобы добавить первые поручения.' : search.value || owner.value ? 'По этому отбору дел нет.' :
        active === 'open' ? 'Пока нет открытых поручений. Добавьте протокол или создайте дело.' : 'В этом списке пока ничего нет.'}</p>`;
      find('.meeting-jobs').innerHTML = imports.filter(job => job.state !== 'ready').map(job =>
        `<div class="meeting-job"><span><strong>${escape(job.name)}</strong> · ${job.state === 'failed' ? escape(job.error) : job.state === 'queued' ? 'В очереди' : 'Распознаётся'}</span>
        <button type="button" data-retry="${job.id}">${job.state === 'failed' ? 'Повторить' : 'Продолжить'}</button></div>`).join('');
    }
    async function refresh() {
      clearTimeout(timer);
      const data = await request(path('/api/meetings/work'));
      if (!root.isConnected) return;
      const completed = data.imports.find(job => job.state === 'ready' && (job.id === pendingImport ||
        snapshot?.imports.some(previous => previous.id === job.id && previous.state !== 'ready')));
      if (!snapshot && !data.tasks.length && data.proposals.length) active = 'proposals';
      snapshot = data;
      paint();
      if (completed) {
        if (completed.id === pendingImport) pendingImport = null;
        offerHandoff(completed.result, 'Расшифровка добавлена в реестр «Протоколы».');
      }
      if (data.imports.some(job => ['queued','running'].includes(job.state))) timer = setTimeout(() => refresh().catch(error => feedback(error.message, true)), 3500);
    }
    function feedback(message, error = false) {
      const box = find('.meeting-feedback');
      box.textContent = message;
      box.classList.toggle('meeting-error', error);
    }
    function offerHandoff(result, message) {
      feedback(message);
      if (!result?.doc_id || result.index_status !== 'text_indexed') return;
      handoff = `Разбери материал совещания в Увязке. Проект ${project}, запись реестра «Протоколы» ${result.id}, документ ${result.doc_id}, SHA-256 ${result.sha256}. Прочитай источник, сверяй поручения с list_meeting_work. Через propose_meeting_action сохрани только новые поручения или изменения текущих дел. Укажи точный блок и не дополняй отсутствующие сроки или ответственных догадками. Предложения оставь на подтверждение.`;
      const link = document.createElement('a');
      link.href = registerUrl('protocols',result.id);
      link.textContent = 'Открыть в реестре';
      link.className = 'meeting-inline-link';
      const copy = document.createElement('button');
      copy.type = 'button';
      copy.className = 'meeting-link';
      copy.dataset.action = 'handoff';
      copy.textContent = 'Скопировать задание для ИИ';
      find('.meeting-feedback').append(link, copy);
    }
    function openDialog(title, body) {
      dialog.innerHTML = `<header><h2 id="meeting-dialog-title">${escape(title)}</h2><button type="button" class="meeting-link" data-close>Закрыть</button></header>${body}`;
      if (!dialog.open) dialog.showModal();
    }
    function formHandler(form, run) {
      form.addEventListener('submit', async event => {
        event.preventDefault();
        const button = form.querySelector('button[type="submit"]');
        const error = form.querySelector('[role="alert"]');
        button.disabled = true;
        error.textContent = '';
        try { await run(new FormData(form)); }
        catch (cause) { error.textContent = cause.message; }
        finally { button.disabled = false; }
      });
    }
    function taskForm(task = {}, proposal) {
      openDialog(proposal ? 'Уточнить предложение' : task.id ? 'Изменить дело' : 'Новое дело', `<form class="meeting-form">
        <label>Поручение<input name="name" required maxlength="300" value="${escape(task.name)}"></label>
        <label>Следующее действие<textarea name="next_action" maxlength="4000" rows="3">${escape(task.next_action)}</textarea></label>
        <div class="meeting-grid"><label>Ответственный<input name="owner" maxlength="300" value="${escape(task.owner)}"></label>
        <label>Срок<input type="date" name="due" value="${escape(task.due)}"></label>
        <label>Тема<input name="topic" maxlength="300" value="${escape(task.topic)}"></label>
        <label>Статус<select name="status">${Object.entries(statuses).map(([key,label]) => `<option value="${key}" ${key === task.status ? 'selected' : ''}>${label}</option>`).join('')}</select></label></div>
        <label class="meeting-check"><input name="agenda" type="checkbox" ${task.agenda ? 'checked' : ''}> Вынести на совещание</label>
        ${proposal ? '' : '<label>Основание или подтверждение<input maxlength="2000" name="reason"></label>'}
        <p role="alert" class="meeting-error"></p><button type="submit" class="meeting-primary">${proposal ? 'Подтвердить с уточнением' : 'Сохранить дело'}</button></form>`);
      formHandler(dialog.querySelector('form'), async data => {
        const values = Object.fromEntries(data);
        const reason = values.reason || '';
        delete values.reason;
        values.agenda = data.has('agenda');
        if (proposal) await write('decide',{proposal_id:proposal.id, decision:'accepted', task:values});
        else {
          const draft = await write('propose',{task:values, reason, task_id:task.id || null, task_version:task.version || null});
          await write('decide',{proposal_id:draft.id, decision:'accepted'});
        }
        dialog.close();
        active = closed(values) ? 'closed' : 'open';
        feedback('Поручение сохранено.');
        await refresh();
      });
    }
    function describeImport(result) {
      if (result.job_id) return result.state === 'ready' ? 'Расшифровка уже в реестре.' : 'Запись принята. Расшифровка появится в реестре.';
      if (result.index_status !== 'text_indexed') return 'Материал в реестре. Текст пока не прочитан.';
      const {proposed, skipped, partial} = result.suggestions;
      return (result.reused ? 'Материал уже в реестре.' : 'Материал добавлен в «Протоколы».') +
        (proposed ? ` На подтверждение добавлено: ${proposed}.` : ' Поручения можно предложить через ИИ-клиент или занести вручную.') +
        (skipped || partial ? ' Часть строк требует отдельной сверки.' : '');
    }
    function materialForm() {
      openDialog('Добавить материал совещания', `<form class="meeting-form">
        <div class="meeting-grid"><label>Тема<input maxlength="250" name="topic"></label><label>Дата встречи<input type="date" name="meeting_date"></label></div>
        <label>Вид материала<select name="kind"><option>Протокол</option><option>Расшифровка</option><option>Телемост</option><option>Teams</option></select></label>
        <label>Файл<input type="file" name="file" accept=".srt,.vtt,.pdf,.docx,.xlsx,.xlsm,.xls,.csv,.tsv,.txt,.md${runtime.audio_available ? ',audio/*,video/*,.webm,.m4a' : ''}"></label>
        <p>Для Телемоста выберите «Субтитры.srt» из архива, для Teams — VTT. Укажите источник выше. Реплики появятся в поиске раздела «Требования и решения».</p>
        <details><summary>Встреча из архива Телемоста в проекте</summary>
          <label>Номер встречи вместо файла<input name="meeting_id" placeholder="ГГГГММДД-ЧЧММСС-000000"></label>
          <p>Нужна папка встречи в telemost-mcp/Архив. Дату встречи укажите отдельно.</p></details>
        <p class="meeting-reason">${runtime.audio_available ? 'Запись расшифруется локально через GigaAM.' : 'Для записи нужен GigaAM и FFmpeg. Можно добавить готовую TXT-расшифровку.'}</p>
        <details><summary>Выбрать файл из документов проекта</summary><label>Поиск по имени файла<input type="search" name="document_query"></label>
        <button type="button" data-find-document>Найти документ</button><label>Документ<select name="doc_id"><option value="">Выберите файл</option></select></label></details>
        <p role="alert" class="meeting-error"></p><button type="submit" class="meeting-primary">Добавить в протоколы</button></form>`);
      const form = dialog.querySelector('form');
      let docs = [];
      form.querySelector('[data-find-document]').addEventListener('click', async () => {
        try {
          const data = await request(path('/api/documents',{q:form.elements.document_query.value}));
          docs = data.documents.filter(doc => doc.sha256 && ['.srt','.vtt','.pdf','.docx','.xlsx','.xlsm','.xls','.csv','.tsv','.txt','.md'].includes(doc.extension));
          form.elements.doc_id.innerHTML = '<option value="">' + (docs.length ? 'Выберите файл' : 'Подходящих файлов нет') + '</option>' +
            docs.map(doc => `<option value="${escape(doc.doc_id)}">${escape(doc.relative_path)}</option>`).join('');
        } catch (error) { form.querySelector('[role="alert"]').textContent = error.message; }
      });
      formHandler(form, async data => {
        const file = data.get('file'), selected = docs.find(doc => doc.doc_id === data.get('doc_id'));
        const values = {topic:data.get('topic'), meeting_date:data.get('meeting_date'), kind:data.get('kind')};
        const meeting_id=data.get('meeting_id').trim();
        if ([file?.name,selected,meeting_id].filter(Boolean).length!==1) throw Error('Выберите один файл или укажите номер встречи Телемоста.');
        const result = meeting_id ? await write('telemost',{meeting_id,topic:values.topic,meeting_date:values.meeting_date}) :
          file?.name ? await request(path('/api/meetings/upload',{filename:file.name, topic:values.topic, date:values.meeting_date, kind:values.kind}),
          {method:'POST', headers:{'Content-Type':'application/octet-stream','X-Uvyazka-Token':runtime.write_token}, body:file}) :
          await write('register',{...values, doc_id:selected.doc_id, sha256:selected.sha256});
        dialog.close();
        if (result.job_id) pendingImport = result.job_id;
        if (result.suggestions?.proposed) active = 'proposals';
        offerHandoff(result, describeImport(result));
        await refresh();
      });
    }
    async function history(taskId) {
      const task = snapshot.tasks.find(item => item.id === taskId);
      const result = await request(path('/api/meetings/history',{task_id:taskId}));
      openDialog(task.name, `<div class="meeting-history">${result.items.map(entry => {
        const changed = Object.keys(fields).filter(key => entry.before && entry.before[key] !== entry.after[key]);
        return `<article><small>${escape(entry.decided_at.slice(0,10))}</small><p>${changed.map(key => `${fields[key]}: ${escape(display(key,entry.before[key]))} → ${escape(display(key,entry.after[key]))}`).join('<br>') || 'Поручение добавлено'}</p>
          ${entry.decided_by ? `<strong>${escape(entry.decided_by)}</strong>` : ''}
          ${entry.proposed_by && entry.proposed_by!==entry.decided_by ? `<p>Предложил(а) ${escape(entry.proposed_by)}</p>` : ''}
          ${entry.reason ? `<p>${escape(entry.reason)}</p>` : ''}<div class="meeting-source">${sourceLinks(entry.source)}</div></article>`;
      }).join('') || '<p>История пока пуста.</p>'}</div>`);
    }
    root.addEventListener('click', async event => {
      const button = event.target.closest('button');
      if (!button) return;
      const data = button.dataset;
      if (data.close !== undefined) return dialog.close();
      if (button.hasAttribute('data-source') && dialog.open) return dialog.close();
      if (!runtime || !snapshot) return;
      if (data.filter) {
        active = data.filter;
        paint();
        filters.querySelector(`[data-filter="${active}"]`).focus();
      } else if (data.action === 'new') taskForm();
      else if (data.action === 'material') materialForm();
      else if (data.action === 'handoff') {
        try { await navigator.clipboard.writeText(handoff); button.textContent = 'Задание скопировано'; }
        catch {
          openDialog('Задание для ИИ', '<div class="meeting-form"><label>Скопируйте текст<textarea readonly rows="7"></textarea></label></div>');
          dialog.querySelector('textarea').value = handoff;
          dialog.querySelector('textarea').select();
        }
      }
      else if (data.edit && window.uvTeam?.role==='reader') await history(data.edit);
      else if (data.edit) taskForm(snapshot.tasks.find(item => item.id === data.edit));
      else if (data.amend) {
        const proposal = snapshot.proposals.find(item => item.id === data.amend);
        taskForm(proposal.after, proposal);
      } else if (data.history || data.accept || data.dismiss || data.retry) {
        button.disabled = true;
        try {
          if (data.history) return await history(data.history);
          if (data.retry) await write('retry',{job_id:data.retry});
          else await write('decide',{proposal_id:data.accept || data.dismiss, decision:data.accept ? 'accepted' : 'dismissed'});
          if (!data.retry) feedback(data.accept ? 'Поручение подтверждено.' : 'Предложение отклонено.');
          await refresh();
          filters.querySelector(`[data-filter="${active}"]`)?.focus();
        } catch (error) { feedback(error.message,true); }
        finally { button.disabled = false; }
      }
    });
    search.addEventListener('input',paint);
    owner.addEventListener('change',paint);
    try { [runtime] = await Promise.all([request(path('/api/meetings/runtime')), refresh()]); }
    catch (error) { feedback(error.message,true); find('.meeting-rows').textContent = ''; }
    const requested=new URL(location.href).searchParams.get('task');
    const chosen=requested&&snapshot?.tasks?.find(item=>item.id===requested);
    if(chosen){
      active=closed(chosen)?'closed':'open';
      search.value=chosen.name;
      paint();
    }else if(requested)feedback('Поручение не найдено в этом проекте.',true);
    if(window.uvTeam){
      const update=async()=>{
        if(!root.isConnected)return;
        if(!document.hidden&&!dialog.open)try{await refresh()}catch(e){feedback(e.message,true);return}
        setTimeout(update,20000);
      };
      setTimeout(update,20000);
    }
  }
  window.UvyazkaMeetingWork = {mount};
})();

// Calendar shares the project registers and access rules with the rest of the dashboard.
window.UvyazkaCalendar = (() => {
  const esc = s => String(s??'').replace(/[<>&"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const iso = date => date.toISOString().slice(0,10);
  const parse = day => new Date(day+'T12:00:00Z');
  const label = (day,options) => parse(day).toLocaleDateString('ru-RU',{...options,timeZone:'UTC'});
  const joinURL = /^https:\/\/(?:telemost(?:\.360)?\.yandex\.ru\/j\/\d+|(?:[a-z0-9-]+\.)?zoom\.us\/j\/\d+(?:\?pwd=[\w.-]+)?)$/;
  const diskURL = /^https:\/\/disk\.(?:360\.)?yandex\.ru\/[di]\//;
  const external = (url,name) => '<a target="_blank" rel="noopener noreferrer" href="'+esc(url)+'">'+esc(name)+' ↗</a>';
  async function mount(host,project){
    const today=new Date().toLocaleDateString('sv-SE',{timeZone:'Europe/Moscow'});
    const url=new URL(location.href);
    const wanted=url.searchParams.get('day');
    let day=/^\d{4}-\d\d-\d\d$/.test(wanted)&&Number.isFinite(+parse(wanted))?wanted:today;
    let focus=url.searchParams.get('meeting'), generation=0;
    const link=(area,params)=>'/?'+new URLSearchParams({project,...params})+'#'+area;
    const card=(register,record)=>link('registers',{register,...(record?{record}:{})});
    const anchor=(href,name)=>'<a href="'+esc(href)+'">'+esc(name)+'</a>';
    async function get(api,params){
      const res=await fetch('/api/project-registers/'+api+'?'+new URLSearchParams({project_id:project,...params}));
      if(!res.ok)throw Error('Не удалось прочитать реестр. Обновите календарь.');
      return res.json();
    }
    host.textContent='Загружаем календарь совещаний…';
    const registry=await get('list',{});
    const available=new Set(registry.registers.map(r=>r.id));
    if(!available.has('meeting-log')){
      host.textContent='В проекте ещё нет реестра совещаний по датам.';return;
    }
    async function all(register_id){
      const data=[];
      if(!available.has(register_id))return data;
      let offset=0;
      do{
        const page=await get('rows',{register_id,offset,limit:100,group_by:'[]'});
        for(const row of page.rows)data.push({...Object.fromEntries(page.register.fields.map((f,i)=>[f.id,row.cells[i]])),key:row.id});
        offset=page.next_offset;
      }while(offset!=null);
      return data;
    }
    const [events,weekly,media]=await Promise.all(['meeting-log','meeting-weekly-schedule','vks-materials'].map(all));
    if(!host.isConnected)return;
    const files=new Map(media.map(m=>[m.key,m])), byDay=new Map();
    const series=new Map(weekly.map(r=>[r.key,r]));
    const add=e=>{if(!byDay.has(e.date))byDay.set(e.date,[]);byDay.get(e.date).push(e);};
    for(const e of events)if(e.date)add(e);
    const root=document.createElement('section');root.className='mc';
    root.innerHTML='<div class="mc-top"><div><button data-move="-1" aria-label="Предыдущий месяц">‹</button><h2></h2><button data-move="1" aria-label="Следующий месяц">›</button><button data-today>Сегодня</button><input class="mc-date" type="date" aria-label="Перейти к дате" min="1900-01-01" max="9999-12-31"></div><nav>'+
      [['meeting-weekly-schedule','График и ссылки'],['meeting-log','Все встречи'],['vks-materials','Записи ВКС']].filter(([r])=>available.has(r)).map(([r,n])=>anchor(card(r),n)).join('')+
      '</nav></div><div class="mc-main"><div><div class="mc-grid"></div><div class="mc-legend"><span>С протоколом</span><span>Запись или материалы</span><span>По плану</span></div><div class="mc-missing"></div></div><section class="mc-agenda" aria-live="polite"></section></div>';
    host.replaceChildren(root);
    const $=s=>root.querySelector(s), grid=$('.mc-grid'),agenda=$('.mc-agenda');
    const undated=media.filter(m=>!m.date);
    if(undated.length)$('.mc-missing').innerHTML='<details><summary>ВКС без даты · '+undated.length+'</summary>'+undated.map(m=>'<p>'+anchor(card('vks-materials',m.key),m.name)+'</p>').join('')+'</details>';
    function on(d){
      const list=[...(byDay.get(d)||[])];
      // For months beyond the imported occurrences, show the series as a plan only.
      for(const s of weekly){
        if(!s.first_date || d<today || d<s.first_date || parse(d).getUTCDay()!==parse(s.first_date).getUTCDay())continue;
        if(!list.some(e=>e.series===s.key || (e.time===s.time&&e.name===s.name)))
          list.push({key:s.key,series:s.key,date:d,name:s.name,time:s.time,end:s.end,status:'Прогноз по серии',plan:true});
      }
      return list.sort((a,b)=>(a.time||'99').localeCompare(b.time||'99'));
    }
    function kind(e){return e.count?'minutes':e.material||e.recorded?'record':'plan';}
    function updateUrl(){
      const u=new URL(location.href);
      u.searchParams.set('day',day);
      if(focus)u.searchParams.set('meeting',focus);else u.searchParams.delete('meeting');
      history.replaceState(history.state,'',u);
    }
    function paint(){
      $('.mc-date').value=day;
      const first=day.slice(0,7)+'-01',base=parse(first),m=base.getUTCMonth();
      $('h2').textContent=label(day,{month:'long',year:'numeric'}).replace(/\s*г\.$/,'');
      base.setUTCDate(1-(base.getUTCDay()+6)%7);
      let html=['Пн','Вт','Ср','Чт','Пт','Сб','Вс'].map(x=>'<strong>'+x+'</strong>').join('');
      for(let n=0;n<42;n++){
        const d=iso(base), rows=on(d);
        if(n>=28&&n%7===0&&base.getUTCMonth()!==m)break;
        const desc=rows.map(e=>(e.time||'')+' '+e.name).join('\n');
        html+='<button type="button" class="mc-day'+(base.getUTCMonth()!==m?' mc-other':'')+(d===today?' mc-now':'')+'" data-day="'+d+'" aria-pressed="'+(d===day)+'" aria-label="'+esc(d+' · встреч '+rows.length)+'" title="'+esc(desc)+'"><b>'+base.getUTCDate()+'</b>'+
          (rows.length?'<em>'+rows.length+'</em>':'')+'<span>'+rows.slice(0,6).map(e=>'<i class="'+kind(e)+'"></i>').join('')+'</span></button>';
        base.setUTCDate(base.getUTCDate()+1);
      }
      grid.innerHTML=html;
      const rows=on(day);
      if(!rows.some(e=>e.key===focus))focus=rows[0]?.key;
      agenda.innerHTML='<h3>'+esc(label(day,{weekday:'long',day:'numeric',month:'long'}))+' <small>МСК</small></h3>'+
        (rows.length?rows.map((e,i)=>'<button data-entry="'+i+'" class="mc-slot '+kind(e)+'" aria-pressed="'+(focus===e.key)+'"><b>'+esc(e.time||'—')+'</b><span>'+esc(e.name)+'</span></button>').join(''):'<p>На эту дату встреч нет.</p>')+
        '<div class="mc-info"></div>';
      const token=++generation;
      const active=rows.find(e=>e.key===focus);
      if(active)details(active,token).catch(err=>{if(token===generation) $('.mc-info').textContent=err.message;});
    }
    async function details(e,token){
      const s=series.get(e.series),box=$('.mc-info');
      const info=[e.status,e.end?'до '+e.end:'',e.number?'№ '+e.number:'',e.recorded?'Запись с '+e.recorded:''].filter(Boolean);
      const addr=e.conference||(day>=today?s?.conference:'');
      const teams=/^https:\/\/teams\.(?:microsoft\.com|live\.com)\/(?:l\/meetup-join|meet)\/[^\s<>\\]+$/i.test(addr)
      const sessionLink=teams?external(addr,'Teams'):joinURL.test(addr)?external(addr,addr.includes('zoom.us')?'Zoom':'Телемост'):'';
      box.innerHTML='<p class="mc-meta">'+esc(info.join(' · '))+'</p>'+
        (e.basis?'<p class="'+(e.status==='Расхождение дат'?'mc-alert':'')+'">'+esc(e.basis)+'</p>':'')+
        (e.organizer?'<p>Организатор · '+esc(e.organizer)+'</p>':'')+
        (s&&day>=today?'<details class="mc-alert"><summary>'+esc(s.status||'Источник ссылки')+'</summary><p>'+esc(s.source)+'</p></details>':'')+
        '<nav>'+[sessionLink,e.plan?'':anchor(card('meeting-log',e.key),'Карточка встречи'),s?anchor(card('meeting-weekly-schedule',s.key),'Серия'):''].join('')+'</nav><div class="mc-related">Загружаем связи…</div>';
      const related=box.querySelector('.mc-related');
      const data=await get('record',{register_id:e.plan?'meeting-weekly-schedule':'meeting-log',row_id:e.key});
      if(!root.isConnected||token!==generation)return;
      const groups=new Map();
      for(const r of data.related){
        const id=r.register_id;
        if(id==='meeting-weekly-schedule'||id==='meeting-log')continue;
        let section=({team:'Участники и контакты',contacts:'Участники и контакты',organizations:'Организации','meeting-actions':'Задачи','minutes-items':'Вопросы и решения','cor-meeting-actions-pilot':'Вопросы COR',documents:'Документы',correspondence:'Письма','vks-materials':'Записи и материалы ВКС'})[id]||r.register_title;
        if(id==='protocols')section=/Расшифровка|Ключевые моменты|стенограмм/i.test(r.name)?'Расшифровки и разборы':'Протоколы и приложения';
        if(!groups.has(section))groups.set(section,[]);
        const href=['team','contacts','organizations'].includes(id)?link('participants',{pick:r.row_id}):card(id,r.row_id);
        const file=id==='vks-materials'&&files.get(r.row_id);
        groups.get(section).push('<li>'+anchor(href,r.name)+(file&&diskURL.test(file.url)?' · '+external(file.url,'Открыть'):'')+'<small>'+esc(r.basis)+'</small></li>');
      }
      const history=events.filter(x=>x.series&&x.series===e.series&&x.date<day&&(x.count||x.recorded)).sort((a,b)=>b.date.localeCompare(a.date));
      const prev=history[0];
      related.innerHTML=(prev?'<p>'+anchor(link('calendar',{day:prev.date,meeting:prev.key}),'Предыдущая встреча с материалами · '+prev.date.split('-').reverse().join('.'))+'</p>':'')+
        (e.attendees?'<details><summary>Приглашены по Outlook</summary><p>'+esc(e.attendees)+'</p></details>':'')+
        [...groups].map(([title,items])=>'<details'+(items.length<=2?' open':'')+'><summary>'+esc(title)+' · '+items.length+'</summary><ul>'+items.join('')+'</ul></details>').join('')+
        (!groups.size&&!e.attendees?'<p>У встречи пока нет связанных материалов.</p>':'');
    }
    $('.mc-date').addEventListener('change',event=>{
      const input=event.target;
      if(input.value&&input.validity.valid){day=input.value;paint();updateUrl();}
    });
    root.addEventListener('click',event=>{
      const btn=event.target.closest('button');
      if(!btn)return;
      const q=btn.dataset;
      if(q.move){
        const dt=parse(day.slice(0,7)+'-01');dt.setUTCMonth(dt.getUTCMonth()+Number(q.move));day=iso(dt);
      }else if(q.today!=null)day=today;
      else if(q.day)day=q.day;
      else if(q.entry!=null)focus=on(day)[Number(q.entry)].key;
      else return;
      paint();updateUrl();
      if(q.entry!=null)agenda.querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
      if(q.day)grid.querySelector('[aria-pressed=true]')?.focus({preventScroll:true});
    });
    paint();
  }
  return {mount};
})();
