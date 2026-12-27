(() => {
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const sourceNames = {
    path: 'Путь в Увязке', local_path: 'Локальный путь', cloud_path: 'Путь в Яндекс MCP',
    sha256: 'SHA-256', revision: 'Ревизия', modified: 'Изменён', size: 'Размер, байт', format: 'Формат',
    sheet: 'Лист', row: 'Строка', page: 'Страница', textbox: 'Текстовое поле', note: 'Примечание',
    sender: 'Отправитель письма', received_at: 'Получено', subject: 'Тема письма',
    message_id: 'Internet Message-ID', attachment: 'Вложение',
  };
  const number = new Intl.NumberFormat('ru-RU');
  const pageSize = 40;
  const asText = value => typeof value === 'boolean' ? value ? 'Да' : 'Нет' : value ?? '';
  const viewerFormats = new Set(['.rvt','.ifc','.nwd','.nwc']);
  const taskDate = value => {
    const iso = /^(\d{4})-(\d{2})-(\d{2})/.exec(value ?? '');
    return iso ? `${iso[3]}.${iso[2]}.${iso[1]}` : value || '—';
  };

  function linkedSchedule(links, project) {
    const groups = new Map();
    for (const link of links) {
      if (!groups.has(link.register_id)) groups.set(link.register_id, []);
      groups.get(link.register_id).push(link);
    }
    return `<section class="project-linked-schedule"><h3>Сроки по графикам</h3>${[...groups].map(([plan, entries], index) => {
      return `<details${index===0?' open':''}><summary>${esc(entries[0].register_title)} <small>${number.format(entries.length)}</small></summary>
        <div class="project-linked-schedule-table" tabindex="0" role="region" aria-label="Сроки задач">
        <table><thead><tr><th scope="col">Задача</th><th scope="col">Стадия / вид работ</th><th scope="col">Начало</th><th scope="col">Окончание</th></tr></thead>
        <tbody>${entries.map(({schedule, row_id, name})=>{
          const href = '/?' + new URLSearchParams({project,register:plan,plan,record:row_id}) + '#registers';
          const category = [...new Set([schedule.design_stage,schedule.work_stage].filter(Boolean))].join(' · ');
          return `<tr><th scope="row"><a href="${esc(href)}">${esc(name)}</a>${schedule.wbs ? `<small>${esc(schedule.wbs)}</small>` : ''}</th>
            <td>${esc(category||'—')}</td><td>${esc(taskDate(schedule.start))}</td><td>${esc(taskDate(schedule.finish))}</td></tr>`;
        }).join('')}</tbody></table></div></details>`;
    }).join('')}</section>`;
  }

  async function mount(host, project, {registers: available, initialRegister} = {}) {
    const root = document.createElement('section');
    root.className = 'panel project-registers';
    root.innerHTML = `
      <div class="registry-toolbar"><header class="project-register-head">
        <label>Реестр<select data-catalog aria-label="Реестр" disabled></select></label>
        <a data-calendar hidden href="/?project=${encodeURIComponent(project)}#calendar">Календарь совещаний</a>
        <a data-federate hidden target="_blank" rel="noopener" href="/simulation/?project=${encodeURIComponent(project)}&amp;pick_models=1">Собрать сводную модель</a>
        <button data-export type="button" disabled>Выгрузить Excel</button>
      </header>
      <form class="project-register-query" data-query-form role="search">
        <label><span class="sr-only">Поиск по реестру</span><input type="search" data-query maxlength="250" placeholder="Поиск по реестру"></label>
        <button type="submit">Найти</button>
      </form></div>
      <details class="project-register-settings" data-constructor>
        <summary>Конструктор <small data-settings-count></small></summary>
        <div class="project-register-settings-grid">
          <section aria-label="Колонки"><h3>Колонки</h3><div data-visible></div></section>
          <section aria-label="Группировка"><h3>Группировка</h3><div data-groups></div></section>
        </div>
      </details>
      <details class="project-register-settings" data-filter-panel><summary>Фильтры <small data-filter-count></small></summary><div data-filters></div></details>
      <p class="project-register-status" data-status role="status">Загружаем реестры…</p>
      <div data-table></div><div class="project-register-page" data-pagination></div>
      <dialog class="project-register-dialog" data-dialog aria-labelledby="project-register-dialog-title">
        <header><h2 id="project-register-dialog-title"></h2>
        <div class="project-register-dialog-actions"><button type="button" data-history-step="back" aria-label="Назад" title="Назад">←</button>
        <button type="button" data-history-step="forward" aria-label="Вперёд" title="Вперёд">→</button><button type="button" data-close>Закрыть</button></div></header>
        <div data-dialog-body></div>
      </dialog>
      <dialog class="project-register-dialog project-register-pdf" data-pdf-dialog aria-labelledby="project-register-pdf-title">
        <header><h2 id="project-register-pdf-title">PDF</h2><button type="button" data-pdf-close>К карточке</button></header>
        <div class="project-register-record-actions">
          <button type="button" data-pdf-step="-1" aria-label="Предыдущая страница" disabled>←</button>
          <button type="button" data-pdf-step="1" aria-label="Следующая страница" disabled>→</button>
          <span data-pdf-status role="status"></span>
          <a data-pdf-download download>Скачать PDF</a>
        </div>
        <canvas data-pdf-image role="img" aria-label="Страница исходного PDF" hidden></canvas>
      </dialog>`;
    host.replaceChildren(root);
    const find = name => root.querySelector(`[data-${name}]`);
    const catalog = find('catalog');
    const dialog = find('dialog');
    const pdfDialog = find('pdf-dialog');
    const status = find('status');
    const queryInput = find('query');
    let active = '', fields = [], groups = [], visible = [], filters = [], query = '', offset = 0;
    let sortBy = '', descending = false;
    let seq = 0, page = null, applied = {};
    let pdfPage = 1, pdfRequest;
    const savedKey = () => `uvyazka-register:${project}:${active}`;
    const filterMap = () => Object.fromEntries(filters.filter(row => row.key && row.value.trim()).map(row => [row.key,row.value]));
    const label = key => fields.find(item => item.id === key)?.label ?? key;

    const partyLabels={issuer:'Выпустил',general_designer:'Генпроектировщик',sent_by:'Направил',addressed_to:'Получатель',work_release:'В производство работ'};
    const partyKeys=Object.keys(partyLabels);
    const valueFor=(row,key)=>row.cells[fields.findIndex(f=>f.id===key)];
    function party(row,key){
      const name=valueFor(row,key),id=valueFor(row,key+'_id');
      if(!name)return '';
      if(!id)return esc(name);
      return `<a class="pc-organization" href="/?${esc(new URLSearchParams({project,pick:id}))}#participants">${esc(name)}</a>`;
    }
    function partyInfo(register,id,row,links){
      const route=(pick,label)=>`<a href="/?${esc(new URLSearchParams({project,pick}))}#participants">${esc(label)} ↗</a>`;
      if(['organizations','contacts','team'].includes(register))return route(id,'На схеме участников');
      if(register==='meeting-actions')return `<a href="/?${esc(new URLSearchParams({project,task:id}))}#work">Открыть поручение ↗</a>`;
      if(register!=='documents')return '';
      const named=new Set(partyKeys.map(k=>valueFor(row,k+'_id')).filter(Boolean));
      const firms=links.filter(l=>l.register_id==='organizations'&&!named.has(l.row_id));
      const lines=partyKeys.filter(k=>valueFor(row,k)).map(k=>`<div><small>${partyLabels[k]}</small>${party(row,k)}</div>`);
      for(const f of firms)lines.push(`<div><small>${esc(f.basis)}</small>${route(f.row_id,f.name)}</div>`);
      if(!valueFor(row,'issuer'))lines.unshift('<div><small>Выпустил</small>Не установлено</div>');
      const basis=valueFor(row,'issuer_basis');
      return `<section class="pc-origin"><h3>${esc(valueFor(row,'file'))}</h3><div>${lines.join('')}</div>
        ${basis?`<details><summary>Основание</summary><p>${esc(basis)}</p></details>`:''}</section>`;
    }

    function defaultColumns(keys) {
      const auxiliary = new Set(['object_id','file_id','original_id','original','basis','verification']);
      const important = ['object','file','issuer','general_designer','sent_by','subject','name','package'];
      for(const key of partyKeys)auxiliary.add(key+'_id');
      const available = fields.map(field=>field.id);
      return [...new Set([...keys,...important.filter(key=>available.includes(key)),
        ...available.filter(key=>!auxiliary.has(key))])];
    }

    function modelViewerLink(row) {
      if (!row.doc_id || row.source_changed || !viewerFormats.has(row.extension?.toLowerCase())) return '';
      const query = new URLSearchParams({project,source_model:row.doc_id,model_record:row.id});
      if(row.sha256)query.set('source_sha256',row.sha256);
      return '/simulation/?'+query;
    }

    function url(path, args = {}) {
      return '/api/project-registers/' + path + '?' + new URLSearchParams({project_id: project, ...args});
    }

    async function request(path, args, options) {
      const response = await fetch(url(path, args), options);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Не удалось прочитать реестр');
      return data;
    }

    function persist() {
      if (!active || !fields.length) return;
      try { localStorage.setItem(savedKey(), JSON.stringify({groups,visible,filters,sortBy,descending,partyColumns:true})); }
      catch { /* The register remains usable without local storage. */ }
    }

    function restored() {
      try { return JSON.parse(localStorage.getItem(savedKey()) || '{}'); }
      catch { return {}; }
    }

    function listEditors(target, items, kind, addLabel) {
      const options = fields.filter(field => !items.includes(field.id));
      const caption = kind === 'visible' ? 'колонку' : 'уровень';
      const rows = items.map((key,i) => `<div class="project-register-order-row">
        <span title="${esc(label(key))}">${esc(label(key))}</span>
        <button type="button" data-move="${kind}" data-index="${i}" data-dir="-1" aria-label="Выше: ${esc(label(key))}" ${i===0?'disabled':''}>↑</button>
        <button type="button" data-move="${kind}" data-index="${i}" data-dir="1" aria-label="Ниже: ${esc(label(key))}" ${i===items.length-1?'disabled':''}>↓</button>
        <button type="button" data-remove="${kind}" data-index="${i}" aria-label="Убрать: ${esc(label(key))}" ${kind==='visible'&&items.length===1?'disabled':''}>×</button>
      </div>`).join('');
      target.innerHTML = rows + (options.length ? `<select data-add="${kind}" aria-label="Добавить ${caption}">
        <option value="">${esc(addLabel)}</option>${options.map(field=>`<option value="${esc(field.id)}">${esc(field.label)}</option>`).join('')}</select>` : '');
    }

    function controls() {
      listEditors(find('visible'),visible,'visible','Добавить колонку');
      listEditors(find('groups'),groups,'groups','Добавить уровень');
      find('filters').innerHTML = filters.map((filter,i)=>`<div class="project-register-filter">
        <select data-filter-field="${i}" aria-label="Поле фильтра ${i+1}">${fields.filter(field=>field.id===filter.key||!filters.some(item=>item.key===field.id)).map(field=>
          `<option value="${esc(field.id)}" ${filter.key===field.id?'selected':''}>${esc(field.label)}</option>`).join('')}</select>
        <input data-filter-value="${i}" maxlength="250" value="${esc(filter.value)}" aria-label="Значение фильтра ${i+1}" placeholder="Содержит…">
        <button type="button" data-remove-filter="${i}" aria-label="Убрать фильтр ${i+1}">×</button></div>`).join('') +
        `<div class="project-register-filter-actions"><button type="button" data-add-filter ${filters.length===fields.length?'disabled':''}>Добавить фильтр</button>
          <button type="button" data-apply-filters ${filters.length?'':'disabled'}>Применить</button></div>`;
      find('settings-count').textContent = [
        groups.length ? groups.map(label).join(' → ') : 'Без группировки',
        `${visible.length} колонок`,
      ].filter(Boolean).join(' · ');
      find('filter-count').textContent = Object.keys(filterMap()).length || '';
    }

    function render() {
      const table = find('table');
      const pager = find('pagination');
      if (!page?.rows.length) {
        table.innerHTML = '<div class="empty">По этому отбору строк нет.</div>';
        pager.replaceChildren();
        return;
      }
      const ordered = visible.map(key => fields.findIndex(field=>field.id===key));
      const linkIndex = (['file','subject','name','object','package'].map(key=>visible.indexOf(key)).find(index=>index>=0)) ?? 0;
      const groupColumns = groups.map(key => fields.findIndex(field=>field.id===key));
      let previous = [];
      const body = page.rows.map((row,index) => {
        const values = groupColumns.map(column => asText(row.cells[column]));
        let unchanged = 0;
        while (unchanged < values.length &&
          String(previous[unchanged] ?? '\u0000').toLocaleLowerCase('ru') === String(values[unchanged]).toLocaleLowerCase('ru')) unchanged++;
        const headers = values.slice(unchanged).map((value,i) => {
          const depth = unchanged + i;
          return `<tr class="project-register-group" data-depth="${Math.min(depth,5)}">
            <th colspan="${ordered.length}" scope="row"><small>${esc(label(groups[depth]))}</small>
            <strong>${esc(value === '' ? 'Не указано' : value)}</strong><span>${number.format(row.group_counts[depth])}</span></th></tr>`;
        }).join('');
        previous = values;
        return headers + '<tr>' + ordered.map((column,i) => {
          const value = active==='contract-totals'&&fields[column].id==='amount'&&typeof row.cells[column]==='number'
            ? new Intl.NumberFormat('ru-RU',{minimumFractionDigits:2,maximumFractionDigits:2}).format(row.cells[column]) : asText(row.cells[column]);
          const content = active==='documents'&&partyKeys.includes(fields[column].id)&&value?party(row,fields[column].id):value === '' ? '—' : esc(value);
          if (['url','vks'].includes(fields[column].id) && /^https:\/\/disk\.(?:360\.)?yandex\.ru\/[di]\//.test(value))
            return `<td><a href="${esc(value)}" target="_blank" rel="noopener noreferrer">Открыть на Диске ↗</a></td>`;
          if (fields[column].id==='conference' && /^https:\/\/(?:telemost(?:\.360)?\.yandex\.ru\/j\/\d+|(?:[a-z0-9-]+\.)?zoom\.us\/j\/\d+(?:\?pwd=[\w.-]+)?)$/.test(value))
            return `<td><a href="${esc(value)}" target="_blank" rel="noopener noreferrer">${value.includes('zoom.us')?'Zoom':'Телемост'} ↗</a></td>`;
          const viewer = active==='bim-models'&&i===linkIndex ? modelViewerLink(row) : '';
          return i === linkIndex
            ? `<td><button class="project-register-row" type="button" data-row="${index}" title="${esc(value)}">${content}</button>${viewer?`<a class="project-register-open" href="${esc(viewer)}">Открыть в 3D</a>`:''}</td>`
            : `<td title="${esc(value)}">${content}</td>`;
        }).join('') + '</tr>';
      }).join('');
      table.innerHTML = `<div class="table-wrap project-register-table"><table data-server-table aria-label="${esc(page.register.title)}">
        <thead><tr>${ordered.map(i=>{
          const field = fields[i], sorted = field.id===sortBy;
          return `<th scope="col"${sorted?` aria-sort="${descending?'descending':'ascending'}"`:''}><button type="button" class="project-table-sort" data-sort-column="${esc(field.id)}">${esc(field.label)} <span aria-hidden="true">${sorted?(descending?'↓':'↑'):'↕'}</span></button></th>`;
        }).join('')}</tr></thead><tbody>${body}</tbody></table></div>`;
      pager.innerHTML = `<span>${number.format(offset+1)}–${number.format(offset+page.rows.length)} из ${number.format(page.total)}</span>
        <button type="button" data-page="-1" ${offset?'':'disabled'}>Назад</button>
        <button type="button" data-page="1" ${page.next_offset===null?'disabled':''}>Далее</button>`;
    }

    function argumentsForView() {
      return {register_id:active,q:query,group_by:JSON.stringify(groups),filters:JSON.stringify(filterMap()),sort_by:sortBy,descending:descending?'1':'0'};
    }

    async function load(useDefault=false) {
      if (!active) return;
      const marker = ++seq;
      status.textContent = 'Читаем реестр…';
      find('federate').hidden = active!=='bim-models'||!!window.uvTeam;
      find('export').disabled = true;
      find('table').setAttribute('aria-busy','true');
      try {
        const args = {register_id:active,q:query,offset,limit:pageSize};
        if (!useDefault) Object.assign(args,argumentsForView());
        const data = await request('rows',args);
        if (!root.isConnected || marker !== seq) return;
        page = data;
        applied = {...args,group_by:JSON.stringify(data.group_by)};
        fields = data.register.fields;
        if (useDefault) {
          const stored = restored();
          const keys = new Set(fields.map(field=>field.id));
          const keep = values => Array.isArray(values) ? [...new Set(values.filter(key=>keys.has(key)))] : [];
          groups = Array.isArray(stored.groups) ? keep(stored.groups) : data.group_by;
          visible = keep(stored.visible);
          if (!visible.length) visible = defaultColumns(groups);
          else if(active==='documents'&&!stored.partyColumns&&keys.has('issuer')&&!visible.includes('issuer'))
            visible.splice(visible.indexOf('file')+1,0,'issuer');
          filters = Array.isArray(stored.filters) ? stored.filters.filter(row=>keys.has(row.key)&&typeof row.value==='string') : [];
          sortBy = keys.has(stored.sortBy) ? stored.sortBy : '';
          descending = stored.descending===true;
          controls();
          if (sortBy || JSON.stringify(groups) !== JSON.stringify(data.group_by) || Object.keys(filterMap()).length) {
            return await load();
          }
        }
        status.textContent = `${number.format(page.total)} из ${number.format(page.register.row_count)} записей`;
        find('export').disabled = false;
        render();
      } catch (error) {
        if (marker === seq) {
          status.textContent = error.message;
          find('table').replaceChildren();
          find('pagination').replaceChildren();
        }
      } finally {
        if (marker === seq) find('table').removeAttribute('aria-busy');
      }
    }

    async function select(id, record=null) {
      find('calendar').hidden = !['meeting-log','meeting-actions','meeting-weekly-schedule','vks-materials','protocols','minutes-items'].includes(id) || !Array.from(catalog.options).some(o=>o.value==='meeting-log');
      active=id; query=''; queryInput.value=''; offset=0; page=null;
      const current = new URL(location.href);
      current.searchParams.set('register',id);
      if (record) current.searchParams.set('record',record);
      else current.searchParams.delete('record');
      history.replaceState(null,'',current);
      await load(true);
      if (record) await showRecord(record);
    }

    const classificationAction = '<button type="button" data-edit-classification>Изменить привязку и класс</button>';

    function showObjectWork(container, objectId, name) {
      const selected = new Map();
      const route = (screen, params = {}) => '/?' + new URLSearchParams({project,...params}) + '#'+screen;
      container.innerHTML = `<section class="project-object-work"><h3>Сверки и вопросы</h3><div data-object-tasks role="status">Читаем очередь проверок…</div>
        <div data-equipment-kit></div>
        <div data-object-plans></div>
        <details data-create-review><summary>Начать сверку</summary>
          <form class="project-object-review-form"><label>Вопрос для сверки<input name="title" required maxlength="300"></label>
            <label>Что входит в проверку<textarea name="scope" required maxlength="6000"></textarea></label>
            <p>Отметьте документы в списке ниже. У каждой точки может быть до восьми источников. Для PDF укажите физические страницы через запятую.</p>
            <ol data-review-points></ol>
            <label>Точка на плане или участок<input name="point" maxlength="300" placeholder="Для одной точки можно оставить название проверки"></label>
            <div data-selected-files></div>
            <button type="button" data-add-point disabled>Добавить точку в ведомость</button>
            <p data-create-error role="alert"></p>
            <button type="submit" disabled>Создать проверку</button></form></details></section>
        <section class="project-object-work"><h3>Документы объекта</h3>
          <p><a href="${esc(route('search',{search_query:name}))}">Найти другие документы в архиве →</a></p>
          <div class="project-object-counts" data-coverage role="group" aria-label="Покрытие чтения"></div>
          <div data-files aria-live="polite">Читаем список связанных документов…</div>
          <p data-files-error role="alert"></p><button type="button" data-more-files hidden>Показать ещё документы</button></section>`;
      const get = selector => container.querySelector(`[data-${selector}]`);
      if(!window.uvTeam)window.UvyazkaEquipmentKit.mount(get('equipment-kit'),project,objectId);
      if(!window.uvTeam){
        const plans=get('object-plans');
        import('/lifecycle.js').then(module=>module.mountObjectPlans(plans,project,objectId,name))
          .catch(error=>{plans.textContent=error.message});
      }
      const more = get('more-files');
      const form = get('create-review').querySelector('form');
      const submit = form.querySelector('button[type="submit"]');
      let filter = '', nextOffset = null, generation = 0;

      const points = [];
      const pointTitle = form.elements.namedItem('point');
      function renderSelection() {
        get('review-points').innerHTML = points.map((point,i)=>`<li><strong>${esc(point.title)}</strong>
          <small>${esc(point.description)}</small> <button type="button" data-drop-point="${i}">Убрать точку</button></li>`).join('');
        get('selected-files').innerHTML = [...selected.values()].map(({item,page,label})=>`<div>
          <span>${esc(item.name)}</span>${item.extension==='.pdf'&&item.page_count>0 ? `<label>Страницы PDF (до ${item.page_count}) <input type="text" size="9" maxlength="80" name="page-${esc(item.doc_id)}" value="${esc(page||'')}"></label>` : ''}
          <label>Обозначение <input maxlength="80" placeholder="РД, ЛАН, ИД или лист" name="label-${esc(item.doc_id)}" value="${esc(label||'')}"></label>
          <button type="button" data-remove-source="${esc(item.doc_id)}">Убрать</button></div>`).join('');
        get('add-point').disabled = selected.size===0;
        submit.disabled = selected.size===0 && points.length===0;
      }

      function readPoint(title) {
        const sources = [], names = [];
        if (!title) throw Error('Укажите точку на плане или участок.');
        if (points.length >= 200) throw Error('В проверке может быть до 200 точек.');
        for (const {item,page,label} of selected.values()) {
          const value = String(page||'').trim();
          const pages = value ? value.split(',').map(p=>p.trim()) : [null];
          if (value && pages.some(p=>!/^\d+$/.test(p)||Number(p)<1||Number(p)>item.page_count))
            throw Error('Проверьте номера страниц в файле '+item.name);
          const short = label?.trim();
          for (const n of new Set(pages.map(Number))) {
            sources.push({doc_id:item.doc_id,sha256:item.sha256,...(n?{page_number:n}:{}),...(short?{label:short}:{})});
            names.push((short||item.name)+(n?' · стр. '+n:''));
          }
        }
        if (!sources.length || sources.length>8) throw Error('Для точки укажите от одного до восьми источников с учётом страниц.');
        return {title,sources,description:names.join(' / ')};
      }

      get('add-point').onclick = () => {
        try {
          points.push(readPoint(pointTitle.value.trim()));
          pointTitle.value = '';
          selected.clear();
          get('files').querySelectorAll('input[data-object-source]').forEach(input=>{input.checked=false;});
          get('create-error').textContent = '';
          renderSelection();
        } catch (e) { get('create-error').textContent = e.message; }
      };
      get('review-points').onclick = event => {
        const button = event.target.closest('[data-drop-point]');
        if (button) { points.splice(Number(button.dataset.dropPoint),1); renderSelection(); }
      };

      function fileRow(item) {
        const href = item.register_id ? route('registers',{register:item.register_id,record:item.row_id}) : '';
        const isPdf = item.extension==='.pdf'&&item.sha256;
        const pdf = isPdf ? '/api/pdf?' + new URLSearchParams({project_id:project,doc_id:item.doc_id,sha256:item.sha256}) + (item.source_page?'#page='+item.source_page:'') : '';
        const meta = [item.stage,item.section,item.designation,UvyazkaLanguage.documentStatus(item.index_status)];
        if (item.revision_status==='unconfirmed'&&isPdf) meta.push('Ревизия не подтверждена');
        if (item.linked_by_review) meta.push('Источник сверки');
        const folder = item.relative_path?.split('/').slice(0,-1).slice(-3).join(' / ');
        return `<li><div>${href?`<a href="${esc(href)}">${esc(item.name)}</a>`:`<span>${esc(item.name)}</span>`}<small>${esc(meta.filter(Boolean).join(' · '))}</small>
          ${folder ? `<small class="project-object-folder" title="${esc(item.relative_path)}">${esc(folder)}</small>` : ''}</div>
          <div>${pdf?`<a href="${esc(pdf)}" data-open-pdf data-filename="${esc(item.name)}">PDF ↗</a>`:''}
          ${item.doc_id&&item.sha256&&item.index_status!=='source_missing'?`<label class="project-object-pick"><input type="checkbox" data-object-source="${esc(item.doc_id)}" ${selected.has(item.doc_id)?'checked':''}> Для сверки</label>`:''}</div></li>`;
      }

      async function loadFiles(append = false) {
        const ticket = ++generation;
        more.disabled = true;
        get('files-error').textContent = '';
        if (!append) get('files').textContent = 'Читаем список связанных документов…';
        try {
          const data = await request('object-documents',{object_id:objectId,status:filter,offset:append?nextOffset:0});
          if (!container.isConnected||ticket!==generation) return;
          const options = [['','Все привязанные',data.linked],...[...Object.entries(data.counts)].sort().map(([key,count])=>[key,UvyazkaLanguage.documentStatus(key),count])];
          if (!append) {
            get('coverage').innerHTML = options.map(([key,label,count])=>`<button type="button" data-document-status="${esc(key)}" aria-pressed="${key===filter}">${esc(label)} <strong>${number.format(count)}</strong></button>`).join('');
            get('files').innerHTML = '<ul class="project-object-files"></ul>' + (data.total?'':'<p>В этом отборе связанных документов пока нет.</p>');
          }
          get('files').querySelector('ul').insertAdjacentHTML('beforeend',data.items.map(fileRow).join(''));
          const byId = new Map(data.items.map(item=>[item.doc_id,item]));
          get('files').querySelectorAll('input[data-object-source]').forEach(input=>{
            const item = byId.get(input.dataset.objectSource);
            if (!item) return;
            input.onchange = () => {
              if (!input.checked) selected.delete(item.doc_id);
              else if (selected.size<8) {
                selected.set(item.doc_id,{item,page:item.page_count>=item.source_page?item.source_page||'':''});
                get('create-review').open=true;
              } else {input.checked=false;get('create-error').textContent='Выберите до восьми источников.';return;}
              get('create-error').textContent = '';
              renderSelection();
            };
          });
          nextOffset = data.next_offset;
          more.hidden = nextOffset==null;
        } catch (error) {
          if (container.isConnected&&ticket===generation) {
            if (!append) get('files').textContent='';
            UvyazkaLanguage.showError(get('files-error'),error,'Не удалось получить покрытие по объекту.');
          }
        } finally { if (ticket===generation) more.disabled=false; }
      }

      async function loadTasks() {
        const params = new URLSearchParams({project_id:project,object_id:objectId,limit:8});
        try {
          const response = await fetch('/api/structure/tasks?'+params);
          const data = await response.json();
          if (!response.ok) throw Error(data.error);
          if (!container.isConnected) return;
          get('object-tasks').innerHTML = data.items.length ? `<ul class="project-object-task-list">${data.items.map(task=>{
            const c=task.counts;
            const link=route('structure',{structure_object:objectId,structure_task:task.task_id});
            const details=[`${c.reviewed} из ${c.total} разобрано`,c.blocked&&`Нужны данные · ${c.blocked}`,c.needs_recheck&&`Перепроверить · ${c.needs_recheck}`,
              task.outcomes.question&&`Вопросы · ${task.outcomes.question}`,task.outcomes.discrepancy&&`Расхождения · ${task.outcomes.discrepancy}`].filter(Boolean);
            const statement = '/api/structure/report?'+new URLSearchParams({project_id:project,task_id:task.task_id,revision:task.revision,format:'html'});
            return `<li><a href="${esc(link)}">${esc(task.title)} →</a><small>${esc(details.join(' · '))} · <a href="${esc(statement)}" target="_blank" rel="noopener">Ведомость сверки ↗</a></small></li>`;
          }).join('')}</ul>${data.next_offset!=null?`<p><a href="${esc(route('structure',{structure_object:objectId}))}">Все сверки объекта →</a></p>`:''}` : '<p>По объекту ещё нет сохранённых сверок.</p>';
        } catch (error) {
          if (container.isConnected) UvyazkaLanguage.showError(get('object-tasks'),error,'Не удалось получить сверки объекта.');
        }
      }

      get('coverage').onclick = event => {
        const button = event.target.closest('[data-document-status]');
        if (!button||button.dataset.documentStatus===filter&&button.getAttribute('aria-pressed')==='true') return;
        filter = button.dataset.documentStatus;
        loadFiles();
      };
      more.onclick = () => loadFiles(true);
      get('selected-files').oninput = event => {
        if (event.target.name?.startsWith('page-')) selected.get(event.target.name.slice(5)).page = event.target.value;
        if (event.target.name?.startsWith('label-')) selected.get(event.target.name.slice(6)).label = event.target.value;
      };
      get('selected-files').onclick = event => {
        const button = event.target.closest('[data-remove-source]');
        if (!button) return;
        selected.delete(button.dataset.removeSource);
        get('files').querySelectorAll('input[data-object-source]').forEach(input=>{input.checked=selected.has(input.dataset.objectSource);});
        renderSelection();
      };
      let draftRequest;
      form.onsubmit = async event => {
        event.preventDefault();
        if (submit.disabled) return;
        const values = new FormData(form);
        const title = values.get('title').trim(), scope = values.get('scope').trim();
        const pending = [...points];
        try {
          if (selected.size || pointTitle.value.trim()) pending.push(readPoint(pointTitle.value.trim() || (points.length ? '' : title)));
        } catch (e) { get('create-error').textContent = e.message; return; }
        const units = pending.map(({title,sources},i)=>({id:pending.length===1?'review':'point-'+(i+1),title,sources}));
        const signature = JSON.stringify([title,scope,units]);
        if (draftRequest?.signature!==signature) draftRequest={signature,id:crypto.randomUUID()};
        const taskId = 'object-review-'+draftRequest.id;
        submit.disabled=true;
        get('create-error').textContent='';
        try {
          const configResponse = await fetch('/api/structure/config');
          const config = await configResponse.json();
          if (!configResponse.ok) throw Error(config.error);
          if (!container.isConnected) return;
          const response = await fetch('/api/structure/task-create?'+new URLSearchParams({project_id:project}),{
            method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':config.write_token},
            body:JSON.stringify({task_id:taskId,object_id:objectId,title,scope,units,request_id:draftRequest.id,actor:'human'}),
          });
          const data = await response.json();
          if (!response.ok) throw Error(data.error);
          if (container.isConnected) location.href = route('structure',{structure_object:objectId,structure_task:data.task_id});
        } catch (error) {
          if (container.isConnected) UvyazkaLanguage.showError(get('create-error'),error,'Не удалось создать сверку.');
        } finally { submit.disabled=!selected.size && !points.length; }
      };
      loadFiles();
      if (!window.uvTeam) loadTasks();
    }

    async function showRecord(id, saved=false, push=false) {
      const register = active;
      let picked;
      try { picked=await request('record',{register_id:register,row_id:id}); }
      catch(error) { if (register===active) status.textContent=error.message; return; }
      if (register!==active||!root.isConnected) return;
      const row = picked.row;
      const detail = fields.map((field,i)=>[field.label,asText(row.cells[i]),field.id])
        .filter(([, ,key])=>register!=='documents'||!(key==='issuer_basis'||partyKeys.some(k=>key===k||key===k+'_id'))).filter(([,value])=>value!=='');
      const attachments = row.sources.map((source,index) => `<dl>${Object.entries(source).filter(([,value])=>value!=null&&value!=='').map(([key,value])=>
        `<dt>${esc(sourceNames[key]||key)}</dt><dd>${esc(value)}</dd>`).join('')}</dl>
        ${source.path ? `<button type="button" data-evidence="${index}" data-record="${esc(id)}">Читать фрагмент</button>
        <pre data-fragment="${index}" hidden></pre>` : ''}`).join('');
      const sourcePage = row.sources.find(source=>source.path===row.source_path&&Number.isInteger(source.page))?.page;
      let viewRow=row;
      const verified=picked.related.find(l=>l.register_id==='document-copies'&&l.row_id===id);
      if(verified&&register==='documents'&&!row.source_changed){
        try{
          const source=await request('record',{register_id:'document-copies',row_id:id});
          const copy=source.row;
          if(register!==active||!root.isConnected)return;
          if(copy.doc_id&&copy.sha256&&copy.extension==='.pdf'&&!copy.source_changed&&
             copy.sources.some(s=>s.sha256===copy.sha256&&s.path===copy.source_path))viewRow=copy;
        }catch{ /* The original record stays visible even if the copy is unavailable. */ }
      }
      const pdf = viewRow.doc_id&&viewRow.sha256&&viewRow.extension==='.pdf'
        ? '/api/pdf?' + new URLSearchParams({project_id:project,doc_id:viewRow.doc_id,sha256:viewRow.sha256}) + (sourcePage?'#page='+sourcePage:'') : '';
      const showDates = ['objects','packages'].includes(register);
      const dated = showDates ? picked.related.filter(link=>link.schedule) : [];
      const byRegister = new Map();
      for (const link of picked.related.filter(link=>!showDates||!link.schedule)) {
        const params = new URLSearchParams({project,register:link.register_id,record:link.row_id});
        if(link.schedule)params.set('plan',link.register_id);
        const href = ['contacts','team','organizations'].includes(link.register_id)
          ? '/?'+new URLSearchParams({project,pick:link.row_id})+'#participants'
          : '/?' + params + '#registers';
        if(!byRegister.has(link.register_title))byRegister.set(link.register_title,[]);
        byRegister.get(link.register_title).push(`<li><a href="${esc(href)}">${esc(link.name)}</a><small>${esc(link.basis)}</small></li>`);
      }
      const related = [...byRegister].map(([title,items])=>`<details class="project-linked-register"${items.length<=5?' open':''}>
        <summary>${esc(title)} <small>${number.format(items.length)}</small></summary><ul class="project-register-related">${items.join('')}</ul></details>`).join('');
      const current = new URL(location.href);
      current.searchParams.set('record',id);
      if(push&&current.href!==location.href)history.pushState({uvyazkaRecord:id},'',current);
      else history.replaceState(history.state,'',current);
      const objectName = register==='objects' ? row.cells[fields.findIndex(field=>field.id==='object')] : '';
      dialog.querySelector('h2').textContent = register==='objects' ? objectName || 'Карточка объекта' : 'Карточка записи';
      const fieldIds = new Set(fields.map(field=>field.id));
      const heading = dialog.querySelector('h2');
      if(register==='meeting-log'){
        const day=row.cells[fields.findIndex(f=>f.id==='date')];
        const href='/?'+new URLSearchParams({project,day,meeting:id})+'#calendar';
        heading.innerHTML='<a href="'+esc(href)+'">Календарь · '+esc(day)+' ↗</a>';
      }
      if(register==='vks-materials'){
        const url=row.cells[fields.findIndex(f=>f.id==='url')];
        if(/^https:\/\/disk\.(?:360\.)?yandex\.ru\/[di]\//.test(url)) heading.innerHTML='<a href="'+esc(url)+'" target="_blank" rel="noopener noreferrer">Открыть на Диске ↗</a>';
      }
      const review = ['file_id','review','basis','stage','object','document_kind'].every(field=>fieldIds.has(field));
      const editable = !window.uvTeam && fieldIds.has('document_kind') && (register==='documents' || review);
      const viewer = register==='bim-models' && !window.uvTeam ? modelViewerLink(row) : '';
      const planTask = picked.plan_task_position;
      const positions = picked.plan_objects??picked.related.filter(l=>l.register_id==='objects')
        .map(l=>({id:l.row_id,name:l.name}));
      if(!picked.plan_objects){
        const key=register==='objects'?id:row.cells[fields.findIndex(f=>f.id==='object_id')];
        if(key&&!positions.some(o=>o.id===key))positions.push({id:key,name:row.cells[fields.findIndex(f=>f.id==='object')]||'Объект'});
      }
      const onPlan = positions.map(obj=>{
        const href='/?'+new URLSearchParams({project,pick:obj.id})+'#site-plan';
        return '<a class="button" href="'+esc(href)+'">Генплан · '+esc(obj.name)+' ↗</a>';
      }).join(' ');
      const taskLinks = planTask==null || window.uvTeam ? '' : `<div class="project-register-record-actions">
        <a href="/?${esc(new URLSearchParams({project,plan:register,task:id,task_position:planTask}))}#schedule">Показать задачу в графике →</a>
        <a href="/api/project-schedules/source?${esc(new URLSearchParams({project_id:project,register_id:register}))}">Скачать исходный график</a></div>`;
      find('dialog-body').innerHTML = `
        ${saved ? '<p class="project-classification-feedback" role="status">Изменения сохранены.</p>' : ''}
        ${partyInfo(register,id,row,picked.related)}
        ${onPlan ? '<div class="project-register-record-actions">'+onPlan+'</div>' : ''}
        ${register==='objects' ? '<div data-object-work></div>' : ''}
        ${taskLinks}
        ${viewer ? `<p><a class="button" href="${esc(viewer)}">Открыть модель в 3D-вьювере</a></p>`
          : register==='bim-models' ? '<p>Для открытия в 3D нужен доступный зарегистрированный файл RVT, IFC, NWD или NWC.</p>' : ''}
        ${pdf ? `<p><a class="button" data-open-pdf data-filename="${esc(row.source_path?.split('/').pop() || 'Документ.pdf')}" href="${esc(pdf)}">Открыть PDF${viewRow===row?'':' · проверенная копия'}${sourcePage?', стр. '+sourcePage:''}</a></p>` : ''}
        ${editable ? `<div data-classification>${classificationAction}<p data-classification-open-error role="alert" hidden></p></div>` : ''}
        ${window.uvTeam?'':dated.length ? linkedSchedule(dated,project) : showDates ? '<p>Подтверждённых задач в графиках пока нет.</p>' : ''}
        <dl>${detail.map(([key,value])=>`<dt>${esc(key)}</dt><dd>${/^https:\/\/[^\s]+$/i.test(value)
          ? `<a href="${esc(value)}" target="_blank" rel="noopener noreferrer">${esc(value)}</a>` : esc(value)}</dd>`).join('')}</dl>
        ${related ? '<h3>Связанные записи</h3>'+related : ''}
        ${attachments ? '<h3>Источники</h3>' + attachments : ''}
        ${row.source_changed ? '<p>Зарегистрированный файл отличается от версии в реестре.</p>' : ''}`;
      if (!dialog.open) dialog.showModal();
      if (register==='objects') showObjectWork(find('object-work'),id,objectName||id);
      document.dispatchEvent(new Event('uvyazka-history-refresh'));
      if (saved) find('edit-classification')?.focus();
    }

    async function showPdfPage(pageNumber) {
      pdfRequest?.abort();
      const request = new AbortController();
      pdfRequest = request;
      const status = find('pdf-status'), canvas = find('pdf-image');
      const steps = [...pdfDialog.querySelectorAll('[data-pdf-step]')];
      steps.forEach(button => { button.disabled = true; });
      canvas.hidden = true;
      status.textContent = 'Загружаем страницу…';
      const query = new URL(find('pdf-download').href).searchParams;
      query.set('page',pageNumber);
      try {
        const response = await fetch('/api/page-image?'+query,{signal:request.signal});
        if (!response.ok) throw new Error((await response.json()).error || 'Страница недоступна');
        const image = await createImageBitmap(await response.blob());
        try {
          if (request.signal.aborted || !pdfDialog.open) return;
          canvas.width = image.width;
          canvas.height = image.height;
          canvas.getContext('2d').drawImage(image,0,0);
          canvas.setAttribute('aria-label',`Страница ${pageNumber} исходного PDF`);
          canvas.hidden = false;
        } finally { image.close(); }
        pdfPage = pageNumber;
        const count = Number(response.headers.get('X-Uvyazka-Page-Count'));
        status.textContent = `Страница ${pdfPage} из ${count}`;
        steps[0].disabled = pdfPage <= 1;
        steps[1].disabled = pdfPage >= count;
        pdfDialog.scrollTop = 0;
      } catch (error) {
        if (!request.signal.aborted && pdfDialog.open) UvyazkaLanguage.showError(status,error);
      }
    }

    find('pdf-close').addEventListener('click',()=>pdfDialog.close());
    pdfDialog.addEventListener('close',()=>pdfRequest?.abort());
    for (const button of pdfDialog.querySelectorAll('[data-pdf-step]')) {
      button.addEventListener('click',()=>void showPdfPage(pdfPage+Number(button.dataset.pdfStep)));
    }

    async function editClassification(button) {
      const register = active;
      const id = new URL(location.href).searchParams.get('record');
      const target = find('classification');
      const notice = find('classification-open-error');
      button.disabled = true;
      notice.hidden = true;
      let state;
      try {
        state = await request('file-classification',{register_id:register,row_id:id});
      } catch (error) {
        notice.hidden = false;
        notice.textContent = error.message;
      } finally {
        button.disabled = false;
      }
      if (!state || !button.isConnected || !dialog.open) return;

      const labels = {stage:'Этап строительства',discipline:'Стадия / раздел',document_kind:'Класс файла'};
      const inputs = Object.entries(labels).map(([key,title])=>`
        <label>${title}<input name="${key}" value="${esc(state.file[key])}" list="classify-${key}" maxlength="160" autocomplete="off"></label>
        <datalist id="classify-${key}">${state.options[key].map(value=>`<option value="${esc(value)}"></option>`).join('')}</datalist>`).join('');
      const selected = new Set(state.file.object_ids);
      const choices = state.objects.map(object=>{
        const label = [object.name,object.stage].filter(Boolean).join(' · ');
        return `<label class="project-classification-object"><input type="checkbox" name="object_ids" value="${esc(object.id)}" ${selected.has(object.id)?'checked':''}><span>${esc(label)}</span></label>`;
      }).join('');
      const knownIds = new Set(state.objects.map(object=>object.id));
      const initialIds = state.file.object_ids.filter(id=>knownIds.has(id)).sort();
      const history = state.history.map(entry=>{
        const keys = {...labels,object:'Объект'};
        const changes = Object.entries(keys)
          .filter(([key])=>entry.before[key]!==entry.after[key])
          .map(([key,label])=>`<li>${esc(label)} · ${esc(entry.before[key] || '—')} → ${esc(entry.after[key] || '—')}</li>`).join('');
        const date = new Date(entry.changed_at).toLocaleString('ru-RU');
        return `<li><time datetime="${esc(entry.changed_at)}">${esc(date)}</time><p>${esc(entry.reason)}</p><ul>${changes}</ul></li>`;
      }).join('');
      const currentObject = state.file.object && (!initialIds.length || state.file.object_ids.length!==initialIds.length);
      target.innerHTML = `
        <form class="project-classification" aria-label="Привязка и класс файла">
          <h3>Привязка и класс файла</h3>
          <p class="project-classification-filename">${esc(state.file.file)}</p>
          <div class="project-classification-fields">${inputs}</div>
          <fieldset>
            <legend>Объекты</legend>
            ${currentObject ? `<p>Текущая привязка вне справочника · ${esc(state.file.object)}</p>` : ''}
            ${choices ? `<label><span class="sr-only">Поиск объекта</span><input type="search" data-classification-search placeholder="Найти объект"></label>
              <div class="project-classification-objects">${choices}</div><p data-no-objects hidden>Объекты не найдены.</p>` : '<p>Справочник объектов пуст.</p>'}
            <div class="project-classification-object-actions">
              <span data-selected-objects role="status"></span>
              <button type="button" data-clear-objects>Снять привязку к объектам</button>
            </div>
          </fieldset>
          <label>Основание правки <textarea name="reason" rows="2" maxlength="500" required></textarea></label>
          <div class="project-classification-actions">
            <button type="submit" data-save-classification>Сохранить</button>
            <button type="button" data-cancel-classification>Отмена</button>
          </div>
          <p data-classification-feedback role="status" hidden></p>
          ${history ? '<details><summary>История правок</summary><ul>'+history+'</ul></details>' : ''}
        </form>`;
      const form = target.querySelector('form');
      const search = find('classification-search');
      const checks = [...form.querySelectorAll('input[name="object_ids"]')];
      const clearButton = find('clear-objects');
      const save = find('save-classification');
      const cancel = find('cancel-classification');
      const feedback = find('classification-feedback');
      const close = find('close');
      let cleared = false;
      const checkedIds = () => checks.filter(check=>check.checked).map(check=>check.value).sort();
      const countSelection = () => {
        const count = checkedIds().length;
        find('selected-objects').textContent = count ? `Выбрано объектов · ${number.format(count)}` : 'Объекты не выбраны';
        clearButton.disabled = !count && (!currentObject || cleared);
      };
      countSelection();
      form.elements.stage.focus();
      form.addEventListener('change',countSelection);
      search?.addEventListener('input',()=>{
        const query = search.value.toLocaleLowerCase('ru').trim();
        for (const check of checks) {
          const choice = check.closest('label');
          choice.hidden = !choice.textContent.toLocaleLowerCase('ru').includes(query);
        }
        find('no-objects').hidden = checks.some(check=>!check.closest('label').hidden);
      });
      clearButton.addEventListener('click',()=>{
        for (const check of checks) check.checked = false;
        cleared = true;
        countSelection();
      });
      cancel.addEventListener('click',()=>{
        target.innerHTML = classificationAction+'<p data-classification-open-error role="alert" hidden></p>';
        find('edit-classification').focus();
      });
      form.addEventListener('submit',async event=>{
        event.preventDefault();
        const changes = {};
        for (const key of Object.keys(labels)) {
          const value = form.elements[key].value.trim();
          if (value !== (state.file[key] ?? '')) changes[key] = value || null;
        }
        const ids = checkedIds();
        if (JSON.stringify(ids)!==JSON.stringify(initialIds) || cleared && currentObject) changes.object_ids = ids;
        feedback.hidden = false;
        const reason = form.elements.reason.value.trim();
        if (!Object.keys(changes).length || !reason) {
          feedback.textContent = reason ? 'Измените хотя бы одно поле.' : 'Укажите основание правки.';
          return;
        }
        feedback.textContent = 'Сохраняем изменения…';
        dialog.dataset.saving = 'true';
        save.disabled = cancel.disabled = close.disabled = true;
        try {
          const configResponse = await fetch('/api/file-register/config');
          const {write_token:token} = await configResponse.json();
          if (!configResponse.ok || !token) throw new Error('Не удалось получить доступ к записи.');
          await request('file-classification',{register_id:register,row_id:id},{
            method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':token},
            body:JSON.stringify({revision:state.revision,changes,reason}),
          });
        } catch (error) {
          feedback.textContent = error.message;
          return;
        } finally {
          delete dialog.dataset.saving;
          save.disabled = cancel.disabled = close.disabled = false;
        }
        await showRecord(id,true);
        await load();
        if (offset && page && offset>=page.total) {
          offset = Math.max(0,Math.floor((page.total-1)/pageSize)*pageSize);
          await load();
        }
      });
    }

    function exportDialog() {
      dialog.querySelector('h2').textContent = 'Выгрузить в Excel';
      find('dialog-body').innerHTML = `
        <p>Будут выгружены все строки текущего отбора в порядке выбранных групп и колонок.</p>
        <label class="project-register-check"><input type="checkbox" data-export-sources checked>Включить лист с источниками и метаданными</label>
        <button type="button" data-export-download>Скачать XLSX</button>
        <p data-export-status role="status"></p>`;
      dialog.showModal();
    }

    async function download(button) {
      button.disabled = true;
      const note = find('export-status');
      note.textContent = 'Формируем Excel…';
      try {
        const response = await fetch(url('xlsx',{...applied,columns:JSON.stringify(visible),sources:find('export-sources').checked?'1':'0'}));
        if (!response.ok) throw new Error((await response.json()).error || 'Выгрузка не сформирована');
        const fileUrl = URL.createObjectURL(await response.blob());
        const link = document.createElement('a');
        link.href = fileUrl;
        link.download = `${page.register.title.replace(/[<>:"/\\|?*]/g,'-')}.xlsx`;
        link.click();
        setTimeout(() => URL.revokeObjectURL(fileUrl),1000);
        dialog.close();
      } catch (error) {
        note.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    }

    async function readFragment(button) {
      button.disabled=true;
      const fragment=dialog.querySelector(`[data-fragment="${button.dataset.evidence}"]`);
      fragment.hidden=false;
      fragment.textContent='Читаем источник…';
      try {
        const {text}=await request('evidence',{register_id:active,row_id:button.dataset.record,source_index:button.dataset.evidence});
        fragment.textContent=text;
      } catch(error) {
        fragment.textContent=error.message;
      } finally {
        button.disabled=false;
      }
    }

    function updateView(kind) {
      persist();
      controls();
      if (kind === 'visible') render();
      else {offset=0; void load();}
    }

    catalog.addEventListener('change',()=>void select(catalog.value));
    find('query-form').addEventListener('submit', event => {
      event.preventDefault(); query=queryInput.value.trim(); offset=0; void load();
    });
    root.addEventListener('change',event=>{
      const target=event.target;
      if (target.dataset.add && target.value) {
        const items=target.dataset.add==='visible'?visible:groups;
        items.push(target.value); updateView(target.dataset.add);
      } else if (target.dataset.filterField!==undefined) filters[Number(target.dataset.filterField)].key=target.value;
    });
    root.addEventListener('input',event=>{
      if (event.target.dataset.filterValue!==undefined) filters[Number(event.target.dataset.filterValue)].value=event.target.value;
    });
    root.addEventListener('keydown',event=>{
      if (event.key==='Enter'&&event.target.dataset.filterValue!==undefined) {
        event.preventDefault();
        updateView('filters');
        find('apply-filters')?.focus();
      }
    });
    root.addEventListener('click',event=>{
      const pdfLink = event.target.closest('[data-open-pdf]');
      if (pdfLink && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
        event.preventDefault();
        const source = new URL(pdfLink.href);
        const firstPage = Number(new URLSearchParams(source.hash.slice(1)).get('page')) || 1;
        source.hash = '';
        const download = find('pdf-download');
        download.href = source.href;
        download.download = pdfLink.dataset.filename;
        pdfDialog.querySelector('h2').textContent = pdfLink.dataset.filename;
        if (!pdfDialog.open) pdfDialog.showModal();
        void showPdfPage(firstPage);
        return;
      }
      const button=event.target.closest('button');
      if (!button || button.disabled) return;
      if(button.dataset.sortColumn){
        descending = sortBy===button.dataset.sortColumn ? !descending : false;
        sortBy = button.dataset.sortColumn;
        offset=0;
        persist();
        void load();
        return;
      }
      if (button.dataset.move || button.dataset.remove) {
        const kind=button.dataset.move || button.dataset.remove;
        const items=kind==='visible'?visible:groups, index=Number(button.dataset.index);
        const [value]=items.splice(index,1);
        if (button.dataset.move) items.splice(index+Number(button.dataset.dir),0,value);
        updateView(kind);
      } else if (button.hasAttribute('data-add-filter')) {
        const unused=fields.find(field=>!filters.some(filter=>filter.key===field.id));
        if (unused) {filters.push({key:unused.id,value:''});controls();find('filters').querySelectorAll('input')[filters.length-1]?.focus();}
      } else if (button.dataset.removeFilter!==undefined) {
        filters.splice(Number(button.dataset.removeFilter),1); updateView('filters');
      } else if (button.hasAttribute('data-apply-filters')) updateView('filters');
      else if (button.dataset.page) {offset=Math.max(0,offset+Number(button.dataset.page)*pageSize);void load();}
      else if (button.dataset.row!==undefined) {
        const row = page?.rows[Number(button.dataset.row)];
        if (row) void showRecord(row.id,false,true);
      }
      else if (button.hasAttribute('data-export')) exportDialog();
      else if (button.hasAttribute('data-export-download')) void download(button);
      else if (button.dataset.evidence!==undefined) void readFragment(button);
      else if (button.hasAttribute('data-edit-classification')) void editClassification(button);
      else if (button.hasAttribute('data-close')) dialog.close();
    });
    dialog.addEventListener('cancel',event=>{
      if (dialog.dataset.saving) event.preventDefault();
    });
    dialog.addEventListener('close',()=>{
      const current = new URL(location.href);
      if(history.state?.uvyazkaRecord===current.searchParams.get('record')){
        history.back();
        return;
      }
      current.searchParams.delete('record');
      history.replaceState(null,'',current);
    });
    try {
      const registers = available ?? (await request('list')).registers;
      if (!root.isConnected) return;
      if (!registers.length) {
        status.textContent = 'В проекте ещё нет реестров.';
        find('query-form').hidden = true;
        find('constructor').hidden = true;
        return;
      }
      catalog.innerHTML = registers.map(register=>`<option value="${esc(register.id)}">${esc(register.title)} · ${number.format(register.row_count)}</option>`).join('');
      catalog.disabled = false;
      const parameters = new URLSearchParams(location.search);
      const desired = parameters.get('register');
      catalog.value = initialRegister || (registers.some(register=>register.id===desired) ? desired : registers[0].id);
      await select(catalog.value,catalog.value===desired ? parameters.get('record') : null);
    } catch (error) {
      status.textContent = error.message;
    }
  }

  window.UvyazkaProjectRegisters = {mount};
})();
