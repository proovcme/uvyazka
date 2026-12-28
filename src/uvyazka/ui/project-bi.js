// Read-only dashboard. Display, filters and export use the same set of rows.
const styles='/project-bi.css'
if(!document.querySelector(`link[href="${styles}"]`)){
  const link=document.createElement('link')
  link.rel='stylesheet'
  link.href=styles
  document.head.append(link)
}
const day=s=>s?s.slice(0,10).split('-').reverse().join('.'):'—'
const format=n=>Number(n).toLocaleString('ru-RU')
const normalize=s=>s.toLocaleLowerCase('ru').replaceAll('ё','е')
const part=(count,total)=>total?100*count/total:0

function download(data,plans,rows){
  const lines=[['Проект','Дата сводки','Объект','Этап','План','Код плана','Версия','Сохранено','Показатель','Код записи','Запись','Ответственный','Причина','Срок','Выполнено','Проектный объём','Договор','Факт','Предъявлено','Единица','Перепроверить']]
  for(const r of rows){
    const p=plans.get(r.plan_id)
    lines.push([data.project_id,data.date,p.object_name,p.stage,p.name,p.id,p.revision,p.saved,data.metrics[r.metric],r.key,
      r.title,r.owner,r.reason,r.due,r.completed,r.design,r.contract,r.actual,r.claimed,r.unit,r.stale?'Да':'Нет'])
  }
  exportCSV(lines,data.date)
}

function exportCSV(lines,label){
  function quote(v){
    let text=String(v??'')
    if(/^\s*[=+@-]/.test(text)&&!/^-\d+(\.\d+)?$/.test(text))text="'"+text
    return '"'+text.replaceAll('"','""')+'"'
  }
  const file=new Blob(['\uFEFF',lines.map(row=>row.map(quote).join(';')).join('\r\n')],{type:'text/csv;charset=utf-8'})
  const url=URL.createObjectURL(file)
  const a=document.createElement('a')
  a.href=url
  a.download=`Увязка-BI-${label}.csv`
  a.click()
  setTimeout(()=>URL.revokeObjectURL(url),2000)
}

