(() => {
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const types = {drawings:'Чертежи CAD',pdf:'Документы PDF',models:'Модели',tables:'Таблицы',text:'Текстовые документы',estimates:'Сметы',images:'Изображения',archives:'Архивы',support:'Служебные файлы',other:'Прочие'};
  const roles = {project_composition:'Состав проекта',volume_contents:'Содержание тома',contents_register:'Содержание по шифру',working_drawings_register:'Ведомость рабочих чертежей',referenced_documents:'Ведомость ссылочных документов',general_data:'Общие данные',explanatory_note:'Пояснительная записка',quantity_schedule:'Ведомость объёмов работ',specification:'Спецификация',estimate:'Смета',room_schedule:'Экспликация помещений',drawing:'План, схема, разрез, фасад или узел',drawing_set:'Комплект с ведомостью листов'};
  const statuses = {matched:'Есть по штампу PDF',designation_conflict:'Номер есть, проверьте шифр',name_candidate:'Кандидат по имени DWG',code_candidate:'Кандидат по шифру',not_found:'Нет совпадения',external_reference:'Ссылка за пределами реестра',unread_identifier:'Номер требует проверки'};
  const relations = {sheets:'Лист по ведомости',packages:'Основной комплект',attachments:'Прилагаемый документ',references:'Ссылочный документ'};
  const revisions = {document_version:'Ревизия',change_number:'Изм.',unlabelled_stamp_code:'Код штампа',filename_date:'Дата в имени',filename_suffix:'Суффикс имени'};
  const pdfStates = {pending:'Ожидает чтения PDF',stale:'PDF изменился',failed:'PDF не прочитан',read:'PDF прочитан',unregistered:'Обновите регистрацию для сверки PDF'};
  const tabs = {files:'Файлы',map:'Карта связей',checks:'Сверка ведомостей',participants:'Процессы и участники'};
  const commonBuilding = 'Общие документы';
  const commonStage = 'Без этапа';
  const shortName = path => String(path).split(/[\\/]/).at(-1);
  const size = bytes => bytes >= 1024**2 ? `${(bytes/1024**2).toLocaleString('ru-RU',{maximumFractionDigits:1})} МиБ` : `${Math.ceil(bytes/1024)} КиБ`;

  async function mount(host, project) {
    const root = document.createElement('section');
    root.className = 'file-register panel';
    host.replaceChildren(root);
    const params = new URLSearchParams(location.search);
    let stage = params.get('register_stage') || '';
    let building = params.get('register_building') || '';
    let section = params.get('register_section') || '';
    let tab = Object.hasOwn(tabs,params.get('register_view')) ? params.get('register_view') : 'files';
    let process = params.get('register_process') || '';
    let offset = 0, filter = '', query = '', generation = 0, scanning = false;
    const count = 40;
    let displayedItems = [], selectedIndex = null;
    let participantItems = [];
    root.innerHTML = `<div class="register-workspace">
      <details class="register-scope-pane" data-scope-pane open><summary>Состав проекта</summary>
        <nav class="register-tree" data-tree aria-label="Состав проекта"></nav>
      </details>
      <section class="register-work-pane" aria-label="Документы проекта">
        <header class="register-work-header">
          <div class="register-breadcrumb" data-breadcrumb>Весь проект</div>
          <div class="register-actions">
            <button type="button" data-statistics>Статистика</button>
            <button type="button" data-scan>Сверить PDF</button>
          </div>
        </header>
        <div class="register-tabs" role="group" aria-label="Представления документов"></div>
        <form class="register-toolbar" data-search role="search">
          <label class="register-search"><span class="sr-only">Поиск</span><input data-query type="search" maxlength="250" placeholder="Имя, шифр или номер листа"></label>
          <button type="submit">Найти</button><div data-toolbar-filter></div>
        </form>
        <div class="register-signals" data-signals></div>
        <p class="register-progress" data-progress aria-live="polite"></p>
        <div data-result></div>
      </section>
      <aside class="register-inspector" data-inspector aria-label="Детали строки" hidden></aside>
    </div>
    <dialog class="register-statistics" data-statistics-dialog aria-label="Статистика по документам">
      <header><h2>Статистика по документам</h2><button type="button" data-close-statistics aria-label="Закрыть статистику">Закрыть</button></header>
      <div data-summary></div>
    </dialog>`;
    const find = name => root.querySelector(`[data-${name}]`);
    const queryBox = find('query');
    const report = find('result');
    const tree = find('tree');
    const inspector = find('inspector');
    const workspace = root.querySelector('.register-workspace');
    const statisticsDialog = find('statistics-dialog');
    const progress = find('progress');
    const scanButton = find('scan');
    if (matchMedia('(max-width: 760px)').matches) find('scope-pane').open = false;

    async function request(route, args = {}, options) {
      const search = new URLSearchParams({project_id: project, ...args});
      const response = await fetch(`/api/file-register/${route}?${search}`,options);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Не удалось прочитать реестр');
      return data;
    }

    async function writeCatalog(route, body) {
      const config = await request('config');
      return request(route,{}, {method:'POST',
        headers:{'Content-Type':'application/json','X-Uvyazka-Token':config.write_token},body:JSON.stringify(body)});
    }

    function pdfLink(source, label) {
      if (!source.sha256 || !source.path.toLowerCase().endsWith('.pdf')) return esc(label);
      const search = new URLSearchParams({project_id:project,doc_id:source.doc_id,sha256:source.sha256});
      return `<a class="register-link" href="/api/pdf?${esc(search)}#page=${Number(source.page)||1}" target="_blank" rel="noopener">${esc(label)} ↗</a>`;
    }

    function sourceCard(source, showRow = false) {
      const locator = showRow ? ` · табл. ${source.table}, строка ${source.row}` : '';
      const label = `${shortName(source.path)}${source.page ? ` · стр. ${source.page}` : ''}${locator}`;
      return `<div class="register-source" title="${esc(source.path)}">${pdfLink(source,label)}${source.designation ? `<small>${esc(source.designation)}</small>` : ''}</div>`;
    }

    function currentScope(data) {
      return [
        stage!==commonStage || data.stages.length>1 ? stage : '',
        building!==commonBuilding || data.buildings.length>1 ? building : '',
        section
      ].filter(Boolean);
    }

    function scopeButton(phase, group, mark, title, total, active=phase===stage&&group===building&&mark===section) {
      return `<button type="button" class="register-tree-node" data-map-stage="${esc(phase)}" data-map-building="${esc(group)}" data-map-section="${esc(mark)}" aria-pressed="${active}">
        <span>${esc(title)}</span><small>${total}</small></button>`;
    }

    function treeMarkup(data) {
      const opened = new Set([...tree.querySelectorAll('details[open]')].map(node=>node.dataset.treeGroup));
      const showPhases = data.stages.some(item=>item.name!==commonStage);
      const activePhase = stage || (section && data.stages.length===1 ? data.stages[0].name : '');
      const activeGroup = building || (section && data.buildings.length===1 ? data.buildings[0].name : '');
      function groupMarkup(group, phase, showBuildings, index) {
        const branches = Object.entries(group.sections)
          .sort(([a],[b])=>(a==='Без раздела')-(b==='Без раздела') || a.localeCompare(b,'ru',{numeric:true}))
          .map(([mark,total])=>scopeButton(phase,group.name,mark,mark,total,phase===activePhase&&group.name===activeGroup&&mark===section)).join('');
        if (!showBuildings) return `<div class="register-tree-sections">${branches}</div>`;
        const id = `building-${index}`;
        return `<details data-tree-group="${id}" ${opened.has(id) || activePhase===phase&&activeGroup===group.name ? 'open' : ''}>
          <summary>${esc(group.name)} <small>${group.files}</small></summary>
          <div class="register-tree-children">${scopeButton(phase,group.name,'','Все разделы',group.files)}${branches}</div></details>`;
      }
      return scopeButton('','','','Весь проект',data.stages.reduce((total,item)=>total+item.files,0))
        + data.stages.map((phase,i)=>{
          const showBuildings = phase.buildings.some(item=>item.name!==commonBuilding);
          const groups = phase.buildings.map((item,j)=>groupMarkup(item,phase.name,showBuildings,`${i}-${j}`)).join('');
          if (!showPhases) return groups;
          const id = `stage-${i}`;
          return `<details data-tree-group="${id}" ${opened.has(id) || activePhase===phase.name ? 'open' : ''}>
            <summary>${esc(phase.name)} <small>${phase.files}</small></summary>
            <div class="register-tree-children">${scopeButton(phase.name,'','','Весь этап',phase.files)}${groups}</div></details>`;
        }).join('');
    }

    function rowSelect(index, label) {
      return `<button class="register-row-select" type="button" data-row="${index}" aria-pressed="false">${esc(label)}</button>`;
    }

    function closeInspector(restoreFocus=false) {
      if (selectedIndex===null) return;
      const button = root.querySelector(`button[data-row="${selectedIndex}"]`);
      button?.setAttribute('aria-pressed','false');
      inspector.hidden = true;
      workspace.removeAttribute('data-details-open');
      selectedIndex = null;
      if (restoreFocus) button?.focus();
    }

    function showInspector(index, focus) {
      if (report.getAttribute('aria-busy')==='true') return;
      const row = displayedItems[index];
      if (!row) return;
      closeInspector();
      selectedIndex = index;
      root.querySelector(`button[data-row="${index}"]`)?.setAttribute('aria-pressed','true');
      const file = tab==='files';
      const heading = file ? shortName(row.path) : [row.key || row.literal,row.title].filter(Boolean).join(' · ');
      const revisionList = file ? row.revisions.map(rev=>`<li>${rev.page ? pdfLink({...row,page:rev.page},`${revisions[rev.field]} ${rev.value}`) : esc(`${revisions[rev.field]} ${rev.value}`)}
        <small>${rev.page ? `Штамп PDF · стр. ${rev.page}` : 'Имя файла'}</small></li>`).join('') : '';
      const metadata = file ? [types[row.type],row.size_bytes===null?'':size(row.size_bytes),row.stage,row.building,row.section].filter(Boolean).join(' · ') : '';
      inspector.innerHTML = `<header><span>${file ? 'Файл' : tab==='map' ? 'Связь' : 'Строка ведомости'}</span><button type="button" data-close-inspector aria-label="Закрыть детали">×</button></header>
        <h2 tabindex="-1">${esc(heading)}</h2>
        ${file ? `<p class="register-caption">${esc(metadata)}</p>
          ${row.available && row.type==='pdf' && row.sha256 ? `<div class="register-open-original">${pdfLink(row,'Открыть оригинал PDF')}</div>` : ''}
          ${row.text_source ? `<button type="button" data-source="${esc(JSON.stringify(row.text_source))}">Читать извлечённый текст</button>` : ''}
          ${row.available ? `<label class="register-original-field">Путь к оригиналу<input data-original-path readonly value="${esc(row.original_path)}"></label><button type="button" data-copy-path>Скопировать путь</button><p class="register-caption" data-copy-status role="status"></p>` : '<p>Оригинал недоступен</p>'}
          ${row.pdf_state ? `<p>${esc(pdfStates[row.pdf_state])}${row.stamped_sheets ? ` · ${row.stamped_sheets} листов со штампом` : ''}</p>` : ''}
          ${row.index_status==='parse_failed' ? '<p class="register-caption">Не удалось извлечь текст документа.</p>' : ''}
          ${row.pdf_reason ? `<p class="register-caption">${esc(row.pdf_reason)}</p>` : ''}
          ${row.roles.length ? `<p class="register-caption">${esc(row.roles.map(role=>roles[role]).join(' · '))}</p>` : ''}
          ${revisionList ? `<h3>Ревизии и отметки</h3><ul class="register-revision-list">${revisionList}</ul>` : ''}`
          : `<p><span class="register-status ${esc(row.status)}">${esc(statuses[row.status])}</span></p>
          <h3>Исходная ведомость</h3>${sourceCard(row.source,true)}
          ${row.key && row.key!==row.literal ? `<p>В ведомости ${esc(row.literal)}</p>` : ''}${row.note ? `<p>${esc(row.note)}</p>` : ''}
          ${row.targets.length ? `<h3>Найденные источники</h3>${row.targets.map(target=>sourceCard(target)).join('')}` : '<p class="register-caption">В прочитанном реестре нет связанных оригиналов.</p>'}
          ${row.target_count>row.targets.length ? `<p class="register-caption">Ещё ${row.target_count-row.targets.length} в реестре</p>` : ''}`}`;
      inspector.hidden = false;
      workspace.setAttribute('data-details-open','');
      if (focus || matchMedia('(max-width: 1000px)').matches) inspector.querySelector('h2').focus();
    }

    function summaryMarkup(data) {
      const scope = [stage,building,section].filter(Boolean).join(' · ') || 'Весь проект';
      const pdf = Object.values(data.pdf).reduce((a,b)=>a+b,0);
      const missing = data.checks.not_found || 0;
      const possible = data.checks.name_candidate || 0;
      const conflicts = data.checks.designation_conflict || 0;
      const compared = Object.values(data.checks).reduce((a,b)=>a+b,0);
      const formats = Object.entries(data.formats).map(([ext,n]) => `<li>${esc(ext || 'без расширения')} <strong>${n}</strong></li>`).join('');
      const byRole = Object.entries(data.roles).map(([key,n])=>`<li><button type="button" data-type="role:${esc(key)}" aria-pressed="${tab==='files'&&filter===`role:${key}`}">${esc(roles[key])} <strong>${n}</strong></button></li>`).join('');
      return `<section class="register-summary" aria-label="Статистика по документам">
        <div class="register-totals"><div><small>${esc(scope)}</small><strong>${data.files}</strong><span>файлов в реестре</span></div>
        <div><small>Покрытие чтения</small><strong>${data.pdf.read || 0} / ${pdf}</strong><span>PDF прочитано</span></div>
        <div><small>По прочитанным ведомостям</small><strong>${compared ? missing : '—'}</strong><span>${compared ? 'номеров без совпадения' : 'строки пока не сверены'}</span></div></div>
        <div class="register-types">${Object.entries(data.types).map(([key,n])=>`<button type="button" class="register-type" data-type="${esc(key)}" aria-pressed="${tab==='files'&&filter===key}"><span>${esc(types[key])}</span><strong>${n}</strong></button>`).join('')}</div>
        ${formats ? `<details><summary>По форматам</summary><ul class="register-formats">${formats}</ul></details>` : ''}
        ${byRole ? `<details ${filter.startsWith('role:')?'open':''}><summary>Назначение документов</summary><ul class="register-formats">${byRole}</ul><p class="register-caption">По обозначениям, именам, типам смет и прочитанным ведомостям. Один файл может учитываться в нескольких группах.</p></details>` : ''}
        ${possible || conflicts || data.unread_pdf_pages || data.unparsed_register_pages || data.pdf.failed || data.pdf.stale || data.unregistered || !data.folder_available ? `<p class="register-caption">${[
          possible ? `${possible} кандидатов по имени DWG` : '',
          conflicts ? `${conflicts} совпадений по номеру с вопросом по шифру` : '',
          data.unread_pdf_pages ? `${data.unread_pdf_pages} непрочитанных страниц` : '',
          data.unparsed_register_pages ? `${data.unparsed_register_pages} страниц с неразобранной или ограниченной ведомостью` : '',
          data.pdf.failed ? `${data.pdf.failed} PDF с ошибкой чтения` : '',
          data.pdf.stale ? `${data.pdf.stale} изменившихся PDF` : '',
          data.unregistered ? `${data.unregistered} файлов в папке появились после регистрации` : '',
          !data.folder_available ? 'Папка источников проверена частично' : ''
        ].filter(Boolean).join(' · ')}</p>` : ''}</section>`;
    }

    function fileTable(items) {
      return `<div class="table-wrap"><table class="register-table"><thead><tr><th>Файл</th><th>Тип</th><th>Ревизии и отметки</th></tr></thead><tbody>${items.map((row,index)=>{
        const primary = row.revisions.find(rev=>rev.field==='document_version' || rev.field==='change_number') || row.revisions[0];
        return `<tr data-row-index="${index}"><td>${rowSelect(index,shortName(row.path))}${!section ? `<small>${esc([row.stage,row.building,row.section].filter(Boolean).join(' · '))}</small>` : ''}</td>
          <td>${esc(types[row.type])}${!row.available ? '<small>Недоступен</small>' : row.pdf_state ? `<small>${esc(pdfStates[row.pdf_state])}</small>` : ''}</td>
          <td>${primary ? `${esc(revisions[primary.field])} ${esc(primary.value)}${row.revisions.length>1 ? `<small>Ещё ${row.revisions.length-1}</small>` : ''}` : '—'}</td></tr>`;
      }).join('')}</tbody></table></div>`;
    }

    function relationTable(items) {
      return `<div class="table-wrap"><table class="register-table register-links"><thead><tr><th>${tab==='map' ? 'Связь' : 'Лист по ведомости'}</th><th>Результат сверки</th></tr></thead><tbody>${items.map((row,index)=>`<tr data-row-index="${index}">
        <td>${rowSelect(index,[row.key || row.literal,row.title].filter(Boolean).join(' · '))}
          <small>${tab==='map' ? `${esc(relations[row.relation])} · ` : ''}${esc(shortName(row.source.path))}${row.source.page ? ` · стр. ${row.source.page}` : ''}</small></td>
        <td><span class="register-status ${esc(row.status)}">${esc(statuses[row.status])}</span></td></tr>`).join('')}</tbody></table></div>`;
    }

    function sectionMap(data) {
      const links = data.section_links.map(link=>`<li>${node(link.source_stage,link.source_building,link.source)}
        <span>${esc(relations[link.relation])} · ${link.count} →</span>${node(link.target_stage,link.target_building,link.target)}</li>`).join('');
      function node(phase, name, mark) {
        return `<button type="button" data-map-stage="${esc(phase || commonStage)}" data-map-building="${esc(name || commonBuilding)}" data-map-section="${esc(mark)}">${esc([phase,name,mark].filter(Boolean).join(' · '))}</button>`;
      }
      return links ? `<details class="register-section-links"><summary>Между разделами · ${data.section_links.length}</summary><ul>${links}</ul></details>` : '';
    }

    function buildingSettings(data) {
      return `<details class="register-building-settings" data-building-settings>
          <summary>Привязка папок к этапам и зданиям</summary>
          <form data-building-form>
            <label>Папка в проекте<input name="folder" list="register-folders" required maxlength="500"><datalist id="register-folders">
              ${data.folders.map(folder=>`<option value="${esc(folder)}"></option>`).join('')}</datalist></label>
            <label>Название этапа<input name="stage" maxlength="100"></label>
            <label>Название здания<input name="building" maxlength="100"></label>
            <label>Раздел для этой папки<input name="section" maxlength="100" placeholder="По подпапкам здания"></label>
            <button type="submit">Сохранить привязку</button>
          </form>
          ${data.building_folders.map(rule=>`<p><button type="button" data-edit-folder="${esc(rule.folder)}" data-edit-stage="${esc(rule.stage)}" data-edit-building="${esc(rule.building)}" data-edit-section="${esc(rule.section)}">${esc(rule.folder)}</button>
            → ${esc([rule.stage,rule.building,rule.section].filter(Boolean).join(' · '))} <button type="button" data-unlink-folder="${esc(rule.folder)}">Снять привязку</button></p>`).join('')}
        </details>`;
    }

    function processMap(data) {
      if (!data.processes.length) return '';
      return `<div class="register-process-map"><h3>Процессы</h3>${data.processes.map(name=>`
        <button type="button" data-map-process="${esc(name)}">${esc(name)} · ${data.items.filter(row=>row.process===name).length}</button>`).join('')}</div>`;
    }

    function participantsMarkup(data) {
      const term = query.trim().toLocaleLowerCase('ru');
      const items = data.items.filter(row => [row.process,row.role,row.name,row.organization]
        .join(' ').toLocaleLowerCase('ru').includes(term));
      const scope = [stage,building,section].filter(Boolean).join(' · ') || 'Весь проект';
      return `<label class="register-process-filter">Процесс<select data-process><option value="">Все процессы</option>
        ${data.processes.map(name=>`<option value="${esc(name)}" ${name===process?'selected':''}>${esc(name)}</option>`).join('')}</select></label>
        <details data-participant-settings class="register-building-settings">
          <summary>Добавить или изменить участие</summary>
          <form data-participant-form>
            <label>Процесс<input name="process" list="register-processes" required maxlength="180" value="${esc(process)}"></label>
            <datalist id="register-processes">${data.processes.map(name=>`<option value="${esc(name)}"></option>`).join('')}</datalist>
            <label>Роль<input name="role" required maxlength="180" placeholder="Например, проверяет"></label>
            <label>Тип участника<select name="kind"><option value="organization">Юридическое лицо</option><option value="person">Человек</option></select></label>
            <label>Наименование или ФИО<input name="name" required maxlength="180"></label>
            <label>Организация человека<input name="organization" maxlength="180" disabled></label>
            <button type="submit">Сохранить участие</button>
            <input name="id" type="hidden"><input name="revision" type="hidden" value="0">
            <input name="stage" type="hidden" value="${esc(stage)}"><input name="building" type="hidden" value="${esc(building)}">
            <input name="section" type="hidden" value="${esc(section)}">
          </form>
          <p data-participant-scope class="register-caption">${esc(scope)}</p>
        </details>
        ${items.length ? `<div class="table-wrap"><table class="register-table"><thead><tr>
          <th>Процесс</th><th>Роль</th><th>Участник</th><th>Область</th><th></th>
          </tr></thead><tbody>${items.map(row=>`<tr><td>${esc(row.process)}</td><td>${esc(row.role)}</td>
          <td><strong>${esc(row.name)}</strong><small>${row.kind==='person'?'Человек':'Юридическое лицо'}${row.organization ? ` · ${esc(row.organization)}` : ''}</small></td>
          <td>${esc([row.stage,row.building,row.section].filter(Boolean).join(' · ') || 'Весь проект')}</td>
          <td><button type="button" data-edit-participant="${esc(row.id)}">Изменить</button></td></tr>`).join('')}</tbody></table></div>`
          : '<p class="empty">В выбранной области пока нет записей об участии.</p>'}`;
    }

    async function render() {
      const job = ++generation;
      const kind = tab==='map' ? 'links' : tab;
      closeInspector();
      report.setAttribute('aria-busy','true');
      try {
        const scope = {section,building,stage};
        const [overview,data,processes] = await Promise.all([
          request('view',scope),
          tab==='participants' ? request('participants',{...scope,process}) : request('view',{...scope,kind,offset,limit:count,q:query,type:filter,sort:tab==='files'?'documents':''}),
          tab==='map' ? request('participants',scope) : null
        ]);
        if (job!==generation || !root.isConnected) return;
        const selection = new URL(location.href);
        selection.searchParams.set('register_view',tab);
        if (tab==='participants' && process) selection.searchParams.set('register_process',process);
        else selection.searchParams.delete('register_process');
        if (stage) selection.searchParams.set('register_stage',stage); else selection.searchParams.delete('register_stage');
        if (building) selection.searchParams.set('register_building',building); else selection.searchParams.delete('register_building');
        if (section) selection.searchParams.set('register_section',section); else selection.searchParams.delete('register_section');
        history.replaceState(null,'',selection);
        window.dispatchEvent(new Event('uvyazka-document-scope'));
        const scroll = tree.scrollTop;
        const focusedTab = document.activeElement?.dataset.tab;
        const focusedNode = tree.contains(document.activeElement);
        tree.innerHTML = treeMarkup(overview);
        tree.scrollTop = scroll;
        if (focusedNode) tree.querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
        find('breadcrumb').innerHTML = (currentScope(overview).length ? currentScope(overview) : ['Весь проект'])
          .map(part=>`<span>${esc(part)}</span>`).join('<span class="register-breadcrumb-divider" aria-hidden="true">/</span>');
        const pdfCount = Object.values(overview.pdf).reduce((sum,n)=>sum+n,0);
        const unresolved = [
          ['not_found','Без совпадения'],
          ['designation_conflict','Нужно сверить шифр'],
          ['name_candidate','Кандидаты DWG'],
          ['unread_identifier','Нужна проверка номера']
        ];
        find('signals').innerHTML = `<span>Файлы <strong>${overview.files}</strong></span>
          ${pdfCount ? `<span>PDF прочитано <strong>${overview.pdf.read || 0}/${pdfCount}</strong></span>` : ''}
          ${unresolved.filter(([key])=>overview.checks[key]).map(([key,title])=>
            `<button type="button" class="register-signal" data-check-filter="${key}" aria-pressed="${tab==='checks'&&filter===key}">${title} <strong>${overview.checks[key]}</strong></button>`).join('')}`;
        queryBox.placeholder = tab==='participants' ? 'Процесс, роль, имя или организация' : 'Имя, шифр или номер листа';
        find('summary').innerHTML = summaryMarkup(overview);
        root.querySelector('.register-tabs').innerHTML = Object.entries(tabs).map(([key,label])=>`<button type="button" data-tab="${key}" aria-pressed="${tab===key}">${label}</button>`).join('');
        if (Object.hasOwn(tabs,focusedTab)) root.querySelector(`[data-tab="${focusedTab}"]`)?.focus({preventScroll:true});
        displayedItems = data.items;
        if (tab==='participants') {
          find('toolbar-filter').replaceChildren();
          participantItems = data.items;
          const settingsOpen = find('participant-settings')?.open;
          report.innerHTML = participantsMarkup(data);
          if (settingsOpen) find('participant-settings').open=true;
          return;
        }
        const options = tab==='files' ? {...types,...Object.fromEntries(Object.keys(overview.roles).map(key=>[`role:${key}`,roles[key]]))} : statuses;
        find('toolbar-filter').innerHTML = `<label class="sr-only" for="register-rows-filter">${tab==='files' ? 'Тип документа' : 'Результат сверки'}</label><select data-filter id="register-rows-filter"><option value="">${tab==='files' ? 'Все типы' : 'Все результаты'}</option>${Object.entries(options).map(([key,label])=>`<option value="${esc(key)}" ${key===filter ? 'selected' : ''}>${esc(label)}</option>`).join('')}</select>`;
        const settingsOpen = find('building-settings')?.open;
        report.innerHTML = `${tab==='map' ? sectionMap(overview)+processMap(processes) : ''}
          ${data.items.length ? (tab==='files' ? fileTable(data.items) : relationTable(data.items)) : `<div class="empty">${tab==='files' ? 'По этому фильтру файлов в реестре нет.' : 'В этом наборе нет прочитанных строк. Выберите раздел или запустите сверку PDF.'}</div>`}
          <div class="table-meta">${data.total} ${tab==='files' ? 'файлов' : 'строк'}<div class="pagination">
          <button type="button" data-register-page="-1" ${offset ? '' : 'disabled'}>Назад</button>
          <button type="button" data-register-page="1" ${data.next_offset===null ? 'disabled' : ''}>Далее</button></div></div>
          ${tab==='map' ? buildingSettings(overview) : ''}`;
        if (settingsOpen && find('building-settings')) find('building-settings').open = true;
      } catch (error) {
        if (job===generation && root.isConnected && (section || building || stage) && !tree.childElementCount) {
          stage = '';
          building = '';
          section = '';
          await render();
        } else if (job===generation && root.isConnected) {
          report.innerHTML = `<p class="empty" role="alert">${esc(error.message)}</p>`;
        }
      } finally {
        if (job===generation) report.removeAttribute('aria-busy');
      }
    }

    async function scan() {
      if (scanning) return;
      scanning = true;
      scanButton.disabled = true;
      const scope = section;
      const selectedBuilding = building;
      const selectedStage = stage;
      let total = 0, failures = 0;
      try {
        progress.textContent = `Читаем оригиналы PDF · ${[selectedStage,selectedBuilding,scope].filter(Boolean).join(' · ') || 'весь проект'}`;
        while (root.isConnected) {
          const batch = await writeCatalog('scan',{section:scope,building:selectedBuilding,stage:selectedStage,limit:4});
          total += batch.processed.length;
          failures += batch.processed.filter(row=>row.status!=='read').length;
          progress.textContent = batch.remaining ? `Проверено PDF ${total} · осталось ${batch.remaining}` : `Сверка завершена · обработано PDF ${total}${failures ? ` · ошибок ${failures}` : ''}`;
          if (!batch.remaining || !batch.processed.length) break;
        }
        await render();
      } catch (error) {
        progress.textContent = error.message;
      } finally {
        scanButton.disabled = false;
        scanning = false;
      }
    }

    async function saveBuilding(body, button) {
      button.disabled = true;
      try {
        await writeCatalog('building-folder',body);
        section=''; building=''; stage=''; offset=0;
        progress.textContent = body.building || body.stage ? 'Привязка папки сохранена' : 'Привязка папки снята';
        await render();
      } catch (error) {
        progress.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    }

    find('search').addEventListener('submit', event=>{event.preventDefault();query=queryBox.value;offset=0;void render();});
    root.addEventListener('submit', event=>{
      if (event.target.matches('[data-participant-form]')) {
        event.preventDefault();
        const button = event.submitter || event.target.querySelector('button');
        const assignment = Object.fromEntries(new FormData(event.target));
        assignment.revision = Number(assignment.revision);
        button.disabled = true;
        void writeCatalog('participants',assignment).then(result=>{
          progress.textContent = 'Участие сохранено';
          process=result.process;
          return render();
        }).catch(error=>{progress.textContent=error.message;}).finally(()=>{button.disabled=false;});
        return;
      }
      if (!event.target.matches('[data-building-form]')) return;
      event.preventDefault();
      const assignment = Object.fromEntries(new FormData(event.target));
      if (!assignment.building.trim() && !assignment.stage.trim()) {
        progress.textContent = 'Укажите этап или здание';
        return;
      }
      void saveBuilding(assignment,event.submitter || event.target.querySelector('button'));
    });
    root.addEventListener('change', event=>{
      if (event.target.matches('[data-filter]')) {filter=event.target.value;offset=0;void render();}
      if (event.target.matches('[data-process]')) {process=event.target.value;void render();}
      if (event.target.matches('[data-participant-form] [name=kind]')) {
        event.target.form.elements.organization.disabled=event.target.value!=='person';
      }
    });
    root.addEventListener('keydown', event=>{
      if (event.key==='Escape' && selectedIndex!==null && !statisticsDialog.open) {
        event.preventDefault();
        closeInspector(true);
      }
    });
    root.addEventListener('click', event=>{
      const button = event.target.closest('button');
      if (!button) {
        const row = event.target.closest('[data-row-index]');
        if (row && !event.target.closest('a')) showInspector(Number(row.dataset.rowIndex),false);
        return;
      }
      if (button.hasAttribute('data-row')) {showInspector(Number(button.dataset.row),event.detail===0);return;}
      if (button.hasAttribute('data-close-inspector')) {closeInspector(true);return;}
      if (button.hasAttribute('data-statistics')) {statisticsDialog.showModal();return;}
      if (button.hasAttribute('data-close-statistics')) {statisticsDialog.close();return;}
      if (button.hasAttribute('data-copy-path')) {
        const path = find('original-path');
        const status = find('copy-status');
        Promise.resolve().then(()=>navigator.clipboard.writeText(path.value))
          .then(()=>{status.textContent='Путь скопирован';})
          .catch(()=>{path.select();status.textContent='Путь выделен для копирования';});
        return;
      }
      const {tab:selected,type,mapSection,mapBuilding,mapStage,registerPage,editFolder,editStage,editBuilding,editSection,unlinkFolder} = button.dataset;
      if (button===scanButton) {void scan();return;}
      if (button.dataset.mapProcess) {tab='participants';process=button.dataset.mapProcess;void render();return;}
      if (button.dataset.editParticipant) {
        const row=participantItems.find(item=>item.id===button.dataset.editParticipant);
        if (!row) return;
        const form=find('participant-form');
        for (const [key,value] of Object.entries(row)) form.elements[key].value=value;
        form.elements.organization.disabled=row.kind!=='person';
        find('participant-scope').textContent=[row.stage,row.building,row.section].filter(Boolean).join(' · ') || 'Весь проект';
        find('participant-settings').open=true;
        form.elements.role.focus();
        return;
      }
      if (unlinkFolder) {void saveBuilding({folder:unlinkFolder,building:''},button);return;}
      if (editFolder) {
        const fields=find('building-form').elements;
        fields.folder.value=editFolder; fields.stage.value=editStage; fields.building.value=editBuilding; fields.section.value=editSection;
        fields.building.focus();
        return;
      }
      if (selected) {if (tab===selected) return;tab=selected;filter='';offset=0;}
      else if (type) {tab='files';filter=filter===type?'':type;offset=0;statisticsDialog.close();}
      else if (button.dataset.checkFilter) {
        filter=tab==='checks'&&filter===button.dataset.checkFilter?'':button.dataset.checkFilter;
        tab='checks';
        offset=0;
      }
      else if (mapSection!==undefined) {
        stage=mapStage || '';building=mapBuilding || '';section=mapSection;process='';offset=0;
        if (matchMedia('(max-width: 760px)').matches) find('scope-pane').open=false;
      }
      else if (registerPage) offset=Math.max(0,offset+Number(registerPage)*count);
      else return;
      void render();
    });
    await render();
  }
  window.UvyazkaFileRegister = {mount};
})();
