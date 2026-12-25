const $ = s => document.querySelector(s);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const groupNames = {tep:'ТЭП',rooms:'Помещения',capacity:'ТУ и мощности',quantities:'Объёмы',finance:'Финансы',organization:'Организация'};
const statusNames = {matches:'Совпадает',question:'Нужна сверка',not_comparable:'Недостаточно данных',needs_review:'Нужно пересмотреть'};
const processingNames = {uploaded_rvt:'Загружен RVT',text_indexed:'Текст извлечён',pending:'Ожидает обработки',unsupported:'Нужен отдельный читатель',source_missing:'Источник отсутствует',parse_failed:'Ошибка чтения',empty_text:'Нет извлечённого текста'};
const freshnessNames = {snapshot_metadata_matches:'Размер и время файла совпадают со снимком',content_hash_matches:'Содержимое совпадает по хешу',historical_snapshot:'Сохранённая прежняя версия',stale_version:'Версия источника изменилась',needs_refresh:'Нужно обновить источник',source_unavailable:'Источник недоступен'};
const unitNames = {h:'ч',min:'мин',s:'с',Ah:'А·ч',mAh:'мА·ч',A:'А',mA:'мА',V:'В',kV:'кВ',Wh:'Вт·ч',kWh:'кВт·ч',m:'м',mm:'мм',cm:'см',km:'км',m2:'м²',m3:'м³',ha:'га',kg:'кг',t:'т',piece:'шт.',kW:'кВт',W:'Вт','m3/day':'м³/сут','l/s':'л/с','10 m2':'10 м²','1000 m2':'1000 м²','100 m3':'100 м³'};
function unit(value) { return unitNames[value] || value; }
function basis(value) { return ({same_scope:'Одна область измерения',site_boundary:'В границах участка',net:'Чистый объём',supply:'Объём поставки'})[value] || value; }
function explanation(c) {
  if (c.status === 'needs_review') return 'Изменилось исходное наблюдение или его источник. Сопоставление нужно проверить заново.';
  const exact = {'Compared with explicit units and semantic scope. This is not engineering acceptance.':'Сопоставлены значения с одинаковой областью измерения и приведёнными единицами. Результат требует инженерной проверки.','Different material/size/specification':'Различаются материал, размер или спецификация.','Missing value is not zero':'Одно из значений отсутствует. Пропуск нельзя считать нулём.','Units need an explicit compatible conversion':'Нужно проверить единицы и задать допустимое преобразование.'};
  if (exact[c.explanation]) return exact[c.explanation];
  const fields = {entity:'объект измерения',property:'свойство',basis:'основание измерения',revision_set:'набор ревизий'};
  for (const [key,name] of Object.entries(fields)) {
    if (c.explanation === 'Missing semantic field: ' + key) return 'Не указано: ' + name + '.';
    if (c.explanation === 'Different ' + key) return 'Различается ' + name + '.';
  }
  return c.explanation;
}
function locatorName(l) {
  if (l.kind === 'pdf_page') return 'Страница PDF: ' + l.pdf_page;
  if (l.kind === 'excel_row') return `Лист «${l.sheet}», строка ${l.row}, ячейки: ${(l.cells || []).map(c=>c.cell).join(', ')}`;
  if (l.kind === 'docx_paragraph') return 'Абзац документа: ' + l.paragraph;
  if (l.kind === 'docx_table_row') return `Таблица ${l.table}, строка ${l.row}`;
  if (l.kind === 'docx_textbox') return 'Текстовое поле DOCX: ' + l.textbox;
  return 'Строка: ' + (l.line || l.row || '—');
}
let current = '', projects = [], facts = [], checks = [], status = {}, summary = {}, view = 'home', offset = 0, timer;
let analyticsProject='';
const teamScreens = new Set(['home','events','site-plan','participants','work','registers','sharing','search','calendar']);
const screenGroups = [
  ['Проект', [
    ['home','Главная','Объекты, этапы, ПД, модели, команда и переписка.'],
    ['events','Лента событий','История поручений, переписка, документы, замечания и обсуждение проекта.'],
    ['site-plan','Генплан','Выберите позицию на чертеже, чтобы открыть документацию и посмотреть участников работ.'],
    ['participants','Участники','Организации и специалисты по направлениям работ.'],
    ['sharing','Совместная работа','Доступ к проекту, участники и история действий.'],
    ['calendar','Календарь совещаний','Время московское. Приглашения и плановые встречи не подтверждают участие.'],
    ['work','Дела и совещания','Поручения, встречи, протоколы и принятые решения.'],
    ['finance','Финансы','Бюджет, его исполнение и наблюдения из документов.'],
    ['search','Поиск в проекте','Поиск по документам и фрагментам с переходом к источнику.'],
  ]],
  ['Документы и реестры', [
    ['documents','Документы','Архив файлов, дерево проекта и карточки источников.'],
    ['registers','Реестры','Конструктор колонок, группировка, фильтры и экспорт в Excel.'],
    ['structure','Листы и таблицы','Чтение таблиц, сверка ячеек и расчёты по источникам.'],
    ['measurements','Лист и измерения','PDF, виды, масштаб, длины, площади и история замеров.'],
    ['specifications','Спецификации','Редактор таблиц и связи с исходными данными.'],
  ]],
  ['Модели и координация', [
    ['viewer','3D-вьювер','Модели, свойства, инженерные связи, DWG и DXF.'],
    ['models','Данные моделей','Поиск по параметрам, видам и таблицам исходных моделей.'],
    ['coordination','Увязка разделов','Сохранённые проверки, расхождения и вопросы к данным.'],
    ['rvt','Обработка RVT','Загрузка, отчёт извлечения и переход к результатам в 3D.'],
  ]],
  ['Календарное планирование', [
    ['schedule','График','Планы из Microsoft Project, даты, вехи и предшественники.'],
  ]],
  ['Показатели', [
    ['overview','Обзор показателей','Состав проекта, полнота чтения и основные показатели.'],
    ['tep','ТЭП','Площади, объёмы и другие показатели по исходным документам.'],
    ['facts','Записанные показатели','Наблюдения, единицы, основания и исходные документы.'],
    ['summary','Найденные данные','Числовые фрагменты из документов для последующей сверки.'],
    ['rooms','Помещения','Наблюдения по помещениям с привязкой к источникам.'],
    ['capacity','ТУ и мощности','Выданные условия, нагрузки и мощности из документов.'],
    ['quantities','Объёмы и материалы','Наблюдения и найденные значения по работам и материалам.'],
    ['checks','Сопоставления','Сохранённые сверки значений и исходные наблюдения.'],
  ]],
  ['Справочники и управление', [
    ['norms','Поиск норм','Нормативная библиотека, редакции и актуальность.'],
    ['equipment','Каталог оборудования','Поиск по каталогам производителей и карточкам изделий.'],
    ['intake','Приём проектов','Папка или ZIP, источники и состояние обработки.'],
    ['portfolio','Управление проектами','Открытие, архивирование и восстановление проектов.'],
  ]],
];
const screens = new Map(screenGroups.flatMap(([,items])=>items).map(([id,title,description])=>[id,{title,description}]));
screens.set('map',{title:'Карта экранов',description:'Рабочие разделы и инструменты Увязки.'});
const globalScreens = new Set(['map','norms','equipment','intake','portfolio']);
const primaryRoutes = ['home','events','site-plan','participants','work','calendar','finance','search','sharing','portfolio','map'];
const headerRoutes = ['documents','registers','viewer','schedule'];
const analyticsRoutes = new Set(['overview','tep','facts','summary','rooms','capacity','quantities','checks']);
const financeRegisters = ['contract-totals','budget','budget-execution'];
let routeRevision = 0;
function viewerUrl() {
  const params = new URLSearchParams();
  if(current) params.set('project',current);
  const scope = new URLSearchParams(location.search);
  for (const key of ['register_view','register_stage','register_building','register_section','register_process']) {
    if(scope.has(key)) params.set(key,scope.get(key));
  }
  return '/simulation/'+(params.size?'?'+params:'');
}
function measurementUrl() {
  return '/measurements/'+(current?'?'+new URLSearchParams({project:current}):'');
}
function screenHref(id) {
  if(id==='viewer')return viewerUrl();
  if(id==='measurements')return measurementUrl();
  return '#'+id;
}
function updateProjectBar() {
  document.querySelectorAll('.project-bar-nav [data-screen]').forEach(link=>{
    const id = link.dataset.screen;
    link.hidden = window.uvTeam ? !teamScreens.has(id) : !current && !globalScreens.has(id);
    link.href = screenHref(id);
    if(view===id)link.setAttribute('aria-current','page');
    else link.removeAttribute('aria-current');
  });
}
function showProjectName(name) {
  const label = $('#project-name');
  label.textContent = name;
  label.title = name;
  document.title = name+' — Увязка';
}
window.addEventListener('uvyazka-document-scope',updateProjectBar);
function url(path) { const u = new URL(path, location.origin); u.searchParams.set('project_id', current); return u.pathname + u.search; }
async function api(path) { const r = await fetch(path === '/api/projects' ? path : url(path)); const d = await r.json(); if (!r.ok) throw Error(d.error); return d; }
function badge(s) { return `<span class="badge ${esc(s)}">${esc(statusNames[s] || s)}</span>`; }
function number(value) { if (value == null) return '—'; return typeof value === 'object' ? esc(JSON.stringify(value)) : esc(value); }
function sourceButton(f) { return `<button class="source-button" data-fact="${esc(f.id)}">Источник ↗</button>`; }
function panel(title, content) { return `<section class="panel"><div class="panel-head"><h2>${esc(title)}</h2></div>${content}</section>`; }
function factTable(items) { return items.length ? `<div class="table-wrap"><table><thead><tr><th>Показатель</th><th>Значение</th><th>Основание</th><th>Источник</th></tr></thead><tbody>${items.map(f => `<tr><td class="fact-name">${esc(f.name)}<span class="fact-id">${esc(f.id)} · ${esc(groupNames[f.group] || f.group)}</span></td><td class="num">${number(f.value)} ${esc(unit(f.unit))}</td><td class="basis">${esc(basis(f.basis))}</td><td>${sourceButton(f)}</td></tr>`).join('')}</tbody></table></div>` : '<div class="empty">В этой выборке наблюдений пока нет.</div>'; }
function issueList(items) { return items.map(c => `<article class="issue-card">${c.category ? `<span class="badge ${esc(c.category)}">${esc(({match:'Совпадает',discrepancy:'Расхождение',question:'Вопрос',unchecked:'Не проверено'})[c.category])}</span>` : badge(c.status)}<h3>${esc(c.title)}</h3><p>${esc(explanation(c))}</p>${c.difference !== undefined ? `<p>Разница: ${esc(c.difference)} ${esc(unit(c.base_unit || ""))}</p>` : ''}${c.fact_ids.map(id => `<button class="source-button" data-fact="${esc(id)}">${esc(id)} ↗</button>`).join(' · ')}</article>`).join('') || '<div class="empty">Нет сохранённых сопоставлений.</div>'; }
function candidateTable(items){return items.length?`<div class="table-wrap"><table><thead><tr><th>Найдено в источнике</th><th>Значение</th><th>Единица</th><th>Источник</th></tr></thead><tbody>${items.map(c=>`<tr><td class="fact-name">${esc(c.label||c.excerpt.slice(0,140))}<span class="fact-id">Автоматический кандидат · ${esc(c.relative_path)}</span></td><td class="num">${esc(c.raw_value)}</td><td>${esc(c.raw_unit)}</td><td><button class="source-button" data-source="${esc(JSON.stringify(c.source))}">${esc(locatorName(c.locator))} ↗</button></td></tr>`).join('')}</tbody></table></div>`:'<div class="empty">В этой выборке числовых кандидатов нет. Тексты доступны в документах и поиске.</div>';}
async function loadAutomaticData(){
  const target=$('#automatic-data');if(!target)return;const project=current,selectedOffset=offset,q=$('#query')?.value||'',group=$('#automatic-group')?.value||target.dataset.group||'';
  const data=await api('/api/summary?'+new URLSearchParams({q,group,offset,limit:30}));
  if(project!==current||!target.isConnected||selectedOffset!==offset||q!==($('#query')?.value||'')||group!==($('#automatic-group')?.value||target.dataset.group||''))return;
  target.innerHTML=candidateTable(data.items)+`<div class="table-meta">Найдено: ${data.total}<div class="pagination"><button data-automatic-page="prev" ${offset?'':'disabled'}>Назад</button><button data-automatic-page="next" ${data.next_offset===null?'disabled':''}>Далее</button></div></div>`;
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-automatic-page]');if(!b)return;offset=Math.max(0,offset+(b.dataset.automaticPage==='next'?30:-30));loadAutomaticData().catch(showError);});
function filterBar(placeholder) { return `<div class="toolbar"><label class="search"><span class="sr-only">Поиск</span><input id="query" placeholder="${esc(placeholder)}" aria-label="Поиск"></label></div>`; }
async function loadProject(id) {
  const previousProject=current;
  current = id;
  const u = new URL(location.href); u.searchParams.set('project', id);
  if(previousProject&&previousProject!==id){
    for (const key of [...u.searchParams.keys()]) if(key!=='project')u.searchParams.delete(key);
  }
  history.replaceState(null, '', u);
  $('#project-select').value = id;
  showProjectName(projects.find(project=>project.id===id)?.name || id);
  if(analyticsProject!==id)$('#snapshot').textContent='';
  await route();
}
async function loadAnalytics(revision) {
  if(analyticsProject===current)return true;
  const project=current;
  const data = await Promise.all([api('/api/status'),api('/api/facts'),api('/api/checks'),api('/api/summary')]);
  if(revision!==routeRevision)return false;
  analyticsProject=project;
  [status,{facts},{checks},summary] = data;
  $('#snapshot').textContent = new Date(status.snapshot.snapshot_created).toLocaleString('ru-RU');
  $('#coverage').textContent = `Автоматически найдено числовых фрагментов: ${summary.state?.candidate_count ?? 0}. Записанных наблюдений: ${facts.length}. Смысл, повторы и действующие ревизии требуют проверки.`;
  return true;
}
function openProjectHome(id) {
  history.replaceState(null,'','#home');
  return loadProject(id);
}
function renderNavigation() {
  const nav = $('#navigation');
  const available = id => window.uvTeam ? teamScreens.has(id) : current || globalScreens.has(id);
  const primary = primaryRoutes.filter(available);
  if(window.uvTeam)primary.push('registers');
  const options = ids => ids.map(id=>`<option value="${id}">${esc(screens.get(id).title)}</option>`).join('');
  const links = ids => ids.map(id=>
    `<a href="${esc(screenHref(id))}" class="nav-item${id===view?' active':''}"${id===view?' aria-current="page"':''}>${esc(screens.get(id).title)}</a>`).join('');
  const groups = screenGroups.slice(1).map(([name,items])=>[name,items.map(([id])=>id).filter(id=>available(id)&&!primary.includes(id))]);
  const extraGroups = groups.map(([name,ids])=>[name,ids.filter(id=>!headerRoutes.includes(id))]);
  const expanded = extraGroups.some(([,ids])=>ids.includes(view));
  nav.innerHTML = links(primary) + `<details class="project-tools"${expanded?' open':''}>
    <summary>Все разделы</summary>${extraGroups.filter(([,ids])=>ids.length).map(([name,ids])=>
      `<div class="project-tool-group"><span>${esc(name)}</span>${links(ids)}</div>`).join('')}</details>`;
  $('#section-select').innerHTML = '<option value="" disabled>Раздел проекта</option>' + options(primary) +
    groups.filter(([,ids])=>ids.length).map(([name,ids])=>`<optgroup label="${esc(name)}">${options(ids)}</optgroup>`).join('');
  $('#section-select').value = view;
  if(window.uvTeam) nav.querySelector('.project-tools').hidden=true;
}
function renderScreenMap(host) {
  const groups = screenGroups.map(([name,items])=>{
    const links = items.map(([id,title,description])=>{
      const label = `<span><strong>${esc(title)}</strong><small>${esc(description)}</small></span>`;
      return `<li>${current || globalScreens.has(id)
        ? `<a href="${esc(screenHref(id))}">${label}<span aria-hidden="true">→</span></a>`
        : `<span class="screen-map-unavailable">${label}</span>`}</li>`;
    }).join('');
    return `<section class="project-home-card screen-map-group"><h2>${esc(name)}</h2><ul>${links}</ul></section>`;
  }).join('');
  host.innerHTML = `${current?'':'<p class="screen-map-note">Для рабочих разделов нужен активный проект. <a href="#intake">Добавить проект →</a></p>'}
    <div class="screen-map-grid">${groups}</div>`;
}
async function route() {
  const revision = ++routeRevision;
  clearTimeout(timer);
  $('#detail').close();
  view = ['','#content'].includes(location.hash) ? 'home' : location.hash.slice(1);
  if (view==='registry') view='documents';
  if (view==='simulation') view='schedule';
  if (!screens.has(view)) view = 'home';
  if(window.uvTeam&&!teamScreens.has(view))view='home';
  if (!current && !globalScreens.has(view)) view = 'intake';
  if (['viewer','measurements'].includes(view)) { location.replace(screenHref(view)); return; }
  offset = 0;
  document.body.dataset.view = view;
  updateProjectBar();
  $('#snapshot').hidden = !analyticsRoutes.has(view);
  $('#page-title').textContent = view==='home' ? $('#project-name').textContent : screens.get(view).title;
  $('.heading p').textContent = screens.get(view).description;
  $('.heading p').hidden = ['home','documents','registers','finance'].includes(view);
  $('main footer').hidden = !analyticsRoutes.has(view);
  renderNavigation();
  $('.coverage-note').hidden = true;
  const host = document.createElement('div');
  host.innerHTML = '<p class="loading" role="status">Открываем раздел…</p>';
  const target = $('#view');
  target.removeAttribute('role');
  target.replaceChildren(host);
  try { await renderScreen(host,revision); }
  catch(error) { if(host.isConnected)showError(error); }
}
async function renderScreen(host, revision) {
  if(['events','site-plan','participants','sharing'].includes(view)){
    const module = await import(view==='sharing'?'/sharing.js':'/project-diagrams.js');
    if(host.isConnected)await module.mount(host,current,view);
    return;
  }
  if(view==='map'){renderScreenMap(host);return;}
  if(view==='schedule'){await window.UvyazkaProjectSchedule.mount(host,current);return;}
  if(view==='intake'){await window.UvyazkaIntake.mount(host,{projectsChanged:refreshProjects,openProject:async id=>{await refreshProjects(true);await openProjectHome(id);}});return;}
  if(analyticsRoutes.has(view)){
    host.innerHTML = '<p class="loading" role="status">Читаем показатели проекта…</p>';
    if(!await loadAnalytics(revision)||!host.isConnected)return;
    $('.coverage-note').hidden = false;
  }
  if(view==='home'||view==='finance'){
    host.innerHTML = '<p class="loading" role="status">Читаем реестры проекта…</p>';
    const {registers} = await api('/api/project-registers/list');
    if(!host.isConnected)return;
    if(view==='home'){
      await window.UvyazkaProjectHome.mount(host,current,registers);
      return;
    }
    const financial = financeRegisters.map(id=>registers.find(register=>register.id===id)).filter(Boolean);
    if(financial.length){
      await window.UvyazkaProjectRegisters.mount(host,current,{registers:financial});
      return;
    }
    if(!await loadAnalytics(revision)||!host.isConnected)return;
  }
  if(view==='calendar'){await window.UvyazkaCalendar.mount(host,current);return;}
  if(view==='work'){
    await window.UvyazkaMeetingWork.mount(host,current);
    return;
  }
  if(view==='documents'){
    await window.UvyazkaFileRegister.mount(host,current);
    return;
  }
  if(view==='registers'){
    await window.UvyazkaProjectRegisters.mount(host,current);
    return;
  }
  if(view==='specifications'){
    const project=current;
    const {mount}=await import('/simulation/assets/specification-editor.js');
    if(host.isConnected)await mount(host,project);
    return;
  }
  if(view==='models'){window.UvyazkaModelData.mount(host,current);return;}
  if(view==='norms'){await window.UvyazkaNorms.mount(host,current);return;}
  if(view==='equipment'){await window.UvyazkaEquipment.mount(host);return;}
  if(view==='search'){await window.UvyazkaSearch.mount(host,current);return;}
  if(view==='structure'){await window.UvyazkaStructure.mount(host,current);return;}
  if(view==='rvt'){await window.UvyazkaRvt.mount(current,host);return;}
  if (view === 'portfolio') {
    await window.UvyazkaProjectManagement.mount(host,{openProject:openProjectHome,projectsChanged:refreshProjectDirectory});
    return;
  }
  if(view==='summary'){
    host.innerHTML=panel('Числовые данные из документов',`<div class="detail-info"><p>Автоматически найденные фрагменты с единицами и значения в строках таблиц. Группы предварительные; повторы, смысл и ревизии разбирает модель.</p><p>Обработано блоков: ${summary.state?.indexed_blocks||0} / ${summary.state?.total_blocks||0}. Блоков с ограниченной выдачей: ${summary.state?.truncated_blocks||0}.</p></div>`+filterBar('Название, система или контекст…')+`<label class="detail-info">Группа <select id="automatic-group"><option value="">Все</option><option value="tep">ТЭП и геометрия</option><option value="capacity">Мощности и нагрузки</option><option value="finance">Финансы</option><option value="quantities">Материалы и работы</option><option value="other">Прочие</option></select></label><div id="automatic-data"></div>`);
    $('#query').addEventListener('input',()=>{clearTimeout(timer);offset=0;timer=setTimeout(()=>loadAutomaticData().catch(showError),250);});
    $('#automatic-group').onchange=()=>{offset=0;loadAutomaticData().catch(showError);};
    await loadAutomaticData();return;
  }
  if (view === 'overview') {
    const count=status.counts, automatic=summary.state||{};
    host.innerHTML=`<div class="kpis">${[[count.documents,'Файлов в составе'],[count.pages,'Страниц / блоков'],[automatic.candidate_count||0,'Найденных числовых фрагментов'],[facts.length,'Записанных наблюдений']].map(([n,t])=>`<div class="kpi"><span class="kpi-label">${t}</span><strong class="kpi-value">${n}</strong></div>`).join('')}</div>`+
      panel('Данные из источников',`<div class="detail-info"><p>Автоподготовка: ${automatic.indexed_blocks||0} / ${automatic.total_blocks||0} блоков. Найденные значения ещё требуют проверки смысла, повторов и ревизий.</p><a class="rvt-primary" href="#summary">Все найденные данные →</a></div>`+candidateTable(summary.highlights||[]))+
      panel('Записанные основные показатели',factTable(facts.filter(f=>f.group==='tep').slice(0,16)))+
      panel('Состав проекта',`<div class="detail-info">${Object.entries(summary.inventory?.folders||{}).map(([name,n])=>`<p>${esc(name)}: ${n} файлов</p>`).join('')}<p>${Object.entries(summary.inventory?.formats||{}).map(([name,n])=>`${esc(name)}: ${n}`).join(' · ')}</p><a class="source-button" href="#documents">Открыть документы →</a></div>`)+
      panel('Покрытие чтения',`<div class="detail-info">${Object.entries(status.coverage).map(([key,n])=>`<p>${esc(processingNames[key]||key)}: ${n}</p>`).join('')}<p>Сохранённых сопоставлений: ${count.checks}. Чтение текста и подготовка числовых кандидатов не подтверждают инженерную согласованность.</p></div>`)+
      ['discrepancy','question','unchecked'].map(category=>panel(({discrepancy:'Расхождения в сопоставленных данных',question:'Вопросы к данным',unchecked:'Ещё не проверено'})[category],issueList(checks.filter(c=>c.category===category)))).join('');return;
  }
  if (view === 'coordination') {
    const data = await api('/api/coordination/audits'); if(!host.isConnected)return;
    if (!data.items.length) { host.innerHTML = panel('Общая согласованность проекта', '<div class="detail-info"><p>Проверок пока нет. Для проверки согласованности нужны объекты, требования и ссылки на исходные документы.</p><a href="#registers">Реестры →</a> · <a href="#documents">Документы →</a></div>'); return; }
    const audit = data.items.at(-1); host.innerHTML = panel('Покрытие проверки', `<div class="detail-info"><p>Ревизия графа: ${audit.revision}. Объектов: ${audit.entity_count}. Пунктов: ${audit.issue_count}. Расхождений: ${audit.finding_counts.discrepancy}; вопросов: ${audit.finding_counts.question}; непроверенный объём: ${audit.finding_counts.unchecked}.</p><p>Рассмотрено документов из заданного состава: ${audit.coverage.reviewed_expected_documents} / ${audit.coverage.expected_documents}.</p><p>Разделы, ожидающие разбора: ${esc(audit.coverage.missing_disciplines.join(', ') || 'В заданном составе отсутствуют')}.</p><p>${esc(audit.interpretation)}</p><p>Проверка относится к переданным данным. Полнота проекта не подтверждена.</p></div>`) + panel('Результаты проверки', '<label>Показать <select id="finding-category"><option value="">Все пункты</option value="discrepancy">Расхождения</option><option value="question">Вопросы</option><option value="unchecked">Непроверенный объём</option></select></label><p>Пункты отчёта не являются автоматически подтверждёнными ошибками проекта.</p><div id="coordination-issues"></div>');
    $('#coordination-issues').dataset.audit = audit.audit_id; offset=0; $('#finding-category').onchange=()=>{offset=0;loadCoordinationIssues().catch(showError);}; await loadCoordinationIssues(); return;
  }
  if (view === 'checks') { host.innerHTML = panel('Сохранённые сопоставления', issueList(checks)); return; }
  const selected = facts.filter(f => view === 'facts' || f.group === view);
  const withAutomatic=['tep','capacity','quantities','finance'].includes(view);
  const notice = view==='finance' ? '<p class="detail-info">Бюджет проекта ещё не заведён. Ниже финансовые наблюдения из документов.</p>' : '';
  host.innerHTML = panel(view==='finance'?'Финансовые наблюдения':screens.get(view).title, notice + filterBar('Название, номер или значение…') + '<div id="facts-table">' + factTable(selected) + '</div>')+(withAutomatic?panel('Автоматически найдено в документах','<div class="detail-info">Группа предварительная. Смысл, повторы и версии требуют проверки.</div><div id="automatic-data" data-group="'+view+'"></div>'):'');
  $('#query').addEventListener('input', e => { const q = e.target.value.toLowerCase(); $('#facts-table').innerHTML = factTable(selected.filter(f => `${f.id} ${f.name} ${f.value}`.toLowerCase().includes(q)));if(withAutomatic){clearTimeout(timer);offset=0;timer=setTimeout(()=>loadAutomaticData().catch(showError),250);} });
  if(withAutomatic)await loadAutomaticData();
}
function show(content) { $('#detail-body').innerHTML = content; if (!$('#detail').open) $('#detail').showModal(); }
function openFact(id) {
  const f = facts.find(item => item.id === id); if (!f) return;
  show(`<h2 id="detail-title">${esc(f.name)}</h2><div class="detail-value">${number(f.value)} <small>${esc(unit(f.unit))}</small></div><p>${esc(basis(f.basis))}</p><div class="detail-info">Наблюдение из источника · ревизия ${f.revision}. Инженерно не принято.${Object.values(f.source_freshness).some(s => !['snapshot_metadata_matches','content_hash_matches'].includes(s)) ? '<p>Проверьте доступность и версию источника.</p>' : ''}</div><h3>Источники</h3>${f.sources.map(s => {
    const pdf = s.pdf_page ? '/api/pdf?' + new URLSearchParams({project_id:current,doc_id:s.doc_id,sha256:s.sha256}) + '#page='+s.pdf_page : '';
    return `<div class="source-item"><strong>${esc(s.document_name||s.doc_id)}</strong> · страница/блок ${esc(s.page_number)}
      <div><button class="source-button" data-source="${esc(JSON.stringify(s))}">Показать данные</button>${pdf?` <a href="${esc(pdf)}" target="_blank" rel="noopener">Открыть PDF, стр. ${esc(s.pdf_page)}</a>`:''}</div></div>`;
  }).join('')}<div id="source-preview"></div>`);
}
async function openSource(s, nextOffset = 0) {
  if (!$('#detail').open) show(`<h2 id="detail-title">Источник</h2><div id="source-preview"></div>`);
  if (!$('#source-preview')) $('#detail-body').insertAdjacentHTML('beforeend', '<div id="source-preview"></div>');
  const key = current, target = $('#source-preview'); target.innerHTML = '<p>Читаем источник…</p>';
  try {
    const parser = s.parser_revision ? '&parser_revision=' + encodeURIComponent(s.parser_revision) : '';
    const data = await api(`/api/source?doc_id=${encodeURIComponent(s.doc_id)}&sha256=${encodeURIComponent(s.sha256)}&page=${s.page_number}&offset=${nextOffset}${parser}`); if (key !== current || !target.isConnected) return;
    const imageUrl = url(`/api/page-image?doc_id=${encodeURIComponent(s.doc_id)}&sha256=${encodeURIComponent(s.sha256)}&page=${data.locator.pdf_page || 1}`);
    target.innerHTML = `<div class="detail-info"><strong>${esc(data.source_path)}</strong><p>${esc(locatorName(data.locator))}</p><p>Свежесть: ${esc(freshnessNames[data.freshness.status] || data.freshness.status)}</p></div><pre class="source-text">${esc(data.text)}</pre>${data.next_offset ? `<button class="source-button" data-next-source="${esc(JSON.stringify({...s,offset:data.next_offset}))}">Следующий фрагмент →</button>` : ''}${data.locator.kind === 'pdf_page' ? `<details><summary>Изображение страницы</summary><img class="source-image" loading="lazy" src="${imageUrl}" alt="Страница ${data.locator.pdf_page} исходного PDF"></details>` : ''}`;
  } catch (e) { UvyazkaLanguage.showError(target, e); }
}
async function loadCoordinationIssues() {
  const target = $('#coordination-issues'); if (!target) return; const key = current, selectedCategory = $('#finding-category')?.value || '', selectedOffset = offset;
  const data = await api('/api/coordination/issues?audit_id=' + encodeURIComponent(target.dataset.audit) + '&offset=' + offset + '&category=' + encodeURIComponent(selectedCategory));
  if (key !== current || !target.isConnected || selectedCategory !== ($('#finding-category')?.value || '') || selectedOffset !== offset) return;
  target.innerHTML = (data.graph_changed ? '<div class="empty">Граф изменён: проверку нужно повторить.</div>' : '') + (data.changed_documents?.length ? '<div class="empty">Источники изменились; отчёт исторический: '+esc(data.changed_documents.join(', '))+'</div>' : '') + data.items.map(i=>`<article class="issue-card"><span class="badge question">${({discrepancy:"Расхождение",question:"Вопрос",unchecked:"Не проверено"})[i.category] || "Вопрос"}</span><h3>${esc(i.message)}</h3><p>${esc(i.entity_id || 'Проект')} ${esc(i.port_id || '')} ${esc(i.mode || '')}</p><details><summary>Технические данные</summary><code>${esc(i.code)}</code></details>${i.sources?.length ? `<details><summary>Основания</summary><pre>${esc(JSON.stringify(i.sources,null,2))}</pre></details>`:''}</article>`).join('') + `<div class="table-meta">Пунктов в выбранной группе: ${data.total}<div class="pagination"><button data-coord-page="prev" ${offset ? '' : 'disabled'}>Назад</button><button data-coord-page="next" ${data.next_offset === null ? 'disabled' : ''}>Далее</button></div></div>`;
}
document.addEventListener('click', e => { const b=e.target.closest('[data-coord-page]'); if(b){offset=Math.max(0,offset+(b.dataset.coordPage==='next'?40:-40));loadCoordinationIssues().catch(showError);} });
document.addEventListener('click', e => { const b = e.target.closest('[data-fact],[data-source],[data-next-source]'); if (!b) return; if (b.dataset.fact) openFact(b.dataset.fact); else if (b.dataset.source) openSource(JSON.parse(b.dataset.source)); else if (b.dataset.nextSource) {const s=JSON.parse(b.dataset.nextSource);openSource(s,s.offset);} });
function showError(e) { UvyazkaLanguage.showError($('#view'), e); }
$('#project-select').addEventListener('change', e => openProjectHome(e.target.value).catch(showError));
$('#section-select').addEventListener('change', e => { if(e.target.value)location.assign(screenHref(e.target.value)); });
$('#close-detail').addEventListener('click', () => $('#detail').close());
$('.skip').addEventListener('click', event => {
  event.preventDefault();
  const content = $('#content');
  content.tabIndex = -1;
  content.focus();
});
window.addEventListener('hashchange', () => {
  route().catch(showError);
  $('#page-title').focus({preventScroll:true});
  window.scrollTo(0,0);
});
window.addEventListener('popstate', () => {
  if(location.hash==='#'+view)route().catch(showError);
});
async function refreshProjects(light=false) {
  const data=await api(light?'/api/projects?light=1':'/api/projects'); projects=data.projects;
  if(data.team){
    window.uvTeam=data.team;
    document.body.dataset.team=data.team.role;
    const account=document.createElement('a');
    account.className='wa-account';account.href='#sharing';
    account.textContent=data.team.name+' · '+(data.team.role==='editor'?'Редактор':'Чтение');
    $('.project-bar-nav').append(account);
    window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()});
  }
  $('#project-select').innerHTML=projects.map(p=>`<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
  $('#project-select').disabled=!projects.length;
  if(current)$('#project-select').value=current;
  return data;
}
async function refreshProjectDirectory() {
  const {default_project} = await refreshProjects(true);
  if(view!=='portfolio'||projects.some(project=>project.id===current))return;
  current = default_project || '';
  const url = new URL(location.href);
  for(const key of [...url.searchParams.keys()])url.searchParams.delete(key);
  if(current)url.searchParams.set('project',current);
  history.replaceState(null,'',url);
  $('#project-select').value = current;
  showProjectName(projects.find(project=>project.id===current)?.name || 'Проекты');
  $('#snapshot').textContent = '';
  updateProjectBar();
  renderNavigation();
}
(async () => { try {
  const data=await refreshProjects(true);
  if(!projects.length){await route();return;}
  const requested=new URL(location.href).searchParams.get('project');
  await loadProject(projects.some(p=>p.id===requested)?requested:data.default_project);
} catch(e){showError(e);} })();