export async function mount(host,project,esc){
  host.className='bi'
  host.innerHTML=`<div class="bi-modes">
    <div role="group" aria-label="Раздел BI"><button data-mode="control">Сегодня</button><button data-mode="summary">Показатели</button>
    <button data-mode="time">Машина времени</button><button data-mode="weekly">По неделям</button><button data-mode="changes">Сравнение</button>
    <button data-mode="repeats">Повторы</button><button data-mode="reports">Отчёты</button></div>
    <form><label hidden>С <input type="date" name="start" required></label>
    <label>На <input type="date" name="end" required></label><button>Показать</button></form></div>
    <div data-report></div>`
  const form=host.querySelector('form'),{start,end}=form.elements
  const url=new URL(location.href)
  let mode=url.searchParams.get('bi_view')
  if(!['changes','repeats','reports','weekly','summary','control','time'].includes(mode))mode=url.searchParams.has('bi_end')?'summary':'control'
  const css='/report-control.css'
  if(!document.querySelector(`link[href="${css}"]`)){
    const sheet=document.createElement('link')
    sheet.rel='stylesheet'
    sheet.href=css
    document.head.append(sheet)
  }
  let weeks=8
  start.value=url.searchParams.get('bi_start')||''
  end.value=url.searchParams.get('bi_end')||''
  async function load(){
    const node=document.createElement('div')
    host.querySelector('[data-report]').replaceChildren(node)
    node.innerHTML='<p class="bi-empty" role="status">Загружаем данные…</p>'
    const compare=mode==='changes'
    form.hidden=['reports','control','time'].includes(mode)
    start.disabled=start.parentElement.hidden=!compare
    end.parentElement.firstChild.textContent=compare?'По ':'На '
    for(const b of host.querySelectorAll('[data-mode]'))b.setAttribute('aria-pressed',String(b.dataset.mode===mode))
    const params=new URLSearchParams({project_id:project})
    if(end.value&&mode!=='reports')params.set('as_of',end.value)
    if(mode==='repeats')params.set('view','repeats')
    if(mode==='weekly'){
      params.set('view','weekly')
      params.set('weeks',weeks)
    }
    try{
      if(mode==='time'){
        const {mountTime}=await import('/project-time.js')
        if(node.isConnected)await mountTime(node,project,esc,exportCSV)
        return
      }
      if(mode==='control'){
        const current=new URL(location.href)
        for(const k of ['bi_view','bi_end','bi_start','edition'])current.searchParams.delete(k)
        history.replaceState(null,'',current)
        const {controlPanel}=await import('/report-control.js')
        if(node.isConnected)await controlPanel(node,project,esc)
        return
      }
      if(compare&&(!start.value||!end.value)){
        const info=await fetch('/api/structure/project-bi?'+params)
        const result=await info.json()
        if(!node.isConnected)return
        if(!info.ok)throw Error(result.error)
        end.value=result.date
        start.value=new Date(Date.parse(end.value)-7*86400000).toISOString().slice(0,10)
      }
      if(compare&&(!start.value||!end.value||start.value>=end.value))throw Error('Выберите две даты. Первая должна быть раньше второй.')
      if(compare)params.set('compare_to',start.value)
      const res=await fetch('/api/structure/project-bi?'+params)
      const data=await res.json()
      if(!node.isConnected)return
      if(!res.ok)throw Error(data.error||'Не удалось загрузить данные проекта')
      end.max=start.max=data.today
      end.value=data.date
      const current=new URL(location.href)
      if(mode!=='reports')current.searchParams.delete('edition')
      for(const [key,value] of Object.entries({bi_view:mode,bi_start:data.compare_to,bi_end:data.date===data.today?'':data.date})){
        if(value)current.searchParams.set(key,value)
        else current.searchParams.delete(key)
      }
      history.replaceState(null,'',current)
      if(!start.value)start.value=new Date(Date.parse(data.date)-7*86400000).toISOString().slice(0,10)
      if(mode==='summary')summary(node,project,esc,data)
      else if(mode==='weekly')weekly(node,project,esc,data,exportCSV,n=>{weeks=n;load()})
      else if(mode==='reports'){
        const {reportPanel}=await import('/project-reports.js')
        if(node.isConnected)await reportPanel(node,project,esc,data)
      }
      else historyPanel(node,project,esc,data)
    }catch(error){
      node.innerHTML=`<p class="bi-empty" role="alert">${esc(error.message)}</p>`
    }
  }
  form.onsubmit=e=>{e.preventDefault();load()}
  for(const button of host.querySelectorAll('[data-mode]'))button.onclick=()=>{mode=button.dataset.mode;load()}
  await load()
}

