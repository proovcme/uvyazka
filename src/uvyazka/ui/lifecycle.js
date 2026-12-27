import {handovers} from '/lifecycle-handover.js'
import {volumeView,describeLine} from './volume-rows.js'
import {projectView,values as assuranceOptions} from './lifecycle-assurance.js'

const issueReasons = {needs_recheck:'Перепроверить',blocked:'Нужны данные',working:'В работе',pending:'Ожидает',
  question:'Вопрос',discrepancy:'Расхождение',reused_check:'Повтор вывода',unchecked:'Не проверено'}

export function mount(host, project, projects) {
  if (!document.querySelector('link[href="/lifecycle.css"]')) {
    const link = document.createElement('link')
    link.href = '/lifecycle.css'
    link.rel = 'stylesheet'
    document.head.append(link)
  }
  host.className = 'lc'
  const $ = sel => host.querySelector(sel)
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
  const labels = {
    rule:'Правило шага',statements:'Строки ведомостей',
    communications:'Переписка и совещания',confirmed:'Подтверждение дефекта',
    criterion:'Критерий приёмки', method:'Способ проверки', owner:'Ответственный', reviewer:'Проверяющий',
    title:'Название', basis:'Основание', context:'Когда применимо', role:'Вид проверки', task_id:'Задача проверки',
    start:'Начало', finish:'Окончание', documented:'Выдана РД', contracted:'Заключён договор', delivered:'Поставка',
    completed:'Выполнено', paid_on:'Дата оплаты', as_built:'Исполнительная документация', currency:'Валюта',
    quantity:'Проектный объём', actual:'Выполненный объём', rate:'Цена за единицу', unit:'Единица', paid:'Оплачено',
    volumes_on:'Дата сверки объёмов', contract_quantity:'Объём по договору', claimed:'Предъявлено по актам',
    quantity_source:'Проектная ведомость', actual_source:'Подтверждение факта',
    contract_quantity_source:'Основание по договору', claimed_source:'Основание по акту',
    tag:'Обозначение', model:'Марка', box:'Границы в метрах · x₁ y₁ z₁ x₂ y₂ z₂', frame:'Система координат',
    model_id:'Код пространственной модели', element_id:'Идентификатор элемента',
    calculation_id:'Код расчётного дела', kit_run:'Код сверки комплекта', object_id:'Код объекта',
    visibility:'Выявляемость',remedy:'Устранимость',severity:'Значимость',assessment:'Обоснование оценки',
    depends:'Зависимости', document:'Документ', register:'Строка реестра', share:'Общий поиск',
    kind:'Тип', stage:'Этап', reason:'Причина изменения', actor:'Автор', protocol:'Документ и редакция',
    risks:'Оценка риска', locator:'Лист, строка или пункт', register_id:'Код реестра', row_id:'Код строки',
  }
  const options = {evidence:'Наличие документов',tests:'Результаты проверок',supply:'Договор и поставка',
    reconcile:'Объёмы и оплата',commission:'Выполнение и исполнительная документация',
    verification:'Верификация', validation:'Валидация', critical:'Критический', minor:'Некритический',
    obvious:'Явный', hidden:'Скрытый', removable:'Устранимый', irremovable:'Неустранимый'}
  Object.assign(options,assuranceOptions)
  const tabs = {model:'Связи', control:'Контроль', quality:'Требования и риски', appraisal:'Варианты', supply:'Поставки', decisions:'Решения проекта', work:'Объёмы и сроки', site:'Площадка', history:'Изменения', passport:'Паспорт', journal:'Журнал', lessons:'Опыт'}
  const groups=()=>[data.schema.supply,data.schema.quality,data.schema.appraisal]
  const dates = ['start','finish','documented','contracted','delivered','completed','paid_on','as_built']
  const reasons = issueReasons
  const query = new URLSearchParams(location.search)
  const planId=query.get('project')===project && query.get('lc_plan') || 'main'
  let data, snap, report, rows, kinds, selected=query.get('lc_item'), tab=query.has('lc_control')?'control':'model', version, other, generation=0
  let day='', mode='finish', frame='', filter='', busy=false
  if(query.has('lc_decisions'))tab='decisions'
  if(Object.hasOwn(tabs,query.get('lc_tab')))tab=query.get('lc_tab')
  if(query.get('project')===project&&query.has('lc_version'))version=Number(query.get('lc_version'))
  const url = (path, params={}) => '/api/'+path+'?'+new URLSearchParams({project_id:project,
    ...(path.startsWith('structure/lifecycle')?{plan_id:planId}:{}),...params})
  async function get(path,params) {
    const res=await fetch(url(path,params)), body=await res.json()
    if(!res.ok) throw Error(body.error)
    return body
  }
  async function post(path,payload) {
    const token = (await get('structure/config')).write_token
    if(!host.isConnected)throw Error('Проект закрыт')
    const res=await fetch(url(path==='meetings/propose'?path:'structure/'+path),{method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':token},body:JSON.stringify(payload)})
    const body=await res.json()
    if(!res.ok)throw Error(body.error)
    return body
  }
  const opt = (key,title,value) => `<option value="${esc(key)}" ${key===value?'selected':''}>${esc(title)}</option>`
  const button = (key,title,attr='') => `<button type="button" data-do="${key}" ${attr}>${esc(title)}</button>`
  const pick = id => button('pick',rows[id]?.title||id,`class="lc-link" data-key="${esc(id)}"`)
  const blank = msg => `<p class="lc-empty">${esc(msg)}</p>`
  const table = (heads,lines) => `<div class="lc-scroll"><table><thead><tr>${heads.map(s=>`<th>${esc(s)}</th>`).join('')}</tr></thead><tbody>${lines.join('')}</tbody></table></div>`
  const field = (name,val='',required=false,label=labels[name],type='text') =>
    `<label>${esc(label)}<input name="${name}" value="${esc(val)}" type="${type}" ${required?'required':''}></label>`
  const select = (name,items,value,label=labels[name]) =>
    `<label>${esc(label)}<select name="${name}">${Object.entries(items).map(([k,v])=>opt(k,v,value)).join('')}</select></label>`
  const notice = message => {
    const slot = $('dialog[open] [role=alert]') || $('[role=alert]')
    if (slot) slot.textContent=message
  }
  async function load() {
    const id=++generation
    const params={}
    if(version!==undefined)params.revision=version
    if(other!==undefined)params.compare_to=other
    const result=await get('structure/lifecycle',params)
    if(!host.isConnected||id!==generation)return
    data=result
    snap=data.snapshot
    report=data.report
    kinds=data.schema.kinds
    for(const group of groups())
      for(const [key,value] of Object.entries(group.labels))if(!Object.hasOwn(labels,key))labels[key]=value
    rows=snap.rows
    if(!Object.hasOwn(rows,selected))selected=Object.keys(rows).find(k=>rows[k].kind==='requirement')||Object.keys(rows)[0]
    render()
  }
  function versions(value,empty=false) {
    return (empty?opt(0,'Начало',value):'')+data.versions.map(v=>opt(v.revision,`№ ${v.revision} · ${v.title}`,value)).join('')
  }
  let handover
  function render() {
    handover=handovers({data,project,esc,button,planId,dialog:()=>$('dialog'),post,load,notice})
    const n=report?.issues.length||0
    const object=data.plan.object_id
    const register=new URLSearchParams({project,register:'objects',...(object?{record:object}:{})})
    const mainTabs=['model','control','quality','appraisal','supply','work']
    const tabButton=k=>button('tab',tabs[k],`data-key="${k}" aria-pressed="${k===tab}"`)
    const more=Object.keys(tabs).filter(k=>!mainTabs.includes(k))
    const addKinds=['supply','quality','appraisal'].includes(tab)?Object.entries(data.schema[tab].kinds):[]
    const menu=(label,content,style='')=>`<details class="lc-menu ${style}"><summary>${esc(label)}</summary><div>${content}</div></details>`
    const addMenu=addKinds.length?menu('+ Добавить',addKinds.map(([id,label])=>button('add-kind',label,`data-key="${id}"`)).join('')+button('add','Другой вид записи…'),'lc-create'):button('add','+ Добавить запись','class="lc-primary"')
    const point=snap.point==='TPKR'?'ТПКР':'ТПР'
    host.innerHTML=`<div class="lc-top lc-toolbar">
      <select aria-label="План проверки" data-plan>${data.plans.map(p=>
        opt(p.plan_id,[p.name,p.object_name].filter(Boolean).join(' · '),planId)).join('')}</select>
      ${snap.revision?`<select aria-label="Версия" data-version>${versions(snap.revision)}</select>`:''}
      ${menu('План',`<p>${esc([snap.stage,point,data.plan.owner].filter(Boolean).join(' · '))}</p>
        <a href="/?${esc(register)}#registers">${object?'Карточка объекта':'Новый план из карточки объекта'}</a>
        ${object&&!data.historical&&snap.revision?button('kit','Перенести сверку ПД, РД и ТЗ'):''}`)}
      ${button('tab',data.historical?'История':n?`Замечания · ${n}`:report?.status==='needs_attention'?'Нужны проверки':'Контроль','class="lc-review-link" data-key="control"')}
      ${data.historical?button('latest','Текущая версия'):addMenu}</div>
      ${cycleInfo()}
      ${handover.html}
      ${data.deliveries?.length?`<div class="lc-cycle"><span>Комплекты СОД</span>${data.deliveries.map(d=>
        `<a href="/?${esc(new URLSearchParams({project,store:d.source_id,package:d.package}).toString())}#cde">№ ${d.package} · план № ${d.revision} ↗</a>`).join('')}</div>`:''}
      <nav aria-label="Разделы контроля">${mainTabs.map(tabButton).join('')}
        ${menu(more.includes(tab)?tabs[tab]:'Ещё',more.map(tabButton).join(''),more.includes(tab)?'lc-current':'')}</nav>
      <select aria-label="Раздел контроля" data-tab-select>${Object.entries(tabs).map(([id,label])=>opt(id,label,tab)).join('')}</select>
      <div role="alert"></div><section></section><dialog></dialog>
      <p class="lc-foot">${esc(data.warning)}</p>`
    const panel=$('section')
    if(tab==='decisions'){
      host.querySelectorAll('.lc-plans,.lc-cycle,.lc-top').forEach(el=>el.remove())
      decisionIndex(panel).catch(e=>notice(e.message))
      return
    }
    if(tab==='lessons'){lessons(panel);return}
    if(tab==='journal'){journalPanel(panel).catch(e=>notice(e.message));return}
    if(['quality','supply','appraisal'].includes(tab)){
      projectView(panel,tab,{snap,report,data,esc,labels,table,pick,button,blank,get,notice,sourceText})
      return
    }
    if(!snap.revision){
      panel.innerHTML=`<div class="lc-intro"><h2>С чего начинается проверка?</h2>
      <p>Запишите требование из задания. Укажите источник, критерий и способ проверки. Затем свяжите с ним решение, оборудование, работы и результаты.</p>
      ${button('add','Добавить требование','class="lc-primary"')}</div>`
      return
    }
    if(tab==='model'){
      panel.innerHTML=`<div class="lc-grid"><div class="lc-index"><input type="search" data-index-search aria-label="Поиск записи" placeholder="Поиск по составу" value="${esc(filter)}"><div data-index></div></div><article></article></div>`
      index()
      detail()
    }else if(tab==='control')control(panel)
    else if(tab==='history')historyPanel(panel)
    else if(tab==='work')works(panel)
    else if(tab==='passport')passportPanel(panel).catch(e=>notice(e.message))
    else site(panel)
  }
  function cycleInfo(){
    const cycle=data.plan.cycle
    const next=data.plans.filter(p=>p.cycle?.previous_plan===planId&&p.cycle.previous_revision===snap.revision)
    if(!cycle&&!next.length)return ''
    const link=(id,v,title)=>`<a href="/?${esc(new URLSearchParams({project,lc_plan:id,lc_version:v}))}#lifecycle">${esc(title)} · № ${v}</a>`
    return `<div class="lc-cycle">${cycle?`<span>Объект · ${esc(cycle.phase)} → ${esc(cycle.object_stage)}</span>
      <span>Цикл ИМ · ${esc(cycle.model_cycle)}</span>`:''}
      ${cycle?.previous_plan?link(cycle.previous_plan,cycle.previous_revision,'Предыдущий план'):''}
      ${next.map(p=>link(p.plan_id,p.head,'Далее · '+p.name)).join('')}</div>`
  }
  function index(){
    const items=Object.entries(kinds).map(([kind,label])=>{
      const list=Object.values(rows).filter(r=>r.kind===kind&&[r.title,r.owner,r.basis,r.tag].join(' ').toLowerCase().includes(filter.toLowerCase()))
      return !list.length?'':`<h4>${esc(label)} · ${list.length}</h4>`+list.map(r=>button('pick',r.title,
        `data-key="${esc(r.id)}" aria-pressed="${r.id===selected}" class="${report.issues.some(i=>i.id===r.id)?'lc-flag':''}"`)).join('')
    }).join('')
    $('[data-index]').innerHTML=items||blank('Нет совпадений')
  }
  function detail(){
    const row=rows[selected], state=report.external[selected]
    const issues=report.issues.filter(i=>i.id===selected)
    const upstream=row.depends||[],downstream=Object.values(rows).filter(r=>r.depends?.includes(selected)).map(r=>r.id)
    const chain=(ids,empty)=>ids.length?ids.map(pick).join(''):blank(empty)
    const values=Object.entries(row).filter(([k])=>!['id','kind','title','basis','depends','document','register','kit_run','kit_item','object_id','task_id','calculation_id','communications','confirmed'].includes(k))
    $('article').innerHTML=`<div class="lc-row"><span>${esc(kinds[row.kind])} · версия ${snap.pins[selected].revision}</span>
      ${data.historical?'':button('edit','Изменить')}</div><h2>${esc(row.title)}</h2><p>${esc(row.basis)}</p>
      ${issues.length?`<div class="lc-warn">${issues.map(i=>`<div>${esc(i.message)}</div>`).join('')}${esc(state.problem||'')}
      ${report.stale[selected]?`<div>${report.stale[selected].map(pick).join(' → ')}</div>`:''}</div>`:''}
      <div class="lc-path"><div><h4>Основания</h4>${chain(upstream,'Начало цепочки')}</div>
      <div><h4>От записи зависят</h4>${chain(downstream,'Связей пока нет')}</div></div>
      ${state.statement?button('tab','Открыть сверку по строкам','data-key="work"'):''}
      <dl>${values.map(([k,v])=>{
        if(k==='prevention_ref'){
          const [other,action]=v.split('/')
          const params=new URLSearchParams({project,lc_plan:other,lc_item:action,lc_tab:'model'})
          return `<dt>Корректирующая мера</dt><dd><a href="/?${esc(params.toString())}#lifecycle">Открыть в текущем плане меры ↗</a></dd>`
        }
        const value=k==='target_kind'?kinds[v]:k==='required_fields'?v.split(',').map(f=>labels[f]||f).join(', '):
          k==='share'?v?'Разрешён':'Выключен':data.schema.options[k]?options[v]:v
        const label=groups().find(g=>Object.hasOwn(g.kinds,row.kind))?.labels[k]
        return `<dt>${esc(label||labels[k]||k)}</dt><dd>${k.endsWith('_source')?pick(v):esc(value)}</dd>`
      }).join('')}</dl>
      ${row.document?`<p>${state.document?.toLowerCase().endsWith('.pdf')?`<a href="${esc(url('pdf',{doc_id:row.document.doc_id,sha256:row.document.sha256}))}" target="_blank" rel="noopener">${esc(state.document)}</a>`:esc(state.document||'Источник недоступен')} · ${esc(row.document.locator)}</p>`:''}
      ${row.register?`<a href="/?${esc(new URLSearchParams({project,register:row.register.register_id,record:row.register.row_id}))}#registers">Открыть строку реестра</a>`:''}
      ${snap.pins[selected].assessed_by?`<p>Автор оценки · ${esc(snap.pins[selected].assessed_by)}${row.confirmed?' · дефект подтверждён':''}</p>`:''}
      ${state.communications?`<h3>Переписка и совещания</h3>${state.communications.map(s=>
        `<div class="lc-quote">${sourceText(s)}<a href="/?${esc(new URLSearchParams({project,register:s.anchor.register_id,record:s.anchor.row_id}))}#registers">Открыть в реестре</a></div>`
      ).join('')}<p class="lc-foot">Фрагменты требуют проверки. Согласование фиксируется отдельно.</p>`:''}
      ${state.schedule?`<p>График · ${Object.values(state.schedule).map(esc).join(' · ')}</p>`:''}
      ${state.calculation_revision?`<p>Расчёт ${esc(row.calculation_id)} · версия ${state.calculation_revision}</p>`:''}
      ${state.kit?.values?kitDetail(state.kit):state.kit?`<p>Сверка оборудования · расхождений ${state.kit.counts.discrepancy}, неоднозначно ${state.kit.counts.ambiguous}, пропусков ${state.kit.counts.missing}</p>
      ${Object.values(state.kit.sources).map(s=>`<p>${esc(s.relative_path)} · стр. ${esc(s.pages.join(', '))}</p>`).join('')}`:''}
      ${row.kit_run?`<a href="/?${esc(new URLSearchParams({project,register:'objects',record:row.object_id,kit:row.kit_run}))}#registers">Открыть сохранённую сверку</a>`:''}
      ${row.task_id?taskLink(row.task_id,state.task_revision):''}
      <details class="ui-diagnostics"><summary>Реквизиты и диагностика</summary><pre>${esc(JSON.stringify({row,state},null,2))}</pre></details>`
  }
  const kitLabels={match:'Совпадение',missing:'Не извлечено',ambiguous:'Несколько значений',discrepancy:'Расхождение'}
  function kitDetail(kit){
    return `<h3>${kitLabels[kit.status]}</h3><div class="lc-path">${Object.entries(kit.values).map(([role,values])=>{
      const {doc_id,sha256,relative_path,pages}=kit.sources[role]
      const page=n=>`<a href="${esc(url('pdf',{doc_id,sha256}))}#page=${Number(n)}" target="_blank" rel="noopener">стр. ${Number(n)}</a>`
      return `<div><h4>${({pd:'ПД',rd:'РД',tz:'ТЗ'})[role]} · ${esc(relative_path)}</h4>${values.map(v=>
        `<p><b>${v.qualifier==='min'?'не менее ':''}${esc(v.value)}${kit.field==='power'?' кВт':''}</b> · ${page(v.page)}<br>${esc(v.excerpt)}</p>`
      ).join('')||'Не извлечено · '+pages.map(page).join(', ')}</div>`
    }).join('')}</div>`
  }
  function taskLink(task_id,revision,issue){
    const anchor=issue?'#unit-'+encodeURIComponent(issue.unit_id):''
    return `<a href="${esc(url('structure/report',{task_id,revision,format:'html'}))}${esc(anchor)}" target="_blank" rel="noopener">${issue?esc(issue.title):'Ведомость · версия '+revision}</a>`
  }
  const riskFields={event:'Риск',consequence:'Возможные последствия',method:'Метод оценки',response:'Меры',owner:'Ответственный за меры'}
  const statusOf=d=>d.needs_review?'Перепроверить':!d.complete?'Неполная запись':'Изменений не выявлено'
  const outcomeOf=d=>d.outcome==='return'?'Возврат':'Переход'
  const warnings=d=>`${d.missing.length?`<p>Запись неполная. Уточнить · ${esc(d.missing.join(', '))}</p>`:''}
    ${d.review_reasons.map(r=>`<p>${esc(r)}</p>`).join('')}`
  async function decisionIndex(panel){
    panel.innerHTML=`<div class="lc-pad"><div class="lc-row"><h2>Решения проекта</h2>${button('tab','Перепроверить','data-key="decisions"')}</div>
      <p>Показана последняя запись каждого плана. Откройте протокол, чтобы увидеть исходный состав проверки и предыдущие решения этой версии.</p>
      <div data-protocols></div><p role="status">Проверяем основания…</p><button hidden data-next>Ещё решения</button></div>`
    const list=panel.querySelector('[data-protocols]'),more=panel.querySelector('[data-next]'),note=panel.querySelector('[role=status]')
    async function read(offset){
      more.disabled=true
      try{
        const page=await get('structure/lifecycle-decisions',{offset})
        if(!panel.isConnected)return
        for(const d of page.items){
          const href='/?'+new URLSearchParams({project,lc_plan:d.plan_id,lc_version:d.revision,lc_control:1,lc_protocol:d.decision_id})+'#lifecycle'
          list.insertAdjacentHTML('beforeend',`<div class="lc-protocol"><div class="lc-row"><strong>${esc(d.name)}</strong>
            <span class="${d.needs_review||!d.complete?'lc-attention':''}">${statusOf(d)}</span></div>
            <p>${d.point==='TPKR'?'ТПКР':'ТПР'} · ${esc(d.stage)} · ${outcomeOf(d)} · ${esc(d.actor)}</p>
            ${warnings(d)}${d.paths.map(t=>`<p>${esc(t.reason)}<br>${esc(t.titles.join(' → '))} → ${esc(d.protocol)}</p>`).join('')}
            ${d.trace_count>d.paths.length?`<p>Всего цепочек · ${d.trace_count}</p>`:''}
            <a href="${esc(href)}">${esc(d.protocol)} · версия плана № ${d.revision} →</a></div>`)
        }
        note.textContent=list.children.length?'':'В проекте ещё нет протоколов. Добавить запись можно в разделе «Контроль».'
        more.hidden=page.next_offset==null
        more.onclick=()=>read(page.next_offset).catch(e=>notice(e.message))
      }finally{more.disabled=false}
    }
    await read(0)
  }
  function protocolCard(d){
    const r=d.details||{},person=r.participant
    const file=(label,f)=>!f?'':`<p>${label} · ${f.path.toLowerCase().endsWith('.pdf')?
      `<a target="_blank" rel="noopener" href="${esc(url('pdf',{doc_id:f.doc_id,sha256:f.sha256}))}">${esc(f.path)}</a>`:
      button('read-ref',f.path,`class="lc-link" data-key="${esc(JSON.stringify({doc_id:f.doc_id,sha256:f.sha256,parser_revision:f.parser_revision}))}"`)}
      · ред. ${esc(f.edition)} · ${esc(f.locator)}</p>`
    return `<details open class="lc-protocol" data-protocol="${d.decision_id}"><summary>${esc(d.protocol)} · ${outcomeOf(d)} · ${statusOf(d)}</summary>
      <p>${esc([r.decided_on,d.actor,person?.role,person?.organization].filter(Boolean).join(' · '))}</p>
      ${person?`<p>Назначение · ${esc([person.process,person.stage,person.building,person.section].filter(Boolean).join(' · '))} · версия ${person.revision}</p>`:''}
      ${warnings(d)}
      ${d.traces.map(t=>`<div class="lc-warn">${esc(t.reason)}<br>${t.ids.map(pick).join(' → ')} → ${esc(d.protocol)}</div>`).join('')}
      ${d.trace_count>d.traces.length?`<p>Первые ${d.traces.length} из ${d.trace_count} цепочек</p>`:''}
      <p>Основание · ${esc(d.reason)}</p>
      ${r.result?`<p>Результат работы · ${esc(r.result)}</p><p>Состояние на дату решения · ${esc(r.model_state)}</p>`:''}
      ${(r.options||[]).map(v=>`<p>${v.selected?'Выбрано':'Рассматривалось'} · ${esc(v.name)}</p>`).join('')}
      ${file('Документ решения',r.document)}${file('Полномочия',r.authority)}
      ${r.verified_by?`<p>Полномочия проверил · ${esc(r.verified_by)}</p>`:''}
      ${d.risks?`<p>Оценка риска · ${esc(d.risks)}</p>`:''}
      ${r.risk_review?`<dl>${Object.entries(riskFields).map(([k,label])=>`<dt>${label}</dt><dd>${esc(r.risk_review[k])}</dd>`).join('')}</dl>`:''}
      ${(r.tasks||[]).map(t=>`<p>${esc(t.title)} · ${taskLink(t.task_id,t.revision)}</p>`).join('')}
      ${(r.communications||[]).map(s=>`<div class="lc-quote">${sourceText(s)}<a href="/?${esc(new URLSearchParams({project,register:s.anchor.register_id,record:s.anchor.row_id}))}#registers">Открыть в реестре</a></div>`).join('')}
      <p class="lc-foot">Записано ${esc(new Date(d.recorded_at).toLocaleString('ru-RU'))}. Подлинность подписи программой не проверялась.</p></details>`
  }
  function control(panel){
    const flow=data.workflow
    const steps={resolve:'Что требует внимания',consider:'Можно передать на рассмотрение',returned:'Возвращено на доработку',recorded:'Переход зафиксирован',incomplete:'Протокол требует уточнения'}
    const actionLink=i=>{
      if(data.historical)return ''
      const state=flow.actions[i].state
      return state?'<a href="#work">'+({pending:'Черновик',accepted:'Принято',dismissed:'Отклонено'}[state]||'Поручение')+'</a>':button('draft','Создать черновик',`data-key="${i}"`)
    }
    const metrics={owners:'Назначены ответственные',implemented:'Есть решение',checked:'Проверки совпали',contracts:'Работы с договором'}
    const groups=Object.entries(report.readiness.groups).map(([k,g])=>`<div><h4>${options[k]}</h4>
      ${!g.tasks.length?blank('Назначьте задачу проверки'):g.tasks.map(t=>`<p>${esc(t.title)} · требуют внимания ${t.issues.length} из ${t.counts.total}<br>${taskLink(t.task_id,t.revision)}</p>
      ${t.issues.map(i=>`<div>${taskLink(t.task_id,t.revision,i)} · ${esc(reasons[i.reason])}</div>`).join('')}`).join('')}</div>`).join('')
    panel.innerHTML=`<div class="lc-pad"><h2>${steps[flow.step]}</h2>
    <p>Изменено записей · ${flow.changed} &nbsp; Затронуто · ${flow.affected} &nbsp; Перепроверить · ${flow.recheck}</p>
    ${report.steps.length?table(['Шаг','Правило','Состояние'],report.steps.map(s=>`<tr><td>${pick(s.id)}</td><td>${options[s.rule]}</td><td>${({waiting:'Ожидает',blocked:'Есть вопросы',passed:'Проверено'})[s.state]} ${s.waiting_for.map(pick).join(' · ')}</td></tr>`)):''}
    <div class="lc-path">${groups}</div>
    ${report.issues.length?table(['Запись','Следующий шаг','Ответственный','Поручение'],report.issues.map((i,n)=>`<tr><td>${pick(i.id)}</td><td>${esc(i.message)}</td><td>${esc(i.owner||'Не назначен')}</td><td>${actionLink(n)}</td></tr>`)):''}
    <h3>Охват выбранного состава</h3><dl>${Object.entries(report.metrics).map(([k,m])=>`<dt>${metrics[k]}</dt><dd>${m.total?m.count+' из '+m.total:'Нет данных'}</dd>`).join('')}</dl>
    <h3>Протоколы</h3>${data.decisions.map(protocolCard).join('')||blank('Для этой версии решений пока нет')}
    ${data.historical?'':button('decision','Записать протокол')+' '+button('renew','Сохранить новый срез')}</div>`
    const protocol=Number(query.get('lc_protocol'))
    if(protocol)panel.querySelector(`[data-protocol="${protocol}"]`)?.scrollIntoView({block:'start'})
  }
  function historyPanel(panel){
    const comparison=data.comparison
    const display=(k,v)=>v===null?'—':k==='depends'?v.map(id=>rows[id]?.title||id).join(', '):
      k==='communications'?v.map(a=>({teams:'Teams',telemost:'Телемост',outlook:'Outlook',meeting:'Совещание'})[a.channel]+' · '+a.block).join(', '):
      k==='statements'?v?.map(describeLine).join(' / ')||'—':
      k==='confirmed'?'Подтверждено':
      k==='document'?v.locator:k==='register'?v.register_id+' / '+v.row_id:String(v)
    panel.innerHTML=`<div class="lc-pad"><h2>${esc(snap.title)}</h2><p>${esc(snap.actor)} · ${esc(new Date(snap.created_at).toLocaleString('ru-RU'))} · ${esc(snap.reason)}</p>
      <label>Сравнить с версией <select data-compare>${versions(other,true)}</select></label>
      ${comparison?`<h3>Изменения · ${comparison.changes.length}</h3>`+table(['Запись','Свойство','Было','Стало'],comparison.changes.flatMap(c=>Object.entries(c.fields).map(([k,v])=>
        `<tr><td>${rows[c.id]?pick(c.id):esc(c.title)}</td><td>${esc(labels[k]||k)}</td><td>${esc(display(k,v.before))}</td><td>${esc(display(k,v.after))}</td></tr>`)))+
        `<h3>Влияние на связанные записи</h3>${Object.values(comparison.affected).filter(path=>path.length>1).map(path=>`<p>${path.map(k=>rows[k]?pick(k):esc(k)).join(' → ')}</p>`).join('')||blank('Нет дополнительных зависимостей')}
        <p>Обновлены привязки · ${comparison.pins_changed.map(pick).join(' · ')||'—'}</p>`:''}</div>`
  }
  async function journalPanel(panel,kind='',scope='',offset=0){
    const page=await get('structure/lifecycle-journal',{kind,scope,offset})
    if(!panel.isConnected)return
    const safe=v=>v==null?'—':typeof v==='object'?`<details><summary>Данные</summary><pre>${esc(JSON.stringify(v,null,2))}</pre></details>`:esc(v)
    const changes=e=>table(['Запись','Поле','Было','Стало'],e.changes.map(c=>`<tr>
      <td>${esc(c.record||e.title)}<br>${esc(c.owner||'')}</td><td>${esc(labels[c.field]||c.field)}</td>
      <td>${safe(c.before)}</td><td>${safe(c.after)}</td></tr>`))
    panel.innerHTML=`<div class="lc-pad"><div class="lc-row"><h2>Журнал проекта</h2>
      ${select('kind',{'':'Все записи',...page.kinds},kind,'Раздел')}
      ${select('scope',{'':'Весь проект',plan:'События плана'},scope,'Охват')}</div>
      <p>Указанный автор и учётная запись показаны отдельно. Прочерк означает, что сведения не записаны.</p>
      ${page.items.map((e,i)=>{
        const href=e.plan_id&&e.revision?'/?'+new URLSearchParams({project,lc_plan:e.plan_id,lc_version:e.revision,
          lc_tab:e.kind==='decision'?'control':e.kind==='impact'?'passport':'history'})+'#lifecycle':''
        return `<details><summary>${esc(e.time?new Date(e.time).toLocaleString('ru-RU'):'—')} · ${esc(e.label)} · ${esc(e.title||'Без названия')} ${e.revision?'· № '+e.revision:''}</summary>
          <p>Автор · ${esc(e.actor||'—')} &nbsp; Учётная запись · ${esc(e.account||'—')} &nbsp; Ответственный · ${esc(e.owner||'—')}</p>
          <p>Причина · ${esc(e.reason||'—')} ${href?`<a href="${esc(href)}">Открыть версию</a>`:''}</p>${changes(e)}
          ${e.next_change_offset?`<button data-more="${i}">Ещё изменения</button>`:''}</details>`
      }).join('')||blank('Событий нет')}
      <div class="lc-row">${offset?'<button data-prev>Назад</button>':''}${page.next_offset?'<button data-next>Далее</button>':''}</div></div>`
    const read=n=>journalPanel(panel,panel.querySelector('[name=kind]').value,panel.querySelector('[name=scope]').value,n).catch(e=>notice(e.message))
    for(const el of panel.querySelectorAll('select'))el.onchange=()=>read(0)
    for(const el of panel.querySelectorAll('[data-prev],[data-next]'))el.onclick=()=>read(el.hasAttribute('data-next')?page.next_offset:offset-10)
    for(const el of panel.querySelectorAll('[data-more]'))el.onclick=async()=>{
      el.disabled=true
      try{
        const entry=page.items[el.dataset.more]
        const result=await get('structure/lifecycle-journal',{event_id:entry.event_id,change_offset:entry.next_change_offset})
        const more=result.items[0]
        el.insertAdjacentHTML('beforebegin',changes(more))
        entry.next_change_offset=more.next_change_offset
        if(!more.next_change_offset)el.remove()
      }catch(e){notice(e.message)}finally{el.disabled=false}
    }
  }

  async function passportPanel(panel){
    const revision=snap.revision
    const book=await get('structure/lifecycle-passport',{revision})
    if(!panel.isConnected)return
    const {nodes,edges}=book
    const names=Object.fromEntries(Object.entries(nodes).map(([k,n])=>[k,n.kind+' · '+n.title+(n.revision?' · № '+n.revision:'')]))
    panel.innerHTML=`<div class="lc-pad"><div class="lc-row"><h2>Паспорт набора данных</h2>
      <button data-export>Скачать JSON</button><button data-impacts>Проверить изменения файлов</button></div>
      <p>Версия ${revision} · записей ${Object.keys(nodes).length} · связей ${edges.length} · разрывов ${book.broken.length} · неизвестных типов ${book.unknown.length}</p>
      ${book.warnings.map(w=>`<p class="lc-warn">${esc(w)}</p>`).join('')}
      ${select('node',names,'card:'+selected,'Запись')}<div data-trace></div><div data-effects></div></div>`
    const picker=panel.querySelector('[name=node]'),trace=panel.querySelector('[data-trace]')
    function draw(){
      const key=picker.value,n=nodes[key]
      const side=out=>edges.filter(e=>e[out?'source':'target']===key).map(e=>{
        const other=e[out?'target':'source']
        const location=[e.locator,e.page_number&&'Стр. '+e.page_number,e.row_number&&'Строка '+e.row_number,
          e.channel,e.block&&'Блок '+e.block,e.role,e.revision&&'Связь с № '+e.revision,...(e.quantities||[]).map(k=>labels[k])].filter(Boolean).join(' · ')
        return `<p>${esc(book.relations[e.kind]||'Неизвестный тип')} · ${esc(location)}
          ${nodes[other]?`<button class="lc-link" data-node="${esc(other)}">${esc(names[other])}</button>`:'Связь разорвана'}</p>`
      }).join('')||blank('Нет связей')
      trace.innerHTML=`<p>${n.card?pick(n.card):esc(n.title)} ${esc(n.unit||'')} ${esc(n.owner||'')}</p>
        <div class="lc-path"><div><h4>Основания</h4>${side(false)}</div><div><h4>Что зависит от записи</h4>${side(true)}</div></div>
        <details><summary>Реквизиты записи</summary><pre>${esc(JSON.stringify(n,null,2))}</pre></details>`
      for(const el of trace.querySelectorAll('[data-node]'))el.onclick=()=>{picker.value=el.dataset.node;draw()}
    }
    picker.onchange=draw
    draw()
    panel.querySelector('[data-export]').onclick=()=>{
      const a=document.createElement('a')
      a.href=URL.createObjectURL(new Blob([JSON.stringify(book,null,2)],{type:'application/json'}))
      a.download='passport-'+revision+'.json'
      a.click()
      setTimeout(()=>URL.revokeObjectURL(a.href),3000)
    }
    const check=panel.querySelector('[data-impacts]')
    check.onclick=async()=>{
      const slot=panel.querySelector('[data-effects]')
      check.disabled=true
      slot.textContent='Сверяем содержимое файлов…'
      try{
        const result=await get('structure/lifecycle-impacts',{revision})
        if(!slot.isConnected)return
        slot.innerHTML=`<h3>Последствия изменений · к разбору ${result.pending} из ${result.items.length}</h3>
         <p>Показаны зависимости выбранной версии. Вывод по изменению не снимает замечания и не меняет протокол.</p>`+
         (result.items.length?table(['Источник','К чему ведёт изменение','Вывод'],result.items.map((r,i)=>{
            const review=r.review
            return `<tr><td>${esc(r.source)}<br>${r.status==='changed'?'Изменён':'Недоступен'}</td>
             <td>${esc(r.kind)} · ${esc(r.path.slice(1).join(' → '))}<br>${esc(r.addresses.join(', '))}</td>
             <td>${review?esc([review.outcome==='unaffected'?'Не влияет':'Исправлено',review.reason,review.actor,review.document?.path,review.document?.locator].filter(Boolean).join(' · ')):''}
             ${r.stale?' · Проверить исправление':''}<br><button data-review="${i}">${review?'Уточнить':'Разобрать'}</button></td></tr>`
         })):blank('Изменений у найденных источников нет.'))
        for(const el of slot.querySelectorAll('[data-review]'))el.onclick=()=>impactDialog(result.items[el.dataset.review],revision,check)
        slot.scrollIntoView({block:'nearest'})
      }catch(e){slot.textContent=e.message}finally{check.disabled=false}
    }
  }

  function impactDialog(row,revision,check){
    const dialog=$('dialog')
    dialog.innerHTML=`<form><div class="lc-row"><h2>Последствия изменения</h2>${button('close','Закрыть')}</div>
      <p>${esc(row.path.join(' → '))}</p>${select('outcome',{'':'Выберите вывод',unaffected:'Не влияет',corrected:'Исправлено'},'','Вывод')}
      <fieldset hidden><legend>Исправление</legend>${field('lookup','',false,'Часть имени файла')}${button('docs','Найти файл')}
      <label>Документ<select name="document">${opt('','Выберите файл')}</select></label>
      ${field('edition','',false,'Редакция')}${field('locator','',false,'Лист или пункт')}</fieldset>
      ${field('actor','',true,'Автор вывода')}${field('reason','',true,'Обоснование')}<div role="alert"></div>
      <button class="lc-primary">Записать вывод</button></form>`
    const form=dialog.querySelector('form')
    form.elements.outcome.required=true
    form.elements.outcome.onchange=()=>{form.querySelector('fieldset').hidden=form.elements.outcome.value!=='corrected'}
    form.onsubmit=async e=>{
      e.stopPropagation()
      e.preventDefault()
      const {actor,reason,outcome,document,edition,locator}=Object.fromEntries(new FormData(form))
      const body={actor,reason,outcome,revision,key:row.key,expected:row.review?.version||0}
      if(outcome==='corrected'&&document)body.document={...JSON.parse(document),edition,locator}
      e.submitter.disabled=true
      try{
        await post('lifecycle-impact',body)
        dialog.close()
        check.click()
      }catch(err){notice(err.message)}finally{e.submitter.disabled=false}
    }
    dialog.showModal()
  }

  let volumePanel
  function works(panel){
    volumePanel=volumeView({snap,data,report,rows,esc,field,select,opt,button,table,get,post,notice,dialog:$('dialog'),
      reload:async()=>{version=other=undefined;await load()}})
    const {value}=volumePanel
    const items=Object.values(rows).filter(r=>r.kind==='work')
    const money=(s,r)=>s==null?'—':esc(s)+' '+esc(r.currency)
    const volume=(r,k)=>{
      if(volumePanel.link(r,k))return `<td>${esc(value(r,k)??'—')}<br>${button('volume-jump','По строкам',`class="lc-link" data-key="${esc(r.id)}"`)}</td>`
      const source=r[k+'_source']
      let link=''
      if(source){
        const pinned=snap.pins[r.id].links[source]
        const href='/?'+new URLSearchParams({project,lc_plan:planId,lc_version:pinned,lc_item:source})+'#lifecycle'
        link=pinned===snap.pins[source].revision?pick(source):`<a href="${esc(href)}">Источник · версия ${pinned}</a>`
      }
      return `<td>${esc(r[k]??'—')}${link?'<br>'+link:''}</td>`
    }
    const diff=v=>v==null?'—':Number(v)>0?'+'+esc(v):esc(v)
    panel.innerHTML=!items.length?blank('Добавьте работу и свяжите её с договором.'):
      '<div class="lc-pad"><h2>Сверка объёмов</h2><p>По обмерам и актам суммируются строки за завершённые периоды на дату сверки. Если для показателя нет строк, берётся значение карточки. Прочерк означает, что данных нет.</p>'+
      table(['Работа','Проект','Договор','Факт','Предъявлено','Отклонения'],items.map(r=>{
        const v=report.balances[r.id].volumes
        const differences=v?['Договор − проект','Факт − договор','Акт − факт','Акт − договор'].map((label,i)=>{
          const value=[v.contract_project,v.actual_contract,v.claimed_actual,v.claimed_contract][i]
          const note=label+' · '+diff(value)
          return Number(value)>0&&i>=2?`<strong>${note}</strong>`:note
        }).join('<br>'):'Нет сверки по договору и акту'
        return `<tr><td>${pick(r.id)}<br>${esc([r.volumes_on,r.unit].filter(Boolean).join(' · '))}${report.stale[r.id]?'<br>Перепроверить основания':''}
          ${!data.historical&&!report.external[r.id].statement?'<br>'+volumePanel.controls(r,'volume-add','Добавить строку'):''}</td>${['quantity','contract_quantity','actual','claimed'].map(k=>volume(r,k)).join('')}<td>${differences}</td></tr>`
      }))+'</div>'+items.map(volumePanel.details).join('')+'<div class="lc-pad"><h3>Стоимость и оплата</h3></div>'+
      table(['Работа и срок','Проект / факт','Стоимость проекта','По объёму','Оплачено','Разница'],items.map(r=>{
        const b=report.balances[r.id]
        return `<tr><td>${pick(r.id)}<br>${esc(r.finish||'Срок не задан')}</td><td>${esc(value(r,'quantity')??'—')} / ${esc(value(r,'actual')??'—')} ${esc(r.unit)}</td><td>${money(b.budget,r)}</td><td>${money(b.earned,r)}</td><td>${money(r.paid,r)}</td><td>${money(b.balance,r)}</td></tr>`
      }))+blank('Разница равна стоимости выполненного объёма за вычетом оплаты. Прочерк означает, что данных нет.')
  }
  function site(panel){
    const cards=Object.values(rows)
    const frames=[...new Set(cards.filter(r=>r.box).map(r=>r.frame))]
    if(!frames.includes(frame))frame=frames[0]
    const boxes=cards.filter(r=>r.frame===frame&&r.box)
    const days=[...new Set(cards.flatMap(r=>dates.map(k=>r[k]).filter(Boolean)))].sort()
    if(!days.includes(day))day=days.at(-1)||''
    const layers=Object.fromEntries(dates.slice(1).map(k=>[k,k==='finish'?'План':labels[k]]))
    const projectPoint=([x,y,z])=>[x-y,0.5*(x+y)-z]
    const projected=boxes.map(r=>{
      const [x,y,z,X,Y,Z]=r.box
      return {r,pts:[[x,y,z],[X,y,z],[X,Y,z],[x,Y,z],[x,y,Z],[X,y,Z],[X,Y,Z],[x,Y,Z]].map(projectPoint)}
    }).sort((a,b)=>a.pts[2][1]-b.pts[2][1])
    const xs=projected.flatMap(p=>p.pts.map(pt=>pt[0])),ys=projected.flatMap(p=>p.pts.map(pt=>pt[1]))
    const minX=Math.min(...xs),minY=Math.min(...ys),w=Math.max(...xs)-minX,h=Math.max(...ys)-minY
    const scale=700/Math.max(w,h*1.65)
    const positioned=projected.map(({r,pts},i)=>{
      const points=pts.map(([x,y])=>[(x-minX)*scale+30,(y-minY)*scale+30])
      const face=(ids,opacity)=>`<polygon points="${ids.map(j=>points[j].join(',')).join(' ')}" opacity="${opacity}"/>`
      const zone=r.kind==='zone',inactive=zone&&day&&(r.start>day||r.finish<day)
      const color=zone?'#d18b36':!r[mode]?'#8999ab':r[mode]<=day?'#248671':'#477eaf'
      return `<g fill="${color}" opacity="${inactive?0.12:zone?0.58:1}" data-do="pick" data-key="${esc(r.id)}">
        <title>${esc(r.title)}</title>${face([1,2,6,5],.9)}${face([2,3,7,6],.7)}${face([4,5,6,7],1)}
        <text x="${points[6][0]}" y="${(points[6][1]+points[4][1])/2+5}">${i+1}</text></g>`
    })
    panel.innerHTML=`<div class="lc-pad"><div class="lc-row"><h2>Площадка ${esc(day)}</h2>
      ${select('mode',layers,mode,'Событие')}${frames.length?select('frame',Object.fromEntries(frames.map(f=>[f,f])),frame):''}</div>
      ${days.length>1?`<input aria-label="Дата состояния" type="range" min="0" max="${days.length-1}" value="${days.indexOf(day)}"><div class="lc-row"><span>${days[0]}</span><span>${days.at(-1)}</span></div>`:''}
      ${boxes.length?`<svg viewBox="0 0 ${w*scale+60} ${Math.max(100,h*scale+60)}" aria-label="Габариты на площадке">${positioned.join('')}</svg>
      <p>Зелёный — дата наступила · синий — впереди · серый — нет даты · охра — ограничения</p>
      ${projected.map(({r},i)=>`${i+1}. ${pick(r.id)} `).join('')}`:blank('Задайте габариты работ, оборудования или ограничений в общей системе координат.')}
      <p>Показаны прямоугольные габариты. Проверка пересечений за весь период доступна в разделе «Контроль».</p>
      ${table(['Работа','Дата события','Состояние'],cards.filter(r=>r.kind==='work').map(r=>`<tr><td>${pick(r.id)}</td><td>${esc(r[mode]||'—')}</td><td>${!r[mode]?'Нет сведений':r[mode]<=day?'Дата наступила':'Впереди'}</td></tr>`))}</div>`
    panel.querySelector('[name=mode]').onchange=e=>{mode=e.target.value;site(panel)}
    const selector=panel.querySelector('[name=frame]')
    if(selector)selector.onchange=e=>{frame=e.target.value;site(panel)}
    const range=panel.querySelector('[type=range]')
    if(range)range.oninput=e=>{
      day=days[Number(e.target.value)]
      panel.querySelector('h2').textContent='Площадка '+day
      const next=document.createElement('section')
      site(next)
      for(const sel of ['svg','.lc-scroll']){
        const original=panel.querySelector(sel)
        if(original)original.replaceWith(next.querySelector(sel))
      }
    }
  }
  function lessons(panel){
    panel.innerHTML=`<form class="lc-pad" data-search><h2>Опыт других проектов</h2><p>Доступны только записи, для которых автор разрешил общий поиск.</p>
      <div class="lc-choices">${projects.map(p=>`<label><input name="projects" value="${esc(p.id)}" type="checkbox" ${project===p.id?'checked':''}> ${esc(p.name)}</label>`).join('')}</div>
      <div class="lc-row">${field('query','',true,'Слово или фраза')}<button class="lc-primary">Найти</button></div><div data-found></div></form>`
  }
  async function openKit(){
    const requirements=Object.values(rows).filter(r=>r.kind==='requirement')
    if(!requirements.length)throw Error('Сначала добавьте требование в план')
    const dialog=$('dialog')
    const {latest,fields,roles,profiles}=await get('structure/equipment-kit',{object_id:data.plan.object_id})
    if(!dialog.isConnected||dialog.open)return
    if(!latest)throw Error('Сначала выполните сверку комплекта в карточке объекта')
    dialog.innerHTML=`<form data-action="kit"><div class="lc-row"><h2>${esc(profiles[latest.profile])}</h2>${button('close','Закрыть')}</div>
      <p>Последняя сверка объекта. Для каждого отмеченного условия появится отдельная проверка. Повторный перенос обновит те же записи.</p>
      ${Object.entries(latest.sources).map(([r,s])=>`<div>${esc(roles[r])} · ${esc(s.name)} · стр. ${esc(s.pages.join(', '))} ${s.stale?'· источник изменился':''}</div>`).join('')}
      ${select('requirement_id',Object.fromEntries(requirements.map(r=>[r.id,r.title])),selected,'Требование')}
      <input type="hidden" name="run_id" value="${esc(latest.run_id)}">
      <label><input type="checkbox" data-all checked> Все условия</label>
      <div class="lc-choices">${latest.items.map(i=>`<label><input name="conditions" type="checkbox" checked value="${esc([i.left,i.right,i.field].join('.'))}">
      ${esc(fields[i.field])} · ${esc(roles[i.left])} и ${esc(roles[i.right])} · ${kitLabels[i.status]}</label>`).join('')}</div>
      ${field('actor',snap.actor,true)}${field('reason','Перенос результатов сверки оборудования',true)}
      <div role="alert"></div><button class="lc-primary">Перенести в план</button></form>`
    dialog.showModal()
  }
  function sourceText(s){
    const address=s.start?`${s.start} – ${s.end}`:s.line?'строка '+s.line:'фрагмент '+s.anchor.block
    return `<div><strong>${esc(s.channel)} · ${esc(s.title)}</strong>
      <div>${[s.date,s.speaker,address].filter(Boolean).map(esc).join(' · ')}</div>
      ${s.stale?'<b>Источник изменился. Сохранённый фрагмент требует перепроверки.</b>':''}
      <p>${esc(s.excerpt)}${s.truncated?'…':''}</p></div>`
  }
  function sourcePicker(panel,initial){
    const chosen=panel.querySelector('[data-chosen]'),results=panel.querySelector('[data-results]')
    let next=null, serial=0
    const key=s=>JSON.stringify([s.anchor.row_id,s.anchor.doc_id,s.anchor.sha256,s.anchor.parser_revision,s.anchor.block,s.anchor.offset,s.anchor.metadata])
    const items=new Map(initial.map(s=>[key(s),s]))
    function renderChosen(){
      chosen.innerHTML=Array.from(items.values(),s=>`<label class="lc-quote">
        <input type="checkbox" checked name="communications" value="${esc(JSON.stringify(s.anchor))}">${sourceText(s)}</label>`).join('')
    }
    renderChosen()
    chosen.onchange=e=>{
      items.delete(key({anchor:JSON.parse(e.target.value)}))
      renderChosen()
      results.replaceChildren()
      panel.querySelector('[data-more]').hidden=true
    }
    async function find(offset){
      const current=++serial
      const page=await get('structure/lifecycle-sources',{channel:panel.querySelector('select').value,
        query:panel.querySelector('[name=phrase]').value,offset})
      if(!panel.isConnected||current!==serial)return
      next=page.next_offset
      panel.querySelector('[data-more]').hidden=next==null
      const show=()=>{
        results.innerHTML=page.items.map((s,i)=>items.has(key(s))?'':`<div class="lc-quote">${sourceText(s)}
          <button type="button" data-attach="${i}">Привязать</button></div>`).join('')||
          blank(page.items.length?'Все найденные фрагменты выбраны':'Нет фрагментов в доступных материалах')
      }
      results.onclick=e=>{
        const s=page.items[e.target.dataset.attach]
        if(s){items.set(key(s),s);renderChosen();show()}
      }
      show()
    }
    panel.querySelector('[data-find]').onclick=()=>find(0).catch(e=>notice(e.message))
    panel.querySelector('[data-more]').onclick=()=>find(next).catch(e=>notice(e.message))
    panel.querySelector('select').onchange=()=>panel.querySelector('[data-find]').click()
  }
  function sourcesForm(open=false){
    return `<details data-comms ${open?'open':''}><summary>Телемост, Teams и Outlook</summary>
      <p>Поиск в протоколах и импортированных письмах этого проекта. Снимите отметку, чтобы отвязать фрагмент.</p>
      <div data-chosen></div>
      <div class="lc-pair">${select('channel',{'':'Все',telemost:'Телемост',teams:'Teams',outlook:'Outlook',meeting:'Другие совещания'},'','Источник')}
      ${field('phrase','',false,'Слово или фраза')}</div>
      <button data-find type="button">Найти фрагменты</button>
      <div data-results></div><button hidden data-more type="button">Следующие фрагменты</button></details>`
  }
  function optionRow(){
    return `<div data-option><input type="checkbox" aria-label="Вариант выбран"><input type="text" required maxlength="300" aria-label="Вариант продолжения">
      <button type="button" data-remove-option>Убрать</button></div>`
  }
  function protocolForm(){
    const file=(k,label)=>`<label>${label}<select name="${k}"><option value="">Не указан</option></select></label>
      <div class="lc-pair">${field(k+'_edition','',false,'Редакция')}${field(k+'_locator','',false,'Лист или пункт')}</div>`
    return `<p>Перенесите сведения из оформленного документа. Запись не заменяет подпись.</p>
      <div class="lc-pair">${select('outcome',report.status==='ready_for_consideration'?{return:'Возврат',proceed:'Переход'}:{return:'Возврат'},'return','Решение')}
      ${field('decided_on','',true,'Дата решения','date')}</div>
      ${field('protocol','',true,'Название и номер протокола')}
      ${field('result','',true,'Результат работы')}${field('model_state','',true,'Состояние объекта или модели')}
      <fieldset><legend>Варианты продолжения</legend>
      <p>Отметьте один или несколько выбранных вариантов. Остальные сохранятся как рассмотренные.</p>
      <div data-options>${optionRow()}</div><button type="button" data-add-option>Добавить вариант</button></fieldset>
      <label>Участник проекта<select name="participant"><option value="">Указать имя вручную</option></select></label>
      <div data-scope></div>${field('actor','',true,'Кто принял решение')}
      <fieldset><legend>Документы проекта</legend>
      <div class="lc-row">${field('lookup','',false,'Часть имени файла')}${button('docs','Найти файлы')}</div>
      ${file('document','Оформленный документ')}${file('authority','Основание полномочий')}
      ${field('verified_by','',false,'Кто сверил полномочия для этой точки')}</fieldset>
      ${snap.point==='TPKR'?'<p>Для перехода на ТПКР выберите человека из реестра, оба документа, укажите проверившего полномочия и оценку рисков. При возврате пропуски будут отмечены.</p>':''}
      ${field('risks','',false,'Итог оценки рисков')}
      <details><summary>Как оценивали риск</summary>${Object.entries(riskFields).map(([k,label])=>field('risk_'+k,'',false,label)).join('')}</details>
      ${sourcesForm()}`
  }
  async function setupProtocol(form){
    sourcePicker(form.querySelector('[data-comms]'),[])
    const list=form.querySelector('[data-options]')
    form.querySelector('[data-add-option]').onclick=()=>list.insertAdjacentHTML('beforeend',optionRow())
    list.onclick=e=>{if(e.target.matches('[data-remove-option]'))e.target.closest('[data-option]').remove()}
    const {items}=await get('file-register/participants')
    if(!form.isConnected)return
    const people=items.filter(p=>p.kind==='person')
    const picker=form.elements.participant,actor=form.elements.actor,scope=form.querySelector('[data-scope]')
    for(const p of people)picker.add(new Option([p.name,p.role,p.organization,p.process].filter(Boolean).join(' · '),p.id))
    if(!people.length)scope.innerHTML='<a href="#participants" target="_blank" rel="noopener">Добавить участника проекта</a>'
    picker.onchange=()=>{
      const person=people.find(p=>p.id===picker.value)
      actor.readOnly=!!person
      actor.value=person?.name||''
      picker.dataset.revision=person?.revision||''
      scope.textContent=person?[person.process,person.stage,person.building,person.section].filter(Boolean).join(' · '):''
    }
  }
  function protocolDetails(form,f,value){
    const details={decided_on:value('decided_on'),result:value('result'),model_state:value('model_state'),
      options:Array.from(form.querySelectorAll('[data-option]'),row=>({name:row.querySelector('[type=text]').value.trim(),selected:row.querySelector('[type=checkbox]').checked})),
      communications:f.getAll('communications').map(s=>JSON.parse(s))}
    if(value('participant'))details.participant={id:value('participant'),revision:Number(form.elements.participant.dataset.revision)}
    for(const k of ['document','authority']){
      const edition=value(k+'_edition'),locator=value(k+'_locator')
      if(value(k)||edition||locator){
        if(!value(k)||!edition||!locator)throw Error('Для каждого документа укажите файл, редакцию и пункт')
        details[k]={...JSON.parse(value(k)),edition,locator}
      }
    }
    if(value('verified_by'))details.verified_by=value('verified_by')
    const risk=Object.fromEntries(Object.keys(riskFields).map(k=>[k,value('risk_'+k)]))
    if(Object.values(risk).some(Boolean)){
      if(!Object.values(risk).every(Boolean))throw Error('Заполните все поля описания риска или оставьте их пустыми')
      details.risk_review=risk
    }
    return details
  }
  function edit(action,initialKind='requirement',context){
    const dialog=$('dialog')
    const row=action==='edit'?rows[selected]:{kind:initialKind,owner:data.plan.owner}
    if(context&&['hold_action','consumer_notice','service_issue','replacement','attachment_check','instruction','instruction_action'].includes(initialKind))row.depends=[context]
    if(context&&initialKind==='filing')row.depends=[context,report.supply.aftercare.complaints[context].last]
    if(context&&initialKind==='complaint_event'){
      const last=report.supply.aftercare.complaints[context].last
      row.depends=[context,...(last?[last]:[])]
      row.sequence='1'
    }
    if(context&&initialKind==='batch_hold'){
      row.depends=[context]
      row.unit=rows[context].unit
    }
    const decision=action==='decision',renew=action==='renew'
    const list=Object.values(rows).filter(r=>r.id!==row.id)
    const title=decision?'Запись протокола':renew?'Новая версия':row.id?'Изменить запись':'Добавить запись'
    const actor=snap.actor||''
    dialog.innerHTML=`<form data-action="${action}"><div class="lc-row"><h2>${title}</h2>${button('close','Закрыть')}</div>
      ${decision?protocolForm():
      `${renew?'':`<div class="lc-pair">${select('kind',kinds,row.kind)}${field('title',row.title,true)}</div>
        <label>Основание<textarea name="basis" required>${esc(row.basis)}</textarea></label>
        <div class="lc-pair">${field('owner',row.owner)}${field('reviewer',row.reviewer)}</div>
        <div data-hint></div><div class="lc-pair" data-extra></div>
        ${list.length?`<details ${row.depends?.length?'open':''}><summary>От каких записей зависит</summary><div class="lc-choices">${list.map(r=>`<label><input type="checkbox" name="depends" value="${esc(r.id)}" ${row.depends?.includes(r.id)?'checked':''}> ${esc(kinds[r.kind])} · ${esc(r.title)}</label>`).join('')}</div></details>`:''}
        ${sourcesForm(!!row.communications)}
        <details ${row.register||row.document?'open':''}><summary>Документ и строка реестра</summary>
          <div class="lc-row">${field('lookup','',false,'Часть имени файла')}${button('docs','Найти файл')}</div>
          <label>Файл<select name="document">${opt('','Без привязки')}${row.document?opt(JSON.stringify(row.document),report.external[row.id].document||'Прежний документ',JSON.stringify(row.document)):''}</select></label>
          ${field('locator',row.document?.locator)}<div class="lc-pair">${field('register_id',row.register?.register_id)}${field('row_id',row.register?.row_id)}</div>
        </details>`}
        <h3>Версия конфигурации</h3><div class="lc-pair">${field('version',snap.revision?snap.title:'Исходный состав',true,'Название версии')}${field('stage',snap.stage,true)}
          ${select('point',{TPR:'ТПР · этап',TPKR:'ТПКР · стадия или фаза'},snap.point,'Точка решения')}${field('actor',actor,true)}</div>`}
        ${field('reason','',true,decision?'Обоснование решения':'Причина изменения')}
        <div role="alert"></div><div class="lc-row">${action==='edit'?'<label><input type="checkbox" name="exclude"> Исключить из новой версии</label>':''}<button class="lc-primary">Сохранить</button></div></form>`
    if(data.plan.object_id)for(const el of dialog.querySelectorAll('[name=stage],[name=point]'))el.disabled=true
    const kind=dialog.querySelector('[name=kind]')
    if(decision)setupProtocol(dialog.querySelector('form')).catch(e=>notice(e.message))
    if(kind){
      const dependencies=dialog.querySelector('[name=depends]')?.closest('details')
      const boxes=[...dialog.querySelectorAll('[name=depends]')]
      const search=document.createElement('input')
      search.type='search'
      search.dataset.linkFilter=''
      search.placeholder='Найти основание по типу или названию'
      search.setAttribute('aria-label','Поиск оснований')
      dependencies?.querySelector('summary').after(search)
      search.oninput=()=>{
        const q=search.value.toLocaleLowerCase('ru').trim()
        for(const box of boxes){
          const label=box.closest('label')
          label.hidden=box.disabled||(!box.checked&&!label.textContent.toLocaleLowerCase('ru').includes(q))
        }
      }
      sourcePicker(dialog.querySelector('[data-comms]'),report?.external[row.id]?.communications||[])
      if(row.id)kind.disabled=true
      kind.onchange=()=>{
        const order={
          instruction:['issuer','event_on','due_on','assessment'],
          attachment_check:['attachment_name','mark_type','mark_name','inventory_name','mark_sheets','inventory_sheets','mark_copies','inventory_copies'],
          filing:['file_index','file_year','position_title','event_on'],
          complaint:['claim_no','applicant','event_on','due_on','request_text','letter_no','letter_on'],
          complaint_event:['response_step','assessment','event_on','sequence','next_step','reply_to_no','reply_to_on'],
          batch_hold:['route','assessment','cause_code','incident_ref','prevention_ref','quantity','unit','location','isolation','label_no','event_on','sequence'],
          service_issue:['event_on','assessment','cause_code','incident_ref','prevention_ref'],
          hold_action:['measure','assessment','event_on','sequence','method','finding','indicator','due_on']
        }
        const extra=order[kind.value]||data.schema.extra[kind.value]||[]
        const group=groups().find(g=>Object.hasOwn(g.kinds,kind.value))
        const mandatory=group?.required[kind.value]||[]
        $('[data-hint]').textContent=group?.hints[kind.value]||''
        if(dependencies&&(group===data.schema.appraisal||group===data.schema.supply))dependencies.open=true
        if(['communication','complaint'].includes(kind.value))dialog.querySelector('[data-comms]').open=true
        search.value=''
        for(const box of boxes){
          box.disabled=kind.value==='defect_group'&&!rows[box.value]?.confirmed
          if(!row.id&&kind.value==='hold_action'){
            const ref=rows[box.value]
            box.disabled=context&&initialKind==='hold_action'?!(ref.id===context||ref.kind==='hold_action'&&ref.depends.includes(context)):
              !['batch_hold','hold_action'].includes(ref.kind)
          }
          if(!row.id&&kind.value==='batch_hold')box.disabled=rows[box.value].kind!=='delivery'
          const ref=rows[box.value]
          if(!row.id&&kind.value==='instruction')box.disabled=ref.kind!=='complaint'
          if(!row.id&&kind.value==='instruction_action')box.disabled=ref.kind!=='instruction'
          if(!row.id&&kind.value==='attachment_check')box.disabled=ref.kind!=='complaint'&&
            !(ref.kind==='complaint_event'&&ref.communications?.some(a=>a.channel==='outlook'))
          if(!row.id&&kind.value==='filing')box.disabled=ref.kind!=='complaint'&&ref.response_step!=='close_case'
          if(!row.id&&kind.value==='replacement')box.disabled=!['delivery','claim_share'].includes(ref.kind)&&ref.measure!=='claim'
          if(!row.id&&kind.value==='claim_share')box.disabled=!['delivery','serial_item'].includes(ref.kind)&&ref.measure!=='claim'
          if(!row.id&&kind.value==='complaint_event'){
            box.disabled=initialKind==='complaint_event'&&context?!row.depends.includes(ref.id):!['complaint','complaint_event'].includes(ref.kind)
          }
          if(!row.id&&kind.value==='service_issue')box.disabled=ref.kind!=='serial_item'
          if(!row.id&&kind.value==='consumer_notice')box.disabled=ref.kind!=='service_issue'
          box.closest('label').hidden=box.disabled
          if(box.disabled)box.checked=false
        }
        search.hidden=boxes.filter(b=>!b.disabled).length<7
        $('[data-extra]').innerHTML=extra.map(k=>{
          if(k==='prevention_ref')return select(k,{'':'Без связи',...(row[k]?{[row[k]]:'Ранее выбранная мера'}:{})},row[k])
          if(k==='target_kind')return select(k,Object.fromEntries(Object.entries(kinds).filter(([id])=>id!=='exchange_rule')),row[k]||'delivery')
          if(k==='required_fields')return '<fieldset data-require-fields><legend>Необходимые поля</legend><div class="lc-choices"></div></fieldset>'
          const names={instruction:{assessment:'Поручение',due_on:'Срок исполнения',event_on:'Дата резолюции'},
            complaint:{claim_no:'Номер обращения',event_on:'Дата получения',due_on:'Ответить до'},
            complaint_event:{assessment:'Содержание действия или мотивы решения'},
            replacement:{event_on:'Дата сверки',due_on:'Срок восполнения',assessment:'Решение специалиста'},
            hold_action:{due_on:'Срок проверки меры'},service_issue:{assessment:'Описание дефекта'}}
          if(names[kind.value]?.[k])return field(k,row[k],mandatory.includes(k),names[kind.value][k],k.endsWith('_on')?'date':'text')
          if(k==='assessment'&&group)return field(k,row[k],mandatory.includes(k),group.labels[k]||'Обоснование оценки')
          if(k==='selected_source'||k==='base_source'){
            const types=k==='base_source'?['energy_option']:['equipment','spec_item','catalog_item','serial_item','delivery']
            const sources=list.filter(r=>types.includes(r.kind))
            return `<label>${esc(labels[k])}<select name="${k}">${opt('','Выберите источник')+sources.map(r=>opt(r.id,[r.title,r.model].filter(Boolean).join(' · '),row[k])).join('')}</select></label>`
          }
          if(k.endsWith('_source'))return `<label>${esc(labels[k])}<select name="${k}">${opt('','Без документа')}${Object.values(rows).filter(r=>r.id!==row.id&&r.document).map(r=>opt(r.id,r.title+' · '+r.document.locator,row[k])).join('')}</select></label>`
          if(k==='confirmed')return `<label><input type="checkbox" required name="confirmed" ${row.confirmed?'checked':''}> Дефект подтверждён проверкой</label>`
          if(k==='assessment')return `<label>${kind.value==='defect_group'?'Обоснование совместного влияния':'Обоснование оценки'}<textarea required name="assessment">${esc(row.assessment)}</textarea></label>`
          if(k==='kit_item'||(row.kit_item&&['role','object_id','task_id','kit_run'].includes(k)))return ''
          if(k==='share')return `<label><input name="share" type="checkbox" ${row.share?'checked':''}> Разрешить общий поиск по проектам</label>`
          if(k==='task_id')return `<label>Задача проверки<select name="task_id">${opt('','Пока без задачи')}${row.task_id?opt(row.task_id,row.task_id,row.task_id):''}</select></label>`
          if(data.schema.options[k]){
            if(k==='response_step'&&context&&initialKind==='complaint_event'){
              const allowed=report.supply.aftercare.complaints[context].next_steps||data.schema.options[k]
              const choices=Object.fromEntries(allowed.map(v=>[v,options[v]]))
              return select(k,allowed.length===1?choices:{'':'Выберите действие',...choices},row[k])
            }
            const choices=Object.fromEntries(data.schema.options[k].map(v=>[v,options[v]]))
            return select(k,['rule','role'].includes(k)?choices:{'':'Не определено',...choices},row[k])
          }
          return field(k,k==='box'?row.box?.join(' '):row[k],mandatory.includes(k),group?.labels[k]||labels[k],dates.includes(k)||k.endsWith('_on')?'date':'text')
        }).join('')
        for(const key of mandatory){
          const el=dialog.querySelector(`[name="${key}"]`)
          if(el)el.required=true
        }
        const prevention=dialog.querySelector('[name=prevention_ref]')
        if(prevention){
          prevention.disabled=true
          get('structure/project-bi',{view:'measures'}).then(data=>{
            if(!prevention.isConnected)return
            const names=new Map(data.plans.map(p=>[p.id,p.name]))
            const choices=data.items.filter(i=>i.plan_id!==planId)
            const selected=row.prevention_ref
            prevention.innerHTML=opt('','Без связи',selected)+
              (selected&&!choices.some(i=>i.ref===selected)?opt(selected,'Мера недоступна · перепроверить',selected):'')+
              choices.map(i=>opt(i.ref,[names.get(i.plan_id),i.title,i.code,i.event_on].join(' · '),selected)).join('')
          }).catch(e=>notice(e.message)).finally(()=>{prevention.disabled=false})
        }
        const step=dialog.querySelector('[name=response_step]')
        if(step){
          step.onchange=()=>{
            const reply=['reply_sent','reply_draft'].includes(step.value)
            for(const input of dialog.querySelectorAll('[name=reply_to_no],[name=reply_to_on]')){
              input.disabled=!reply
              input.closest('label').hidden=!reply
            }
            dialog.querySelector('[name=next_step]').required=['decline','reopen_case'].includes(step.value)
          }
          step.onchange()
        }
        const measure=dialog.querySelector('[name=measure]')
        if(measure){
          const result=dialog.querySelector('[name=finding]')
          measure.onchange=()=>{
            result.disabled=measure.value!=='retest'
            result.closest('label').hidden=result.disabled
            for(const input of dialog.querySelectorAll('[name=indicator],[name=due_on]')){
              input.disabled=measure.value!=='prevention'
              input.closest('label').hidden=input.disabled
            }
          }
          measure.onchange()
        }
        const route=dialog.querySelector('[name=route]')
        if(route){
          const isolation=dialog.querySelector('[name=isolation]')
          route.onchange=()=>{
            isolation.disabled=route.value==='direct_return'
            isolation.closest('label').hidden=isolation.disabled
          }
          route.onchange()
        }
        const target=$('[name=target_kind]')
        if(target){
          target.onchange=()=>{
            const keys=[...data.schema.common,...(data.schema.extra[target.value]||[])].filter(k=>!['id','kind'].includes(k))
            $('[data-require-fields] .lc-choices').innerHTML=keys.map(k=>`<label><input name="required_fields" type="checkbox" value="${esc(k)}" ${row.required_fields?.split(',').includes(k)?'checked':''}>${esc(labels[k]||k)}</label>`).join('')
          }
          target.onchange()
        }
        const tasks=$('[name=task_id]')
        if(tasks)(async()=>{
          let offset=0
          do{
            const page=await get('structure/tasks',{offset,limit:50,...(data.plan.object_id?{object_id:data.plan.object_id}:{})})
            if(!tasks.isConnected)return
            for(const item of page.items){
              if(item.task_id===row.task_id)tasks.options[1].textContent=item.title
              else tasks.add(new Option(item.title,item.task_id))
            }
            offset=page.next_offset
          }while(offset!=null)
        })().catch(e=>notice(e.message))
      }
      kind.onchange()
    }
    dialog.showModal()
  }
  async function submit(form){
    if(form.querySelector('[name=prevention_ref]:disabled'))return notice('Подождите загрузки корректирующих мер')
    const f=new FormData(form),value=k=>String(f.get(k)||'').trim()
    if(form.hasAttribute('data-search')){
      const result=await post('lessons',{query:value('query'),projects:f.getAll('projects')})
      if(!form.isConnected)return
      $('[data-found]').innerHTML=result.items.map(r=>`<h3><a href="/?${esc(new URLSearchParams({project:r.project_id,lc_plan:r.plan_id,lc_item:r.id}))}#lifecycle">${esc(r.title)}</a></h3><p>${esc(projects.find(p=>p.id===r.project_id)?.name)} · № ${r.revision}</p><p>${esc(r.context)} ${esc(r.basis)}</p>`).join('')||blank('Нет совпадений')
      return
    }
    const action=form.dataset.action
    const meta={actor:value('actor'),reason:value('reason'),request_id:crypto.randomUUID()}
    if(action==='decision'){
      await post('lifecycle-decision',{...meta,revision:snap.revision,stamp:report.stamp,protocol:value('protocol'),risks:value('risks'),outcome:value('outcome'),details:protocolDetails(form,f,value)})
    }else{
      const payload={...meta,expected_revision:snap.revision,title:value('version')||snap.title,stage:value('stage')||snap.stage,point:value('point')||snap.point,records:[],remove:[]}
      if(action==='kit'){
        payload.kit_selection={run_id:value('run_id'),requirement_id:value('requirement_id'),conditions:f.getAll('conditions')}
      }else if(f.has('exclude'))payload.remove=[selected]
      else if(action!=='renew'){
        const id=action==='edit'?selected:crypto.randomUUID(),kind=form.elements.kind.value
        const card={id,kind,depends:f.getAll('depends')}
        if(f.has('communications'))card.communications=f.getAll('communications').map(s=>JSON.parse(s))
        if(rows[id]?.kit_item)for(const k of ['kit_item','role','object_id','kit_run'])card[k]=rows[id][k]
        for(const k of ['title','basis','owner','reviewer',...(data.schema.extra[kind]||[])]){
          if(k==='required_fields'){card[k]=f.getAll(k).join(',');continue}
          if(value(k))card[k]=['share','confirmed'].includes(k)?true:k==='box'?value(k).split(/\s+/).map(Number):value(k)
          if(k.endsWith('_source')&&card[k]&&!card.depends.includes(card[k]))card.depends.push(card[k])
        }
        if(value('document'))card.document={...JSON.parse(value('document')),locator:value('locator')}
        if(value('register_id')||value('row_id'))card.register={register_id:value('register_id'),row_id:value('row_id')}
        payload.records.push(card)
      }
      const result=await post('lifecycle',payload)
      if(result.unchanged){notice('Эти условия уже есть в плане. Версия не изменилась.');return}
      if(action==='kit')tab='control'
      if(payload.records.length){selected=payload.records[0].id;if(!['supply','quality','appraisal'].includes(tab))tab='model';filter=''}
    }
    $('dialog').close()
    version=undefined
    other=undefined
    await load()
  }
  host.onsubmit=async e=>{
    e.preventDefault()
    if(busy)return
    busy=true
    const form=e.target
    const submitter=e.submitter
    if(submitter)submitter.disabled=true
    try{await submit(form)}catch(err){notice(err.message)}
    finally{busy=false;if(submitter)submitter.disabled=false}
  }
  host.oninput=e=>{if(e.target.matches('[data-index-search]')){filter=e.target.value;index()}}
  host.onchange=e=>{
    if(e.target.matches('[data-tab-select]'))return host.querySelector(`nav [data-key="${e.target.value}"]`).click()
    if(e.target.matches('[data-plan]'))return location.assign('/?'+new URLSearchParams({project,lc_plan:e.target.value,lc_tab:tab})+'#lifecycle')
    if(e.target.matches('[data-all]'))for(const item of e.target.form.querySelectorAll('[name=conditions]'))item.checked=e.target.checked
    if(e.target.name==='conditions'){
      const all=$('[data-all]'),checks=[...e.target.form.querySelectorAll('[name=conditions]')]
      all.checked=checks.every(i=>i.checked)
      all.indeterminate=!all.checked&&checks.some(i=>i.checked)
    }
    if(e.target.matches('[data-version]')){version=Number(e.target.value);other=tab==='history'?version-1:undefined}
    else if(e.target.matches('[data-compare]'))other=Number(e.target.value)
    else return
    load().catch(err=>notice(err.message))
  }
  host.onclick=async e=>{
    const target=e.target.closest('[data-do]')
    for(const menu of host.querySelectorAll('.lc-menu[open]'))if(target||!menu.contains(e.target))menu.open=false
    if(!target||busy)return
    const {do:action,key}=target.dataset
    try{
      if(action==='handover')return handover.open(key,Number(target.dataset.index))
      if(action==='pick'){selected=key;tab='model';render()}
      if(action==='volume-jump')$(`[data-statement="${CSS.escape(key)}"]`)?.scrollIntoView({block:'start'})
      if(['volume-add','volume-remove','volume-edit'].includes(action))volumePanel.open(action,key,target.dataset.line)
      if(action==='tab'){
        tab=key
        if(tab==='history'){other=Math.max(0,snap.revision-1);await load()}
        else render()
      }
      if(action==='latest'){version=undefined;other=tab==='history'?data.head-1:undefined;await load()}
      if(['add','edit','decision','renew'].includes(action))edit(action)
      if(action==='add-kind')edit('add',key,target.dataset.context)
      if(action==='kit')await openKit()
      if(action==='read-ref'){
        const dialog=$('dialog'),ref=JSON.parse(key)
        const read=async(page,offset=0)=>{
          const doc=await get('source',{...ref,page,offset})
          if(!dialog.isConnected)return
          dialog.innerHTML=`<div class="lc-row"><strong>${esc(doc.source_path)}</strong>${button('close','Закрыть')}</div>
            <p>Сохранённый текст · блок ${page}</p><p>${esc(doc.text)}</p>
            <div class="lc-row"><button data-prev type="button" ${page===1&&!offset?'disabled':''}>Назад</button>
            <button type="button" data-forward>Далее</button></div><p role="status"></p>`
          const step=(p,o)=>read(p,o).catch(()=>{dialog.querySelector('[role=status]').textContent='Блок недоступен или достигнут конец документа.'})
          dialog.querySelector('[data-prev]').onclick=()=>offset?step(page,Math.max(0,offset-6000)):step(page-1,0)
          dialog.querySelector('[data-forward]').onclick=()=>doc.next_offset==null?step(page+1,0):step(page,doc.next_offset)
          if(!dialog.open)dialog.showModal()
          dialog.scrollTop=0
        }
        await read(1)
      }
      if(action==='close')$('dialog').close()
      if(action==='draft'){
        const {request_id,task,reason,source}=data.workflow.actions[key]
        target.disabled=true
        try{await post('meetings/propose',{request_id,task,reason,source});await load()}
        finally{target.disabled=false}
      }
      if(action==='docs'){
        const picker=$('[name=document]')
        const page=await get('documents',{q:$('[name=lookup]').value})
        if(!picker.isConnected)return
        for(const el of [picker,picker.form.elements.authority].filter(Boolean)){
          for(const doc of page.documents)if(doc.sha256){
            const value=JSON.stringify({doc_id:doc.doc_id,sha256:doc.sha256})
            if(!Array.from(el.options).some(o=>o.value===value))el.add(new Option(doc.relative_path,value))
          }
        }
        notice(page.total?`Найдено файлов ${page.total}. Показаны доступные из первых 30.`:'Документы не найдены')
      }
    }catch(err){notice(err.message)}
  }
  host.onkeydown=e=>{
    if(e.key==='Escape')for(const el of host.querySelectorAll('.lc-menu[open]')){el.open=false;el.querySelector('summary').focus()}
  }
  host.onfocusout=e=>{
    const menu=e.target.closest('.lc-menu')
    if(menu&&e.relatedTarget&&!menu.contains(e.relatedTarget))menu.open=false
  }
  return load()
}

export async function mountObjectPlans(host,project,objectId,name){
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
  const url=(path,params={})=>'/api/structure/'+path+'?'+new URLSearchParams({project_id:project,...params})
  const link=(plan,extra={})=>'/?'+new URLSearchParams({project,lc_plan:plan,...extra})+'#lifecycle'
  async function request(path,params,options){
    const response=await fetch(url(path,params),options),body=await response.json()
    if(!response.ok)throw Error(body.error)
    return body
  }
  const {items}=await request('lifecycle-plans',{object_id:objectId})
  if(!host.isConnected)return
  host.innerHTML=`<h4>Планы проверки</h4>${items.map(p=>`<details data-plan-summary="${esc(p.plan_id)}">
    <summary>${esc(p.name)} · ${esc(p.stage)} · ${p.point==='TPKR'?'ТПКР':'ТПР'} · ${p.head?'№ '+p.head:'Без записей'}</summary>
    <p>Ответственный · ${esc(p.owner)} · <a href="${esc(link(p.plan_id))}">Открыть план</a></p>
    <div role="status"></div></details>`).join('')}
    <details><summary>Создать план проверки</summary>
    <form class="project-object-review-form" data-new-plan>
      <label>Цель проверки<input name="name" required maxlength="200" placeholder="${esc(name)}"></label>
      <label>Этап<input name="stage" required maxlength="200"></label>
      <details><summary>Жизненный цикл объекта и цикл ИМ</summary>
        <label>Фаза объекта<input name="phase" maxlength="200" placeholder="Реализация"></label>
        <label>Стадия объекта<input name="object_stage" maxlength="200" placeholder="Строительство"></label>
        <label>Цикл ИМ<input name="model_cycle" maxlength="200" placeholder="Повторная проверка поставки"></label>
        <label>Основание для продолжения<select name="previous_plan"><option value="">Первый цикл</option>
        ${items.filter(p=>p.head).map(p=>`<option value="${esc(p.plan_id)}">${esc(p.name)} · № ${p.head}</option>`).join('')}</select></label>
      </details>
      <label>Точка решения<select name="point"><option value="TPR">ТПР · этап</option><option value="TPKR">ТПКР · стадия или фаза</option></select></label>
      <label>Ответственный<input name="owner" required maxlength="200"></label>
      <p role="alert"></p><button type="submit">Создать план</button></form></details>`
  const form=host.querySelector('form')
  const plan_id=crypto.randomUUID()
  form.onsubmit=async e=>{
    e.preventDefault()
    const button=form.querySelector('button')
    if(button.disabled)return
    button.disabled=true
    try{
      const {write_token}=await request('config')
      if(!form.isConnected)return
      const {phase,object_stage,model_cycle,previous_plan,...fields}=Object.fromEntries(new FormData(form))
      if(phase||object_stage||model_cycle||previous_plan){
        if(!phase||!object_stage||!model_cycle)throw Error('Заполните фазу, стадию объекта и название цикла ИМ')
        fields.cycle={phase,object_stage,model_cycle}
        if(previous_plan)Object.assign(fields.cycle,{previous_plan,previous_revision:items.find(p=>p.plan_id===previous_plan).head})
      }
      await request('lifecycle-plans',{}, {method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':write_token},
        body:JSON.stringify({...fields,plan_id,object_id:objectId})})
      if(form.isConnected)location.assign(link(plan_id))
    }catch(error){form.querySelector('[role=alert]').textContent=error.message;button.disabled=false}
  }
  for(const panel of host.querySelectorAll('[data-plan-summary]'))panel.ontoggle=async()=>{
    if(!panel.open)return
    const id=panel.dataset.planSummary,slot=panel.querySelector('[role=status]')
    slot.textContent='Проверяем основания…'
    try{
      const {snapshot,report}=await request('lifecycle',{plan_id:id})
      if(!snapshot.revision){slot.textContent='Добавьте первое требование в плане.';return}
      const card=key=>`<a href="${esc(link(id,{lc_item:key,lc_version:snapshot.revision}))}">${esc(snapshot.rows[key].title)}</a>`
      slot.innerHTML=`<p><a href="${esc(link(id,{lc_control:1,lc_version:snapshot.revision}))}">Контроль · версия ${snapshot.revision}</a></p>`+
        Object.entries(report.readiness.groups).map(([role,group])=>`<p>${role==='verification'?'Верификация':'Валидация'} · ${group.tasks.length?
          `совпало ${group.total-group.unresolved} из ${group.total}`:'задачи не назначены'}</p>`+
          group.tasks.map(t=>t.issues.map(i=>{
            const href=url('report',{task_id:t.task_id,revision:t.revision,format:'html'})+'#unit-'+encodeURIComponent(i.unit_id)
            return `<p><a target="_blank" rel="noopener" href="${esc(href)}">${esc(t.title)} · ${esc(i.title)}</a> · ${esc(issueReasons[i.reason]||'Проверить')}</p>`
          }).join('')).join('')).join('')+
        report.issues.map(i=>`<p>${card(i.id)} · ${esc(i.message)}</p>`).join('')+
        Object.keys(snapshot.rows).filter(k=>report.external[k].kit&&report.external[k].matched&&!report.stale[k])
          .map(k=>`<p>${card(k)} · совпадение</p>`).join('')
    }catch(error){slot.textContent=error.message}
  }
}
