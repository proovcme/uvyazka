(() => {
  const sections = [
    {id:'objects', name:'Объекты', fields:['object','name'], detail:['stage','position']},
    {id:'packages', name:'Этапы и пакеты', fields:['package','stage','name'], detail:['stage','status']},
    {id:'design', name:'Проектная документация', fields:['file','code','name'], detail:['code','stage']},
    {id:'bim-models', name:'Модели', fields:['file','name'], detail:['object','design_stage','format']},
    {id:'team', name:'Команда проекта', fields:['name','person'], detail:['role','organization']},
    {id:'correspondence', name:'Переписка', fields:['subject','name'], detail:['date','direction']},
  ];
  const shortcuts = [
    ['documents','Архив документов'],['protocols','Протоколы'],['organizations','Организации'],
    ['contacts','Контакт-листы'],['budget','Бюджет проекта'],['budget-execution','Исполнение бюджета'],
    ['design-materials','Материалы и ссылки по дизайну'],
  ];
  const coordination = [
    ['explanations','Экспликации'],['documentation-coordination','Увязка ПД, РД и моделей'],
    ['coordination-review','Привязки на проверку'],['contract-totals','Суммы договоров'],
  ];
  const count = new Intl.NumberFormat('ru-RU');
  const escape = value => String(value ?? '').replace(/[&<>"']/g, char =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));

  function registerLink(project, id, row) {
    const query = new URLSearchParams({project,register:id});
    if(row)query.set('record',row);
    return '/?'+query+'#registers';
  }

  async function loadRows(list, project, section) {
    const query = new URLSearchParams({project_id:project,register_id:section.id,limit:2});
    try {
      const response = await fetch('/api/project-registers/rows?'+query);
      if(!response.ok)throw new Error('HTTP '+response.status);
      const data = await response.json();
      if(!list.isConnected)return;
      const positions = new Map(data.register.fields.map((field,index)=>[field.id,index]));
      list.innerHTML = data.rows.map(row=>{
        const values = keys=>keys.map(key=>row.cells[positions.get(key)]).filter(Boolean);
        const title = values(section.fields)[0] || 'Открыть запись';
        const details = values(section.detail).filter(value=>value!==title);
        return `<li><a href="${escape(registerLink(project,section.id,row.id))}"><span>${escape(title)}</span>
          ${details.length?`<small>${escape(details.join(' · '))}</small>`:''}</a></li>`;
      }).join('') || '<li class="project-home-note">В реестре пока нет записей.</li>';
    } catch(error) {
      if(list.isConnected)list.innerHTML = '<li class="project-home-note">Не удалось загрузить записи. Можно открыть реестр.</li>';
    }
  }

  async function loadPlans(slot, project){
    try {
      const response=await fetch('/api/structure/lifecycle-recent?'+new URLSearchParams({project_id:project}))
      if(!response.ok)throw Error('HTTP '+response.status)
      const {items}=await response.json()
      if(!slot.isConnected||!items.length)return
      slot.innerHTML=`<div><h2>Последние проверки</h2><a href="#lifecycle">Все планы →</a></div>
        ${items.map(item=>{
          const href='/?'+new URLSearchParams({project,lc_plan:item.plan_id,lc_tab:item.tab,lc_version:item.revision})+'#lifecycle'
          return `<a class="recent-plan" href="${escape(href)}">
            <span><b>${escape(item.name)}</b><small>${escape(item.stage)}</small></span>
            <span>№ ${item.revision} · ${escape(item.title)}</span>
            <span>Замечаний при сохранении <b>${item.issues}</b></span><i aria-hidden="true">→</i></a>`
        }).join('')}`
      slot.hidden=false
    }catch(error){
      if(slot.isConnected){
        slot.textContent='Не удалось загрузить последние проверки. Откройте раздел «Требования и решения».'
        slot.hidden=false
      }
    }
  }

  async function mount(host, project, catalog) {
    const registers = new Map(catalog.map(register=>[register.id, register]));
    const primary = sections.filter(section=>registers.has(section.id));
    const secondary = shortcuts.filter(([id])=>registers.has(id));
    const linked = coordination.filter(([id])=>registers.has(id));
    const root = document.createElement('div');
    root.className = 'project-home';
    const sharepoint = registers.has('sharepoint-sources') ? escape(registerLink(project,'sharepoint-sources')) : '';
    const meetings = registers.has('meeting-weekly-schedule') ? escape(registerLink(project,'meeting-weekly-schedule')) : '';
    if(window.uvTeam){
      root.innerHTML=`<div class="project-home-grid">${[['events','Лента событий'],['site-plan','Генплан'],['participants','Участники'],['work','Дела и совещания'],['calendar','Календарь совещаний'],['registers','Реестры'],['sharing','Обсуждение и профиль']].map(([key,title])=>
        `<section class="project-home-card"><h2><a href="#${key}">${title} ↗</a></h2></section>`).join('')}
        ${sharepoint?`<section class="project-home-card"><h2><a href="${sharepoint}">SharePoint ↗</a></h2></section>`:''}
        ${meetings?`<section class="project-home-card"><h2><a href="${meetings}">График совещаний ↗</a></h2></section>`:''}</div>`;
      host.replaceChildren(root);return;
    }
    root.innerHTML = `
      <nav class="diagram-shortcuts" aria-label="Разделы проекта">
        <a href="#events">Лента событий ↗</a>
        ${registers.has('site-plan')?'<a href="#site-plan">Генплан ↗</a>':''}
        ${registers.has('organizations')?'<a href="#participants">Участники ↗</a>':''}
        ${registers.has('design-responsibilities')?`<a href="${escape(registerLink(project,'design-responsibilities'))}">Дизайн</a>`:''}
        ${sharepoint?`<a href="${sharepoint}">SharePoint ↗</a>`:''}
        ${registers.has('meeting-log')?'<a href="#calendar">Календарь совещаний ↗</a>':''}
          ${meetings?`<a href="${meetings}">График совещаний ↗</a>`:''}
        <a href="#sharing">Совместная работа</a></nav>
      <section class="recent-plans" hidden></section>
      ${primary.length?`<div class="project-home-grid">${primary.map(section=>`
        <section class="project-home-card">
          <h2><a href="${escape(registerLink(project,section.id))}"><span>${section.name}</span>
            <span class="project-home-count">${count.format(registers.get(section.id).row_count)}</span><span aria-hidden="true">→</span>
          </a></h2>
          <ul data-preview="${section.id}"><li class="project-home-note">${registers.get(section.id).row_count?'Читаем записи…':'В реестре пока нет записей.'}</li></ul>
        </section>`).join('')}</div>`:''}
      <section class="project-home-related" aria-labelledby="project-home-coordination"><h2 id="project-home-coordination">Показатели и увязка</h2>
        <ul class="project-home-links"><li><a href="#tep"><span>ТЭП</span><span aria-hidden="true">→</span></a></li>
        <li><a href="#capacity"><span>ТУ и мощности</span><span aria-hidden="true">→</span></a></li>
        ${linked.map(([id,label])=>{
          const href = id==='contract-totals' ? '/?'+new URLSearchParams({project,register:id})+'#finance' : registerLink(project,id);
          return `<li><a href="${escape(href)}"><span>${label}</span><span class="project-home-count">${count.format(registers.get(id).row_count)}</span><span aria-hidden="true">→</span></a></li>`;
        }).join('')}</ul></section>
      ${secondary.length?`<section class="project-home-related" aria-labelledby="project-home-related"><h2 id="project-home-related">Связанные реестры</h2><ul class="project-home-links">${secondary.map(([id,label])=>{
        const register = registers.get(id);
        const href = id.startsWith('budget') ? '/?'+new URLSearchParams({project,register:id})+'#finance' : registerLink(project,id);
        return `<li><a href="${escape(href)}"><span>${label}</span><span class="project-home-count">${count.format(register.row_count)}</span><span aria-hidden="true">→</span></a></li>`;
      }).join('')}</ul></section>`:''}
      ${!primary.length&&!secondary.length?`<div class="panel project-home-empty"><p>${catalog.length?'Реестры проекта доступны в общем списке.':'В проекте ещё нет реестров.'}</p>
        <a href="${catalog.length?'#registers':'#documents'}">${catalog.length?'Открыть реестры':'Открыть документы'} →</a></div>`:''}`;
    host.replaceChildren(root);
    loadPlans(root.querySelector('.recent-plans'),project)
    await Promise.all(primary.filter(section=>registers.get(section.id).row_count)
      .map(section=>loadRows(root.querySelector(`[data-preview="${section.id}"]`),project,section)));
  }

  window.UvyazkaProjectHome = {mount};
})();