function summary(host,project,esc,data){
  if(!data.plans.length){
    host.innerHTML='<section class="panel bi-empty"><h2>Пока нет сохранённых планов</h2><p>После первой версии здесь появятся показатели контроля.</p><a href="#lifecycle">Открыть требования и решения →</a></section>'
    return
  }
  const $=s=>host.querySelector(s)
  const plans=new Map(data.plans.map(p=>[p.id,p]))
  const types=Object.keys(data.metrics)
  const notes={deadline:'Позже срока или без отметки',volume:'Работы с разными объёмами',decision:'Нет решения, возврат или новая версия',review:'По сохранённым проверкам'}
  const options=items=>items.map(([v,name])=>`<option value="${esc(v)}">${esc(name)}</option>`).join('')
  const objects=[...new Map(data.plans.map(p=>[p.object_id||'',''+(p.object_name||'Без привязки к объекту')]))]
  host.innerHTML=`<div class="bi-toolbar">
    <select aria-label="Объект" data-object><option value="*">Все объекты</option>${options(objects)}</select>
    <select aria-label="Этап проекта" data-stage><option value="*">Все этапы</option>${options([...new Set(data.plans.map(p=>p.stage))].map(s=>[s,s]))}</select>
    <button data-reset>Сбросить</button>
    <span>Срез на ${day(data.date)}</span><button data-export>Выгрузить CSV ↓</button></div>
    <div class="bi-grid" data-metrics></div>
    <div class="bi-charts"><section class="panel"><div class="bi-heading"><h2>По планам</h2><small data-plan-count></small></div>
    <div class="bi-bars"></div></section>
    <section class="panel"><div class="bi-heading"><h2>По показателям</h2></div><div class="bi-split"></div></section></div>
    <section class="panel bi-detail">
      <div class="bi-heading"><h2 data-heading></h2><input type="search" aria-label="Поиск по детализации" placeholder="Запись, причина или ответственный…"></div>
      <div data-lines></div><div class="bi-foot"><span role="status"></span><button data-back>Назад</button><button data-forward>Далее</button></div>
    </section><p class="bi-note">${esc(data.warning)} В диаграммах считаются строки контроля. Одна работа может попасть в несколько показателей. CSV включает всю отфильтрованную детализацию.</p>`
  let metric='',plan='',offset=0,scope=[],shown=[]
  const pageSize=12
  const href=r=>{
    const params=new URLSearchParams({project,lc_plan:r.plan_id,lc_version:r.revision,lc_tab:r.key?'model':'control'})
    if(r.key)params.set('lc_item',r.key)
    return '/?'+params+'#lifecycle'
  }
  function detail(){
    const term=normalize($('input').value.trim())
    shown=scope.filter(r=>(!plan||plan===r.plan_id)&&(!metric||r.metric===metric)&&
      normalize([r.title,r.reason,r.owner,plans.get(r.plan_id).name,r.protocol].join(' ')).includes(term))
    $('[data-heading]').textContent=(data.metrics[metric]||'Детализация')+(plan?' · '+plans.get(plan).name:'')
    const lines=shown.slice(offset,offset+pageSize).map(r=>{
      const p=plans.get(r.plan_id)
      const quantities=r.metric==='volume'?`<small>${[['Проект',r.design],['Договор',r.contract],['Факт',r.actual],['Предъявлено',r.claimed]].map(([label,v])=>label+' '+esc(v??'—')).join(' · ')} ${esc(r.unit)}</small>`:''
      return `<tr><td><a href="${esc(href(r))}">${esc(r.title)} ↗</a><small>${esc(p.name)} · № ${p.revision}</small></td>
        <td><span class="bi-type" data-type="${r.metric}">${data.metrics[r.metric]}</span><div>${esc(r.reason)}</div>${quantities}
        ${r.protocol?`<small>${esc(r.protocol)}</small>`:''}${r.stale?'<small>Нужна перепроверка</small>':''}</td>
        <td>${esc(r.owner||'—')}</td><td>${day(r.due)}${r.completed?`<small>Факт ${day(r.completed)}</small>`:''}</td></tr>`
    }).join('')
    $('[data-lines]').innerHTML=lines?`<table data-server-table><thead><tr><th>Запись и версия</th><th>Что проверить</th><th>Ответственный</th><th>Срок</th></tr></thead><tbody>${lines}</tbody></table>`:
      '<p class="bi-empty">В этой выборке строк нет. Измените условия или сбросьте фильтры.</p>'
    $('.bi-foot span').textContent=shown.length?`${offset+1}–${Math.min(offset+pageSize,shown.length)} из ${format(shown.length)}`:'Строк нет'
    $('[data-back]').disabled=offset===0
    $('[data-forward]').disabled=offset+pageSize>=shown.length
    $('[data-export]').disabled=!shown.length
    $('[data-export]').textContent=`Выгрузить CSV · ${format(shown.length)} ↓`
  }
  function render(){
    const object=$('[data-object]').value,stage=$('[data-stage]').value
    const list=data.plans.filter(p=>(object==='*'||(p.object_id||'')===object)&&(stage==='*'||p.stage===stage))
    const ids=new Set(list.map(p=>p.id))
    scope=data.items.filter(r=>ids.has(r.plan_id))
    if(!ids.has(plan))plan=''
    offset=0
    const counts=Object.fromEntries(types.map(k=>[k,list.reduce((a,p)=>a+p.counts[k],0)]))
    const metricButton=(k,compact)=>`<button data-type="${k}" data-metric="${k}" aria-pressed="${metric===k}"><span>${data.metrics[k]}</span><strong>${format(counts[k])}</strong>${compact?'':`<small>${notes[k]}</small>`}</button>`
    $('[data-metrics]').innerHTML=types.map(k=>metricButton(k,false)).join('')
    const bars=list.map(p=>({p,n:metric?p.counts[metric]:Object.values(p.counts).reduce((a,b)=>a+b,0)})).sort((a,b)=>b.n-a.n)
    $('[data-plan-count]').textContent=`Планов · ${bars.length}`
    $('.bi-bars').innerHTML=bars.map(({p,n})=>`<button data-plan="${esc(p.id)}" aria-pressed="${p.id===plan}" title="${esc(p.name)} · № ${p.revision}"><span>${esc(p.name)}</span>
      <span class="bi-track">${types.filter(k=>!metric||metric===k).map(k=>`<i data-type="${k}" style="width:${part(p.counts[k],bars[0].n)}%"></i>`).join('')}</span><b>${n}</b></button>`).join('')||'<p class="bi-empty">Нет планов на этом этапе</p>'
    let from=0
    const stops=types.map(k=>{
      const start=from
      from+=part(counts[k],scope.length)
      return `var(--bi-${k}) ${start}% ${from}%`
    })
    $('.bi-split').innerHTML=`<div class="bi-ring" style="background:${scope.length?'conic-gradient('+stops.join(',')+')':'var(--bg)'}"><div><strong>${format(scope.length)}</strong><small>строк</small></div></div>
      <div class="bi-key">${types.map(k=>metricButton(k,true)).join('')}</div>`
    $('[data-reset]').disabled=!plan&&!metric&&object==='*'&&stage==='*'&&!$('input').value
    detail()
  }
  host.onclick=e=>{
    const b=e.target.closest('button')
    if(!b)return
    if(b.hasAttribute('data-export'))return download(data,plans,shown)
    if(b.hasAttribute('data-back')||b.hasAttribute('data-forward')){
      offset+=b.hasAttribute('data-back')?-pageSize:pageSize
      detail()
      return
    }
    if(b.dataset.plan){
      plan=plan===b.dataset.plan?'':b.dataset.plan
      for(const row of host.querySelectorAll('[data-plan]'))row.setAttribute('aria-pressed',String(row.dataset.plan===plan))
      offset=0
      detail()
      $('[data-reset]').disabled=false
      if($('.bi-detail').getBoundingClientRect().top>innerHeight-100)$('.bi-detail').scrollIntoView({block:'start'})
      return
    }
    if(b.dataset.metric)metric=metric===b.dataset.metric?'':b.dataset.metric
    if(b.hasAttribute('data-reset')){
      plan=metric=$('input').value=''
      $('[data-object]').value=$('[data-stage]').value='*'
    }
    render()
    if(b.dataset.metric)host.querySelector(`[data-metrics] [data-metric="${b.dataset.metric}"]`).focus({preventScroll:true})
  }
  host.onchange=e=>{if(e.target.matches('select')){plan='';render()}}
  $('input').oninput=()=>{offset=0;detail();$('[data-reset]').disabled=false}
  render()
}

