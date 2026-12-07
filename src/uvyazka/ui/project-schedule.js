window.UvyazkaProjectSchedule = (() => {
  const day = 864e5;
  const asDay = value => /^\d{4}-\d{2}-\d{2}/.test(value ?? '') ? Date.parse(value.slice(0,10)+'T00:00:00Z') : NaN;
  const dateLabel = new Intl.DateTimeFormat('ru-RU',{day:'2-digit',month:'2-digit',year:'numeric',timeZone:'UTC'});
  const shortDate = new Intl.DateTimeFormat('ru-RU',{day:'numeric',month:'short',timeZone:'UTC'});
  const showDate = value => Number.isFinite(asDay(value)) ? dateLabel.format(asDay(value)) : esc(value || '—');

  async function mount(host, project) {
    const path = (action, params={}) => '/api/project-schedules/'+action+'?'+new URLSearchParams({project_id:project,...params});
    async function request(url, options) {
      const response = await fetch(url,options);
      const result = await response.json();
      if(!response.ok)throw Error(result.error);
      return result;
    }
    host.innerHTML = `<section class="panel project-schedule-import">
      <div class="panel-head"><h2>Планы Microsoft Project</h2></div>
      <form class="project-schedule-form"><label>Файл графика <input type="file" accept=".mpp,.xml" required></label>
      <button class="rvt-primary" type="submit" disabled>Импортировать</button></form>
      <p class="project-schedule-message" data-import-status role="status">Проверяем доступные форматы…</p>
    </section><div data-plan></div>`;
    const form = host.querySelector('form');
    const file = form.querySelector('input');
    const submit = form.querySelector('button');
    const status = host.querySelector('[data-import-status]');
    const target = host.querySelector('[data-plan]');
    const entry = new URLSearchParams(location.search);
    const defaultPlan = entry.get('plan');
    let taskId = entry.get('task');
    const position = Number(entry.get('task_position'));
    let configuration;

    function renderPlans(requested) {
      if(!configuration.items.length){
        target.innerHTML = '<div class="panel empty">В проекте ещё нет календарных планов. Выберите файл Microsoft Project для импорта.</div>';
        return;
      }
      const active = configuration.items.filter(item=>item.scope_status!=='review');
      const review = configuration.items.filter(item=>item.scope_status==='review');
      const choices = items => items.map(item=>`<option value="${esc(item.register_id)}">${esc(item.label)} · ${esc(new Date(item.saved_at || item.imported_at).toLocaleDateString('ru-RU'))}</option>`).join('');
      target.innerHTML = `<section class="panel project-schedule-plan"><div class="panel-head">
        <h2>Календарный план</h2><label>Версия <select aria-label="Версия календарного плана">${choices(active)}
        ${review.length?`<optgroup label="На проверке">${choices(review)}</optgroup>`:''}</select></label>
        </div><div class="project-schedule-meta" data-meta></div>
        <form class="project-schedule-filter" data-task-filter>
          <label>Поиск по задачам<input type="search" name="q" maxlength="250" placeholder="Название, WBS или UID"></label>
          <label>Объект / здание<input type="search" name="object" maxlength="250"></label>
          <label>Этап<input type="search" name="stage" maxlength="100"></label>
          <label>Стадия<input type="search" name="design_stage" maxlength="100"></label>
          <label>Сортировка<select name="sort_by"><option value="">Порядок графика</option><option value="name">Название</option>
            <option value="start">Начало</option><option value="finish">Окончание</option><option value="object">Объект</option>
            <option value="stage">Этап</option><option value="progress">Готовность</option></select></label>
          <label>Порядок<select name="descending"><option value="0">По возрастанию</option><option value="1">По убыванию</option></select></label>
          <button type="submit">Применить</button></form><div data-tasks></div></section>`;
      const select = target.querySelector('select');
      const filter = target.querySelector('[data-task-filter]');
      if(configuration.items.some(item=>item.register_id===requested))select.value=requested;
      function selectPlan() {
        const plan = configuration.items.find(item=>item.register_id===select.value);
        const registerUrl = new URLSearchParams({project,register:plan.register_id,plan:plan.register_id});
        const here = new URL(location.href);
        here.searchParams.set('plan',plan.register_id);
        history.replaceState(null,'',here);
        target.querySelector('[data-meta]').innerHTML = `${plan.scope_reason?`<p class="project-schedule-scope">${esc(plan.scope_reason)}</p>`:''}
          <a href="${esc(path('source',{register_id:plan.register_id}))}">Скачать исходный файл</a>
          <a href="/?${esc(registerUrl)}#registers">Реестр задач и экспорт в Excel →</a>
          <details><summary>Источник и метаданные</summary><dl><dt>Файл</dt><dd>${esc(plan.filename)}</dd>
          ${plan.local_path?`<dt>Исходный путь</dt><dd>${esc(plan.local_path)}</dd>`:''}
          <dt>Размер, байт</dt><dd>${plan.size.toLocaleString('ru-RU')}</dd><dt>SHA-256</dt><dd>${esc(plan.sha256)}</dd>
          <dt>Дата файла</dt><dd>${plan.saved_at?esc(new Date(plan.saved_at).toLocaleString('ru-RU')):'—'}</dd></dl></details>`;
        showTasks(plan,taskId&&plan.register_id===defaultPlan&&Number.isInteger(position)&&position>=0&&position<plan.row_count ? Math.floor(position/40)*40 : 0);
      }
      select.onchange=()=>{
        taskId=null;
        filter.reset();
        const here = new URL(location.href);
        here.searchParams.delete('task');
        here.searchParams.delete('task_position');
        history.replaceState(null,'',here);
        selectPlan();
      };
      filter.onsubmit=event=>{
        event.preventDefault();
        taskId=null;
        showTasks(configuration.items.find(item=>item.register_id===select.value),0);
      };
      selectPlan();
    }

    async function showTasks(plan,offset) {
      const tasks = document.createElement('div');
      tasks.innerHTML = '<p class="loading" role="status">Читаем задачи календарного плана…</p>';
      target.querySelector('[data-tasks]').replaceChildren(tasks);
      const params = new URLSearchParams({project_id:project,register_id:plan.register_id,group_by:'[]',offset,limit:40});
      const formData = new FormData(target.querySelector('[data-task-filter]'));
      for(const field of ['q','sort_by','descending'])params.set(field,formData.get(field));
      params.set('filters',JSON.stringify(Object.fromEntries(['object','stage','design_stage'].map(field=>[field,formData.get(field)]).filter(([,term])=>term))));
      try {
        const data = await request('/api/project-registers/rows?'+params);
        if(!tasks.isConnected)return;
        const columns = new Map(data.register.fields.map((field,index)=>[field.id,index]));
        const from = asDay(plan.first_day), to = asDay(plan.last_day);
        const timeline = Number.isFinite(from) && Number.isFinite(to);
        const span = (to-from)/day+1;
        const divisions = Math.max(1,Math.min(4,Math.floor(span)-1));
        const labels = !timeline ? [] : span===1 ? [shortDate.format(from)] :
          Array.from({length:divisions+1},(_,index)=>shortDate.format(from+Math.floor((span-1)*index/divisions)*day));
        tasks.innerHTML = `<div class="table-wrap" role="region" tabindex="0" aria-label="Задачи календарного плана"><table class="project-schedule-table" data-server-table>
          <thead><tr><th scope="col">Работа</th><th scope="col">Начало</th><th scope="col">Окончание</th><th scope="col">Готовность</th>
          ${timeline?`<th scope="col"><span class="sr-only">Календарная шкала</span><div class="project-schedule-axis">${labels.map(label=>`<span>${esc(label)}</span>`).join('')}</div></th>`:''}
          <th scope="col">Предшественники (UID)</th></tr></thead><tbody>${data.rows.map(row=>{
            const value = name=>row.cells[columns.get(name)];
            const start = value('start'), finish = value('finish'), kind = value('kind');
            const left = (asDay(start)-from)/day/span*100;
            const width = (asDay(finish)-asDay(start)+day)/day/span*100;
            const code = value('wbs'), level = Math.min(7,Math.max(0,Number(value('level'))-1)) || 0;
            const progress = value('progress');
            const record = new URLSearchParams({project,register:plan.register_id,plan:plan.register_id,record:row.id});
            const scope = [value('object'),value('stage'),value('design_stage')].filter(Boolean).join(' · ');
            return `<tr${row.id===taskId?' class="project-schedule-selected"':''}><th scope="row" class="project-schedule-task" style="--task-level:${level}"><a href="/?${esc(record)}#registers">
              ${code?`<small>${esc(code)}</small>`:''}${esc(value('name') || 'Задача '+value('uid'))}</a>${kind?`<small>${esc(kind)}</small>`:''}
              ${scope?`<small>${esc(scope)}</small>`:''}</th>
              <td>${showDate(start)}</td><td>${showDate(finish)}</td><td>${progress==null?'—':esc(progress)+'%'}</td>
              ${timeline?`<td class="project-schedule-timeline"><div class="project-schedule-track" aria-hidden="true">${Number.isFinite(left)&&Number.isFinite(width)&&left>=0&&width>0
                ?`<i class="${kind==='Веха'?'is-milestone':kind==='Суммарная'?'is-summary':''}" style="left:${left}%;width:${width}%"></i>`:''}</div></td>`:''}
              <td>${esc(value('predecessors') || '—')}</td></tr>`;
          }).join('')}</tbody></table></div><div class="table-meta">${data.total?`${data.offset+1}–${data.offset+data.rows.length} из ${data.total}`:'В плане нет строк.'}
          <div class="pagination"><button data-prev ${offset?'':'disabled'}>Назад</button><button data-next ${data.next_offset===null?'disabled':''}>Далее</button></div></div>`;
        tasks.querySelector('[data-prev]').onclick=()=>showTasks(plan,Math.max(0,offset-40));
        tasks.querySelector('[data-next]').onclick=()=>showTasks(plan,data.next_offset);
        tasks.querySelector('.project-schedule-selected a')?.focus();
      } catch(error) {
        if(tasks.isConnected)UvyazkaLanguage.showError(tasks,error);
      }
    }

    configuration = await request(path('list'));
    if(!host.isConnected)return;
    submit.disabled = false;
    const formats = configuration.mpp_ready ? 'MPP и XML, до 32 МиБ.' : 'XML, до 32 МиБ. Для MPP нужен локальный модуль MPXJ.';
    status.textContent = formats;
    renderPlans(defaultPlan);
    form.onsubmit=async event=>{
      event.preventDefault();
      const selected = file.files[0];
      if(!selected)return;
      submit.disabled = file.disabled = true;
      status.textContent = 'Импортируем календарный план…';
      try {
        const plan = await request(path('import',{filename:selected.name,saved_at:new Date(selected.lastModified).toISOString()}),
          {method:'POST',headers:{'Content-Type':'application/octet-stream','X-Uvyazka-Token':configuration.token},body:selected});
        if(!host.isConnected)return;
        configuration.items = [plan,...configuration.items.filter(item=>item.register_id!==plan.register_id)];
        form.reset();
        status.textContent = 'План в базе проекта. '+formats;
        renderPlans(plan.register_id);
      } catch(error) {
        if(host.isConnected)UvyazkaLanguage.showError(status,error);
      } finally {
        if(host.isConnected)submit.disabled = file.disabled = false;
      }
    };
  }
  return {mount};
})();
