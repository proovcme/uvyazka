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
    let participantItems = [];
    root.innerHTML = `<form class="register-toolbar" role="search">
      <label>Этап<select data-stage aria-label="Этап реестра"></select></label>
      <label>Здание<select data-building aria-label="Здание реестра"></select></label>
      <label>Раздел<select data-section aria-label="Раздел реестра"></select></label>
      <label class="register-search">Поиск<input data-query type="search" maxlength="250" placeholder="Имя, шифр или номер листа"></label>
      <button class="source-button" type="submit">Найти</button>
      <button class="rvt-primary" type="button" data-scan>Сверить PDF</button>
    </form><p class="register-progress" data-progress aria-live="polite"></p>
    <div data-summary></div><div class="register-tabs" role="group" aria-label="Представления реестра"></div>
    <div data-result></div>`;
    const find = name => root.querySelector(`[data-${name}]`);
    const queryBox = find('query');
    const report = find('result');
    const stageMenu = find('stage');
    const buildingMenu = find('building');
    const sectionMenu = find('section');
    const progress = find('progress');
    const scanButton = find('scan');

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
        <div class="register-types">${Object.entries(data.types).map(([key,n])=>`<button type="button" class="register-type" data-type="${esc(key)}" aria-pressed="${tab==='files'&&filter===key}"><span>${esc(types[key])}</span><meter min="0" max="${Math.max(data.files,1)}" value="${n}" aria-label="${esc(types[key])}"></meter><strong>${n}</strong></button>`).join('')}</div>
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
      return `<div class="table-wrap"><table class="register-table"><thead><tr><th>Файл</th><th>Раздел</th><th>Тип</th><th>Ревизии и отметки</th><th>Оригинал</th></tr></thead><tbody>${items.map(row=>`<tr>
        <td><strong>${esc(shortName(row.path))}</strong><span class="register-path">${esc(row.path)}</span>${row.pdf_state ? `<small>${esc(pdfStates[row.pdf_state])}${row.stamped_sheets ? ` · ${row.stamped_sheets} листов со штампом` : ''}</small>` : ''}${row.pdf_reason ? `<small>${esc(row.pdf_reason)}</small>` : ''}</td>
        <td>${esc(row.section)}${row.stage || row.building ? `<small>${esc([row.stage,row.building].filter(Boolean).join(' · '))}</small>` : ''}</td><td>${esc(types[row.type])}<small>${row.size_bytes===null ? '—' : size(row.size_bytes)}</small>${row.roles.map(role=>`<small>${esc(roles[role])}</small>`).join('')}</td>
        <td>${row.revisions.length ? row.revisions.map(rev=>`<div>${rev.page ? pdfLink({...row,page:rev.page},`${revisions[rev.field]} ${rev.value}`) : esc(`${revisions[rev.field]} ${rev.value}`)}<small>${rev.page ? `Штамп PDF · стр. ${rev.page}` : 'Имя файла'}</small></div>`).join('') : '—'}</td>
        <td>${row.available ? `${row.type==='pdf'&&row.sha256 ? pdfLink(row,'Открыть PDF') : ''}<details><summary>Путь</summary><input class="register-original" aria-label="Путь к оригиналу" readonly value="${esc(row.original_path)}"></details>` : 'Недоступен'}</td></tr>`).join('')}</tbody></table></div>`;
    }

    function relationTable(items) {
      return `<div class="table-wrap"><table class="register-table register-links"><thead><tr><th>Ведомость</th><th>${tab==='map' ? 'Связь' : 'Лист по ведомости'}</th><th>Совпадение в реестре</th></tr></thead><tbody>${items.map(row=>`<tr>
        <td>${sourceCard(row.source,true)}</td>
        <td>${tab==='map' ? `<small>${esc(relations[row.relation])}</small>` : ''}<strong>${esc(row.key || row.literal)}</strong> ${esc(row.title)}${row.key && row.key!==row.literal ? `<small>В ведомости ${esc(row.literal)}</small>` : ''}${row.note ? `<small>${esc(row.note)}</small>` : ''}</td>
        <td><span class="register-status ${esc(row.status)}">${esc(statuses[row.status])}</span>${row.targets.map(target=>sourceCard(target)).join('')}${row.target_count>row.targets.length ? `<small>Ещё ${row.target_count-row.targets.length} в реестре</small>` : ''}</td></tr>`).join('')}</tbody></table></div>`;
    }

    function sectionMap(data) {
      const links = data.section_links.map(link=>`<li>${node(link.source_stage,link.source_building,link.source)}
        <span>${esc(relations[link.relation])} · ${link.count} →</span>${node(link.target_stage,link.target_building,link.target)}</li>`).join('');
      function node(phase, name, mark) {
        return `<button type="button" data-map-stage="${esc(phase || commonStage)}" data-map-building="${esc(name || commonBuilding)}" data-map-section="${esc(mark)}">${esc([phase,name,mark].filter(Boolean).join(' · '))}</button>`;
      }
      const phases = data.stages.filter(phase=>(!stage || phase.name===stage) && (!building || phase.buildings.some(group=>group.name===building)));
      const showPhase = data.stages.some(phase=>phase.name!==commonStage);
      function buildingMap(group, phase) {
        return `<div>
          <button type="button" data-map-stage="${esc(phase)}" data-map-building="${esc(group.name)}" data-map-section="" aria-pressed="${stage===phase&&building===group.name&&!section}"><strong>${esc(group.name)}</strong> · ${group.files} файлов</button>
          <div class="register-branches">${Object.entries(group.sections).sort(([a],[b])=>a.localeCompare(b,'ru')).map(([mark,total])=>{
            const s = (stage===phase&&building===group.name || phases.length===1&&phases[0].buildings.length===1) && data.sections.find(item=>item.name===mark);
            return `<button type="button" data-map-stage="${esc(phase)}" data-map-building="${esc(group.name)}" data-map-section="${esc(mark)}" aria-pressed="${stage===phase&&building===group.name&&section===mark}">
              <strong>${esc(mark)}</strong><small>${total} файлов${s?.missing ? ` · ${s.missing} без совпадения` : ''}</small></button>`;
          }).join('')}</div></div>`;
      }
      return `<div class="register-map" aria-label="Этапы, здания и разделы проекта">
        <button type="button" data-map-section="" data-map-building="" data-map-stage="" aria-pressed="${!section&&!building&&!stage}">Весь проект</button>
        <div class="register-building-groups">${phases.map(phase=>`<div class="register-stage-group">
          ${showPhase ? `<button type="button" data-map-stage="${esc(phase.name)}" data-map-building="" data-map-section="" aria-pressed="${stage===phase.name&&!building&&!section}"><strong>${esc(phase.name)}</strong> · ${phase.files} файлов</button>` : ''}
          <div class="register-building-groups">${phase.buildings.filter(group=>!building || group.name===building).map(group=>buildingMap(group,phase.name)).join('')}</div></div>`).join('')}</div></div>
        ${links ? `<details class="register-section-links" ${section?'open':''}><summary>Связи между разделами по шифру</summary><ul>${links}</ul></details>` : ''}
        <details class="register-building-settings" data-building-settings>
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
      try {
        const scope = {section,building,stage};
        const [overview,data,processes] = await Promise.all([
          request('view',scope),
          tab==='participants' ? request('participants',{...scope,process}) : request('view',{...scope,kind,offset,limit:count,q:query,type:filter}),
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
        stageMenu.innerHTML = '<option value="">Все этапы</option>' + overview.stages.map(item=>`<option value="${esc(item.name)}">${esc(item.name)} · ${item.files}</option>`).join('');
        stageMenu.value=stage;
        buildingMenu.innerHTML = '<option value="">Все здания</option>' + overview.buildings.map(item=>`<option value="${esc(item.name)}">${esc(item.name)} · ${item.files}</option>`).join('');
        buildingMenu.value=building;
        sectionMenu.innerHTML = '<option value="">Все разделы</option>' + overview.sections.map(s=>`<option value="${esc(s.name)}">${esc(s.name)} · ${s.files}</option>`).join('');
        sectionMenu.value=section;
        queryBox.placeholder = tab==='participants' ? 'Процесс, роль, имя или организация' : 'Имя, шифр или номер листа';
        find('summary').innerHTML = summaryMarkup(overview);
        root.querySelector('.register-tabs').innerHTML = Object.entries(tabs).map(([key,label])=>`<button type="button" data-tab="${key}" aria-pressed="${tab===key}">${label}</button>`).join('');
        if (tab==='participants') {
          participantItems = data.items;
          const settingsOpen = find('participant-settings')?.open;
          report.innerHTML = participantsMarkup(data);
          if (settingsOpen) find('participant-settings').open=true;
          return;
        }
        const options = tab==='files' ? {...types,...Object.fromEntries(Object.keys(overview.roles).map(key=>[`role:${key}`,roles[key]]))} : statuses;
        const settingsOpen = find('building-settings')?.open;
        report.innerHTML = `${tab==='map' ? sectionMap(overview)+processMap(processes) : ''}<div class="register-filter"><label>${tab==='files' ? 'Тип документа' : 'Результат сверки'} <select data-filter><option value="">Все</option>${Object.entries(options).map(([key,label])=>`<option value="${key}" ${key===filter ? 'selected' : ''}>${esc(label)}</option>`).join('')}</select></label>
          ${tab==='files' ? '' : '<small>Сверка по прочитанным штампам и именам файлов. Статус выпуска требует подтверждения.</small>'}</div>
          ${data.items.length ? (tab==='files' ? fileTable(data.items) : relationTable(data.items)) : `<div class="empty">${tab==='files' ? 'По этому фильтру файлов в реестре нет.' : 'В этом наборе нет прочитанных строк. Выберите раздел или запустите сверку PDF.'}</div>`}
          <div class="table-meta">${data.total} ${tab==='files' ? 'файлов' : 'строк'}<div class="pagination">
          <button type="button" data-register-page="-1" ${offset ? '' : 'disabled'}>Назад</button>
          <button type="button" data-register-page="1" ${data.next_offset===null ? 'disabled' : ''}>Далее</button></div></div>`;
        if (settingsOpen && find('building-settings')) find('building-settings').open = true;
      } catch (error) {
        if (job===generation && root.isConnected && (section || building || stage) && !sectionMenu.options.length) {
          stage = '';
          building = '';
          section = '';
          await render();
        } else if (job===generation && root.isConnected) {
          report.innerHTML = `<p class="empty" role="alert">${esc(error.message)}</p>`;
        }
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

    root.querySelector('form').addEventListener('submit', event=>{event.preventDefault();query=queryBox.value;offset=0;void render();});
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
      if (event.target===stageMenu) {stage=stageMenu.value;building='';section='';filter='';process='';offset=0;void render();}
      if (event.target===buildingMenu) {building=buildingMenu.value;section='';filter='';process='';offset=0;void render();}
      if (event.target===sectionMenu) {section=sectionMenu.value;filter='';process='';offset=0;void render();}
      if (event.target.matches('[data-filter]')) {filter=event.target.value;offset=0;void render();}
      if (event.target.matches('[data-process]')) {process=event.target.value;void render();}
      if (event.target.matches('[data-participant-form] [name=kind]')) {
        event.target.form.elements.organization.disabled=event.target.value!=='person';
      }
    });
    root.addEventListener('click', event=>{
      const button = event.target.closest('button');
      if (!button) return;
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
      if (selected) {tab=selected;filter='';offset=0;}
      else if (type) {tab='files';filter=filter===type?'':type;offset=0;}
      else if (mapSection!==undefined) {stage=mapStage || '';building=mapBuilding || '';section=mapSection;filter='';offset=0;}
      else if (registerPage) offset=Math.max(0,offset+Number(registerPage)*count);
      else return;
      void render();
    });
    await render();
  }
  window.UvyazkaFileRegister = {mount};
})();