function historyPanel(host,project,esc,data){
  const $=s=>host.querySelector(s)
  const plans=new Map(data.plans.map(p=>[p.id,p]))
  const repeat=data.view==='repeats'
  const metrics=Object.entries(data.metrics)
  const options=list=>list.map(([id,label])=>`<option value="${esc(id)}">${esc(label)}</option>`).join('')
  const link=(plan,revision,key,label,protocol)=>{
    const params=new URLSearchParams({project,lc_plan:plan,lc_version:revision,lc_tab:key?'model':'control'})
    if(key)params.set('lc_item',key)
    if(protocol)params.set('lc_protocol',protocol)
    return `<a href="/?${esc(params.toString())}#lifecycle">${esc(label)} ↗</a>`
  }
  if(!plans.size){
    host.innerHTML='<p class="bi-empty panel">На выбранную дату нет сохранённых версий. Измените дату среза.</p>'
    return
  }
  host.innerHTML=`<div class="bi-toolbar">
    <select data-plan-filter aria-label="План"><option value="">Все планы</option>${options(data.plans.map(p=>[p.id,p.name]))}</select>
    ${repeat?'':`<select data-metric-filter aria-label="Показатель"><option value="">Все показатели</option>${options(metrics)}</select>`}
    <span data-range></span><button data-export>Выгрузить CSV</button></div>
    <div data-chart></div>
    <section class="panel bi-detail">
      <div class="bi-heading"><h2>${repeat?'Случаи после принятия мер':'Изменения по записям'}</h2>
      <input type="search" aria-label="Поиск по детализации" placeholder="${repeat?'Номер, причина или мера…':'Запись, причина или ответственный…'}"></div>
      <div data-events></div><div class="bi-foot"><span role="status"></span><button data-back>Назад</button><button data-forward>Далее</button></div>
    </section>
    <p class="bi-note">${esc(data.warning)}</p>`
  let selected='',scope=[],shown=[],offset=0
  const size=10
  function version(p,revision,d){
    if(!revision)return 'Нет версии'
    const protocol=d?`${link(p.id,d.revision,null,d.protocol,d.id)} · ${d.outcome==='return'?'возврат':'переход'}${d.revision!==revision?' по версии '+d.revision:''}`:'Без протокола'
    return `${link(p.id,revision,null,'Версия '+revision)}<small>${protocol}</small>`
  }
  const states=repeat?{linked:'Повторы',unknown:'Нужна сверка'}:data.changes
  const state=r=>repeat?(r.problem?'unknown':'linked'):r.change
  const controls=()=>`<div class="bi-grid bi-states">${Object.entries(states).map(([k,label])=>`<button data-state="${k}" aria-pressed="${selected===k}">
    <span>${label}</span><strong>${format(scope.filter(r=>state(r)===k).length)}</strong></button>`).join('')}</div>`
  function render(){
    const id=$('[data-plan-filter]').value,metric=$('[data-metric-filter]')?.value
    if(repeat){
      scope=data.items.filter(r=>!id||r.links.some(l=>l.plan_id===id||l.action_plan===id))
      const codes=new Map()
      for(const row of scope)if(!row.problem){
        const code=normalize(row.code.trim().replace(/\s+/g,' ')).toLocaleUpperCase('ru')
        codes.set(code,(codes.get(code)||0)+1)
      }
      const sorted=[...codes].sort((a,b)=>b[1]-a[1])
      $('[data-range]').textContent='На '+day(data.date)
      $('[data-chart]').innerHTML=`<section class="panel bi-causes"><div>${controls()}</div>
        <div><h2>Повторы по коду причины</h2>${sorted.map(([code,n])=>`<div class="bi-cause"><span>${esc(code)}</span>
        <div class="bi-track"><i data-type="review" style="width:${part(n,sorted[0][1])}%"></i></div><b>${n}</b></div>`).join('')||'<p>Подтверждённых связей нет</p>'}</div></section>
        <p class="bi-note">Один номер события учитывается один раз по всему проекту. Выбор плана сохраняет ссылки на другие планы. Повтор требует оценки специалиста.</p>`
    }else{
      const list=data.plans.filter(p=>!id||id===p.id)
      const cohort=list.filter(p=>p.previous_counts)
      const bars=metrics.map(([k,label])=>({k,label,old:cohort.reduce((n,p)=>n+p.previous_counts[k],0),now:cohort.reduce((n,p)=>n+p.counts[k],0)}))
      const max=Math.max(...bars.flatMap(b=>[b.old,b.now]))
      scope=data.items.filter(r=>(!id||r.plan_id===id)&&(!metric||r.metric===metric))
      $('[data-range]').textContent=day(data.compare_to)+' — '+day(data.date)
      $('[data-chart]').innerHTML=`<section class="panel bi-period">
        <div class="bi-heading"><h2>Планы с двумя срезами · ${cohort.length} из ${list.length}</h2>
          <div class="bi-legend"><span>${day(data.compare_to)}</span><span>${day(data.date)}</span></div></div>
        ${cohort.length?bars.map(b=>`<button data-series="${b.k}" aria-pressed="${metric===b.k}">
          <span>${b.label}</span><span class="bi-pair"><i style="width:${part(b.old,max)}%"></i><i style="width:${part(b.now,max)}%"></i></span>
          <b>${b.old} → ${b.now}</b><strong>${b.now>b.old?'+':''}${b.now-b.old}</strong></button>`).join(''):
          '<p class="bi-empty">В начале периода ещё не было версий. Выберите более позднюю дату для сравнения.</p>'}
        <details class="bi-protocols"><summary>Версии и протоколы · ${list.length}</summary>
        ${list.map(p=>`<div class="bi-change"><strong>${esc(p.name)}</strong>
          <div><small>${day(data.compare_to)}</small>${version(p,p.previous_revision,p.previous_decision)}</div>
          <div><small>${day(data.date)}</small>${version(p,p.revision,p.decision)}</div></div>`).join('')}</details>
        </section><p class="bi-note">Диаграмма сравнивает одни и те же планы. Карточки ниже учитывают выбранный показатель и отдельно показывают строки без сравнения. Снятие замечания означает, что проверка больше его не выявила.</p>${controls()}`
    }
    offset=0
    detail()
  }
  function changeRow(r){
    const p=plans.get(r.plan_id)
    function side(item,rev,present){
      if(!item)return present?`<div>${link(p.id,rev,r.key,'Версия '+rev)}<small>Нет этой строки контроля</small></div>`:'<span>—</span>'
      const volumes=item.metric==='volume'?[item.design,item.contract,item.actual,item.claimed].map(x=>x??'—').join(' / ')+' '+(item.unit||''):''
      return `<div>${link(p.id,rev,r.key,'Версия '+rev)}<small>${esc(item.reason)}</small>
        ${volumes?`<small>Проект / договор / факт / акт · ${esc(volumes)}</small>`:''}
        ${item.protocol?`<small>${esc(item.protocol)}</small>`:''}${item.due?`<small>Срок · ${day(item.due)}</small>`:''}</div>`
    }
    return `<article class="bi-change"><div><strong>${esc(r.title)}</strong><small>${esc(p.name)} · ${esc(r.owner||'Без ответственного')}</small>
      <small>${data.metrics[r.metric]}</small></div>
      <div data-side="${day(data.compare_to)}">${side(r.previous,p.previous_revision,r.in_previous)}</div>
      <div data-side="${day(data.date)}">${side(r.current,p.revision,r.in_current)}</div>
      <div><b data-state="${r.change}">${states[r.change]}</b><small>${esc(r.explanation||'')}</small></div></article>`
  }
  function repeatRow(r){
    return `<article class="bi-repeat"><div><strong>${esc(r.incident_ref||'Номер не указан')}</strong>
      <small>${esc(r.problem||'Причина · '+r.code)}</small></div><div>
      ${r.links.map(l=>`<div><small>${esc(plans.get(l.plan_id).name)} · № ${l.revision} · ${esc(l.code)}</small>
        ${l.explicit&&l.action_plan?`<small>Мера из плана «${esc(plans.get(l.action_plan).name)}» · № ${l.action_revision}</small>`:''}
        ${l.measure?day(l.action_on)+' · '+link(l.action_plan,l.action_revision,l.measure,l.action):'Мера недоступна'} → ${day(l.event_on)} · ${link(l.plan_id,l.revision,l.key,l.title)}
        ${l.decision?`<small>${link(l.action_plan,l.action_revision,l.decision.id,'Оценка от '+day(l.decision.event_on))} · ${esc(l.decision.reviewer)} · ${esc(l.decision.assessment)}</small>
          ${l.after_review?'<b class="bi-warning">Событие после оценки · проверьте меру повторно</b>':''}`:'<small>Нет подтверждённой оценки</small>'}
        </div>`).join('')}</div></article>`
  }
  function detail(){
    const term=normalize($('input').value.trim())
    shown=scope.filter(r=>(!selected||selected===state(r))&&normalize(repeat?
      [r.incident_ref,r.problem,...r.links.flatMap(l=>[l.title,l.action,l.owner,l.code,plans.get(l.plan_id).name])].join(' '):
      [r.title,r.owner,r.reason,r.previous?.reason,r.explanation,plans.get(r.plan_id).name].join(' ')).includes(term))
    const rows=shown.slice(offset,offset+size)
    $('[data-events]').innerHTML=rows.length?`${repeat?'':`<div class="bi-change bi-head"><span>Запись и план</span><span>${day(data.compare_to)}</span><span>${day(data.date)}</span><span>Итог</span></div>`}
      ${rows.map(repeat?repeatRow:changeRow).join('')}`:'<p class="bi-empty">Нет строк для выбранных условий.</p>'
    $('.bi-foot span').textContent=shown.length?`${offset+1}–${Math.min(offset+size,shown.length)} из ${format(shown.length)}`:'Строк нет'
    $('[data-export]').textContent=`Выгрузить CSV · ${format(shown.length)} ↓`
    $('[data-export]').disabled=!shown.length
    $('[data-back]').disabled=!offset
    $('[data-forward]').disabled=offset+size>=shown.length
  }
  function save(){
    const lines=repeat?[['Проект','Дата','Событие','Причина','Дата события','Проверить','Связи с планами'],
      ...shown.map(r=>[project,data.date,r.incident_ref,r.code,r.event_on,r.problem,
        r.links.map(l=>[l.plan_id,l.revision,l.key,l.code,l.event_on,l.action_plan,l.action_revision,l.action,l.action_on,l.decision?.event_on,l.decision?.reviewer,l.decision?.assessment,l.after_review?'После оценки':''].join(' · ')).join(' | ')])]:
      [['Проект','С','По','План','Код плана','Версия до','Версия после','Показатель','Код записи','Запись','Ответственный','До','После','Итог','Пояснение'],
      ...shown.map(r=>{const p=plans.get(r.plan_id);return [project,data.compare_to,data.date,p.name,p.id,p.previous_revision,p.revision,
        data.metrics[r.metric],r.key,r.title,r.owner,r.previous?.reason,r.current?.reason,states[r.change],r.explanation]})]
    exportCSV(lines,(repeat?'повторы-':data.compare_to+'-')+data.date)
  }
  host.onclick=e=>{
    const b=e.target.closest('button')
    if(!b)return
    if(b.hasAttribute('data-export'))return save()
    if(b.dataset.series){
      const metric=$('[data-metric-filter]')
      metric.value=metric.value===b.dataset.series?'':b.dataset.series
      selected=''
      render()
    }else if(b.dataset.state){
      selected=selected===b.dataset.state?'':b.dataset.state
      for(const btn of host.querySelectorAll('button[data-state]'))btn.setAttribute('aria-pressed',String(selected===btn.dataset.state))
      offset=0
      detail()
    }else if(b.hasAttribute('data-back')||b.hasAttribute('data-forward')){
      offset+=b.hasAttribute('data-back')?-size:size
      detail()
    }
  }
  host.onchange=e=>{if(e.target.matches('select')){selected='';render()}}
  $('input').oninput=()=>{offset=0;detail()}
  render()
}

function weekly(host,project,esc,data,csv,resize){
  const $=s=>host.querySelector(s),points=data.items,metrics=Object.keys(data.metrics)
  let metric='review',index=points.length-1
  const included=data.plans.filter(p=>p.included)
  host.innerHTML=`<div class="bi-toolbar">
    <select aria-label="Число недель" data-weeks>${[4,8,13,26].map(n=>`<option value="${n}" ${data.total===n?'selected':''}>${n} нед.</option>`).join('')}</select>
    <span>Постоянный состав · ${included.length} из ${data.plans.length} планов</span>
    <button data-export>Выгрузить CSV ↓</button></div>
    <div class="bi-grid bi-weeks"></div>
    <section class="panel"><div class="bi-heading"><h2 data-period></h2><small>Срез каждые 7 дней</small></div>
      <div class="bi-plot-frame"><div class="bi-plot"></div></div></section>
    <p class="bi-note">В графике участвуют планы первого доступного среза. «Охват» показывает все доступные планы. Прочерк означает отсутствие данных. Значения рассчитаны по последней сохранённой на каждую дату версии.</p>
    <section class="panel bi-detail"><div class="bi-heading"><h2 data-cut></h2><a data-open-cut>Открыть сводку на дату ↗</a></div>
      <div data-week-list></div></section>`
  function select(i){
    index=i
    const point=points[i]
    for(const btn of host.querySelectorAll('[data-week]'))btn.setAttribute('aria-pressed',String(+btn.dataset.week===i))
    $('[data-cut]').textContent=day(point.date)+' · '+data.metrics[metric].toLocaleLowerCase('ru')
    $('[data-open-cut]').href='/?'+new URLSearchParams({project,bi_end:point.date})+'#bi'
    const list=data.plans.filter(p=>point.plans[p.id]).sort((a,b)=>point.plans[b.id].counts[metric]-point.plans[a.id].counts[metric])
    $('[data-week-list]').innerHTML=list.map(p=>{
      const v=point.plans[p.id],q=new URLSearchParams({project,lc_plan:p.id,lc_version:v.revision,lc_tab:'control'})
      return `<div class="bi-week-row"><a href="/?${esc(q.toString())}#lifecycle">${esc(p.name)} · № ${v.revision} ↗</a>
        <small>${p.included?'В графике':'Только в охвате'}</small><b>${v.counts[metric]}</b></div>`
    }).join('')||'<p class="bi-empty">В этот день ещё не было сохранённых планов.</p>'
  }
  function draw(){
    const first=points.find(p=>p.counts),last=points.at(-1)
    $('.bi-weeks').innerHTML=metrics.map(k=>{
      const a=first?.counts[k],b=last.counts?.[k],change=b-a
      return `<button data-type="${k}" data-week-metric="${k}" aria-pressed="${metric===k}"><span>${data.metrics[k]}</span>
      <strong>${b??'—'}</strong><small>${a==null||b==null||first===last?'Нет сравнения':(change>0?'+':'')+change+' с '+day(first.date)}</small></button>`
    }).join('')
    const values=points.map(p=>p.counts?.[metric])
    const known=values.filter(v=>v!=null),n=points.length
    const low=known.length?Math.min(...known):0,high=known.length?Math.max(...known):0
    const padding=Math.max(1,Math.ceil((high-low)*.12))
    const bottom=Math.max(0,low-padding),top=high+padding
    const y=v=>145-118*(v-bottom)/(top-bottom)
    const line=values.map((v,i)=>v==null?'':`${values[i-1]==null?'M':'L'} ${(i+.5)*100} ${y(v)}`).join(' ')
    $('[data-period]').textContent=data.metrics[metric]
    $('.bi-plot').dataset.type=metric
    $('.bi-plot').style.setProperty('--points',n)
    $('.bi-plot').innerHTML=`<div class="bi-axis"><span>${top}</span><span>${bottom}</span><small>Охват</small></div>
      <div class="bi-series"><svg aria-hidden="true" viewBox="0 0 ${n*100} 160" preserveAspectRatio="none">
      <path d="${line}" fill="none" stroke="currentColor" stroke-width="2.5" vector-effect="non-scaling-stroke"/></svg>
      ${points.map((p,i)=>`<button data-week="${i}" aria-label="${day(p.date)} · ${values[i]??'нет данных'} · охват ${p.coverage}">
        <b style="top:${values[i]==null?85:y(values[i])}px">${values[i]??'—'}${values[i]==null?'':'<i></i>'}</b>
        <span>${day(p.date).slice(0,5)}</span><small>${p.coverage}</small></button>`).join('')}</div>`
    select(index)
  }
  host.onclick=e=>{
    const b=e.target.closest('button')
    if(!b)return
    if(b.dataset.weekMetric){metric=b.dataset.weekMetric;draw()}
    if(b.dataset.week)select(+b.dataset.week)
    if(b.hasAttribute('data-export'))csv([['Проект','Дата','Охват','Планов в графике',...Object.values(data.metrics)],
      ...points.map(p=>[project,p.date,p.coverage,p.counts?included.length:null,...metrics.map(k=>p.counts?.[k])])],'недели-'+data.date)
  }
  $('[data-weeks]').onchange=e=>resize(+e.target.value)
  draw()
  $('.bi-plot-frame').scrollLeft=$('.bi-plot-frame').scrollWidth
}
