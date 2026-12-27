// The same frozen edition is displayed in the dashboard and in a standalone printable file.
const day=s=>s?s.slice(0,10).split('-').reverse().join('.'):'—'
const outcome={return:'Возвращено',proceed:'Переход'}
const level={low:'Низкая',medium:'Средняя',high:'Высокая'}
const style=`
body{margin:auto;max-width:1180px;padding:24px;color:#14323a;font:14px/1.5 system-ui,sans-serif}
h1,h2{line-height:1.2}h2{font-size:18px;margin:26px 0 10px;color:#006e63}
table{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}
th,td{text-align:left;vertical-align:top;padding:8px;overflow-wrap:anywhere;border-bottom:1px solid #d5e0e3}
th{background:#edf5f5}tr{break-inside:avoid}h2{break-after:avoid}
p{white-space:pre-wrap;overflow-wrap:anywhere}small{color:#4d656c}
@page{size:A4 landscape;margin:12mm}@media print{body{padding:0}table{font-size:10px}th,td{padding:5px}}
`

function render(report,esc){
  const {data}=report,plans=new Map(data.plans.map(p=>[p.id,p]))
  const safe=x=>esc(x==null||x===''?'—':String(x))
  const table=(title,head,rows)=>`<h2>${title}</h2>${rows.length?`<div class="edition-scroll"><table data-server-table>
    <thead><tr>${head.map(h=>`<th>${h}</th>`).join('')}</tr></thead><tbody>
    ${rows.map(r=>`<tr>${r.map(c=>`<td>${safe(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`:'<p>Записей в этом срезе нет.</p>'}`
  const label=p=>p.name+' · № '+p.revision
  const decision=d=>d?`${d.protocol} · ${outcome[d.outcome]} по версии ${d.revision}`:'Без протокола'
  const cohort=data.plans.filter(p=>p.previous_counts)
  const comparable=Object.entries(data.metrics).map(([k,name])=>{
    const a=cohort.reduce((n,p)=>n+p.previous_counts[k],0),b=cohort.reduce((n,p)=>n+p.counts[k],0)
    return [name,cohort.length?a:null,cohort.length?b:null,cohort.length?b-a:null]
  })
  const works=data.plans.flatMap(p=>p.works.map(w=>[label(p),w.title,w.unit,w.quantity,w.contract_quantity,w.actual,w.claimed,
    w.currency,w.budget,w.earned,w.paid,w.recheck?'Перепроверить':'']))
  const delta=data.plans.flatMap(p=>p.works.map(w=>[label(p),w.title,w.unit,w.delta?.actual,w.delta?.claimed,
    w.currency,w.delta?.earned,w.delta?.paid]))
  const risks=data.plans.flatMap(p=>p.risks.map(r=>[label(p),r.title,r.event,r.consequence,r.scale,
    level[r.likelihood]+' / '+level[r.impact],r.response,day(r.finish),r.owner,
    r.recheck?'Перепроверить':r.incomplete?'Оценка неполная':r.assessment]))
  const describe=i=>i?[i.reason,i.protocol,i.due&&'Срок '+day(i.due),
    i.metric==='volume'&&[i.design,i.contract,i.actual,i.claimed].map(x=>x??'—').join(' / ')+' '+(i.unit||'')].filter(Boolean).join(' · '):null
  return `<article class="edition">
    <small>${safe(data.project_name||data.project_id)} · Выпуск № ${report.edition} · ${safe(report.created_at.slice(0,16).replace('T',' '))} UTC</small>
    <h1>${safe(report.title)}</h1>
    <p>${day(report.compare_to)} — ${day(report.as_of)} · Планов в отчёте — ${data.plans.length} · ${safe(report.distribution)}</p>
    <p>Автор · ${safe(report.author)}<br>Получатель · ${safe(report.recipient)}</p>
    <h2>Прогноз автора</h2><p>${safe(report.forecast||'Прогноз не представлен')}</p>
    ${report.target?`<p>${safe(data.metrics[report.target.metric])} на ${day(report.target.date)} · ${safe(report.target.value)}</p>`:''}
    ${report.assumptions?`<p>Исходные условия · ${safe(report.assumptions)}</p>`:''}
    ${table('Динамика по сопоставимым планам · '+cohort.length+' из '+data.plans.length,
      ['Показатель',day(report.compare_to),day(report.as_of),'Изменение'],comparable)}
    <p>${safe(data.warning)} Прочерк означает отсутствие значения. Снятие строки проверки требует отдельного подтверждения устранения.</p>
    ${table('Состав и решения',['План','Этап','Версия в начале','Протокол в начале','Версия в конце','Последний протокол','Основание версии'],
      data.plans.map(p=>[p.name,p.stage,p.previous_revision,p.previous_revision?decision(p.previous_decision):null,p.revision,decision(p.decision),p.reason]))}
    ${table('Объёмы и стоимость на конец периода',['План','Работа','Ед.','Проект','Договор','Факт','Акт','Валюта','По проекту','По факту','Оплачено','Проверка'],works)}
    <small>Стоимость по проекту и факту рассчитана по ставке работы. Валюты и единицы сохранены по строкам.</small>
    ${table('Изменение накопленных значений за период',['План','Работа','Ед.','Факт','Акт','Валюта','Стоимость выполненного','Оплата'],delta)}
    <small>Разность рассчитывается только для одной работы в сопоставимых единицах и валюте. Корректировки прошлых периодов входят в изменение.</small>
    ${table('Риски на конец периода',['План','Риск','Событие','Последствие','Шкала','Вероятность / тяжесть','Мера','Срок','Владелец','Оценка'],risks)}
    ${table('Изменения и ограничения сравнения',['План','Запись','Ответственный','Показатель','В начале','В конце','Состояние','Примечание'],
      data.items.map(r=>[plans.get(r.plan_id).name,r.title,r.owner,data.metrics[r.metric],describe(r.previous),describe(r.current),data.changes[r.change],r.explanation]))}
    <p>Выпуск подготовлен по сохранённым данным. Подписание и передача получателю выполняются отдельно.</p>
  </article>`
}

export async function reportPanel(host,project,esc,data){
  const $=s=>host.querySelector(s)
  const url=(extra={})=>'/api/structure/project-reports?'+new URLSearchParams({project_id:project,...extra})
  async function request(path,init){
    const res=await fetch(path,init),value=await res.json()
    if(!res.ok)throw Error(value.error||'Не удалось загрузить отчёт')
    return value
  }
  host.innerHTML=`<section class="panel bi-editions">
    <div class="bi-heading"><h2>Отчёты заказчику</h2><button data-new>Новый выпуск</button></div>
    <form hidden class="bi-issue">
      <label>Начало периода<input name="compare_to" type="date" value="${new Date(Date.parse(data.date)-7*86400000).toISOString().slice(0,10)}" max="${data.today}" required></label>
      <label>Конец периода<input name="as_of" type="date" value="${data.date}" max="${data.today}" required></label>
      <label>Название<input name="title" value="Ход работ за период" maxlength="240" required></label>
      <label>Состав<select name="plan_id"><option value="">Все планы</option>${data.plans.map(p=>`<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('')}</select></label>
      <label>Автор<input name="author" required maxlength="240"></label>
      <label>Получатель<input name="recipient" required maxlength="240"></label>
      <label>Условия распространения<input name="distribution" required maxlength="240" placeholder="Например, внутри проекта"></label>
      <label>Прогноз и допущения<textarea name="forecast" maxlength="2000" rows="2"></textarea></label>
      <label>Исходные условия для сравнения<input name="assumptions" maxlength="500" placeholder="Например, без пусконаладки"></label>
      <label>Прогноз показателя<select name="metric"><option value="">Без числового прогноза</option>${Object.entries(data.metrics).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select></label>
      <label data-target>Дата проверки<input name="target_on" type="date"></label>
      <label data-target>Ожидаемое количество<input name="expected" type="number" min="0" step="1"></label>
      <p>Сохранится отдельная копия в базе проекта. Письмо не отправляется.</p>
      <button type="submit">Сохранить выпуск</button>
    </form>
    <div class="bi-heading"><select aria-label="Архив выпусков" data-archive></select><button data-html disabled>Скачать HTML ↓</button></div>
    <p role="alert" hidden></p></section>
    <div data-questions></div><div class="panel bi-paper"></div>`
  const form=$('form'),archive=$('[data-archive]'),paper=$('.bi-paper'),download=$('[data-html]')
  let version=0,requestId=crypto.randomUUID(),pending=null
  const control='/api/structure/report-control?'+new URLSearchParams({project_id:project})
  function targetFields(){
    for(const label of host.querySelectorAll('[data-target]')){
      label.hidden=!form.elements.metric.value
      label.querySelector('input').required=!label.hidden
    }
  }
  form.elements.metric.onchange=targetFields
  targetFields()
  function error(e){$('[role=alert]').hidden=false;$('[role=alert]').textContent=e.message}
  async function show(){
    const generation=++version
    download.disabled=true
    const slot=document.createElement('div')
    $('[data-questions]').replaceChildren(slot)
    paper.innerHTML='<p class="bi-empty">Загружаем выпуск…</p>'
    const edition=await request(url({edition:archive.value}))
    if(generation!==version||!host.isConnected)return
    const html=render(edition,esc)
    paper.innerHTML=html
    const loc=new URL(location.href)
    loc.searchParams.set('edition',edition.edition)
    history.replaceState(null,'',loc)
    download.disabled=false
    download.onclick=()=>{
      const content=`<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>${esc(edition.title)}</title><style>${style}</style></head><body>${html}</body></html>`
      const a=document.createElement('a'),address=URL.createObjectURL(new Blob([content],{type:'text/html;charset=utf-8'}))
      a.href=address;a.download=`Увязка-отчёт-${edition.edition}-${edition.as_of}.html`
      a.click()
      setTimeout(()=>URL.revokeObjectURL(address),2000)
    }
    import('/report-control.js').then(({questions})=>{
      if(slot.isConnected)return questions(slot,project,esc,edition)
    }).catch(e=>{if(slot.isConnected)error(e)})
  }
  async function list(selected){
    let offset=0,items=[]
    do{
      const data=await request(url({offset}))
      items.push(...data.items)
      offset=data.next_offset
    }while(offset!=null&&host.isConnected)
    archive.innerHTML=items.map(e=>`<option value="${e.edition}">№ ${e.edition} · ${day(e.as_of)} · ${esc(e.title)}</option>`).join('')
    archive.disabled=!items.length
    if(!items.length){paper.innerHTML='<p class="bi-empty">Выпусков пока нет. Выберите период и создайте первый отчёт.</p>';return}
    if(selected&&items.some(x=>x.edition===Number(selected)))archive.value=selected
    await show()
  }
  archive.onchange=()=>show().catch(error)
  $('[data-new]').onclick=()=>{
    form.hidden=!form.hidden
    $('[data-new]').textContent=form.hidden?'Новый выпуск':'Свернуть'
    if(!form.hidden)form.elements.title.focus()
  }
  form.oninput=()=>{requestId=crypto.randomUUID()}
  form.onsubmit=async e=>{
    e.preventDefault()
    const fields=Object.fromEntries(new FormData(form))
    if(pending)for(const name of ['as_of','plan_id','recipient'])fields[name]=form.elements[name].value
    if(!fields.plan_id)delete fields.plan_id
    if(fields.metric)fields.target={metric:fields.metric,date:fields.target_on,value:Number(fields.expected)}
    for(const k of ['metric','target_on','expected'])delete fields[k]
    const body=JSON.stringify({...fields,request_id:requestId})
    const button=$('[type=submit]')
    button.disabled=true
    download.disabled=true
    archive.disabled=true
    $('[role=alert]').hidden=true
    try{
      const token=await request('/api/structure/config')
      if(!host.isConnected)return
      const saved=await request(url(),{method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':token.write_token},body})
      requestId=crypto.randomUUID()
      form.hidden=true
      $('[data-new]').textContent='Новый выпуск'
      if(pending){
        const link=pending
        pending=null
        button.textContent='Сохранить выпуск'
        for(const name of ['as_of','plan_id','recipient'])form.elements[name].disabled=false
        try{
          await request(control,{method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':token.write_token},
            body:JSON.stringify({actor:fields.author,action:'attach',request_id:crypto.randomUUID(),fields:{...link,edition:saved.edition}})})
          form.querySelector('p').textContent='Сохранится отдельная копия в базе проекта. Письмо не отправляется.'
        }catch(e){error(Error('Выпуск № '+saved.edition+' сохранён. Проверьте связь в разделе «Сегодня». '+e.message))}
      }
      await list(saved.edition)
    }catch(e){
      error(e)
      archive.disabled=!archive.options.length
      download.disabled=!paper.querySelector('.edition')
    }finally{button.disabled=false}
  }
  const loc=new URL(location.href)
  await list(loc.searchParams.get('edition'))
  if(!host.isConnected||!loc.searchParams.has('schedule'))return
  const schedule=Number(loc.searchParams.get('schedule')),due=loc.searchParams.get('due')
  const state=await request(control)
  if(!host.isConnected)return
  loc.searchParams.delete('schedule')
  loc.searchParams.delete('due')
  history.replaceState(null,'',loc)
  const rule=state.schedules.find(s=>s.id===schedule)
  if(!rule||due>state.today||!state.calendar.some(c=>c.schedule===schedule&&c.due===due&&!c.edition))return
  const start=new Date(due+'T00:00:00Z')
  if(rule.frequency==='monthly'){
    start.setUTCDate(0)
    start.setUTCDate(Math.min(start.getUTCDate(),Number(rule.first.slice(8))))
  }else start.setUTCDate(start.getUTCDate()-(rule.frequency==='weekly'?7:14))
  pending={schedule,due}
  $('[data-new]').click()
  for(const [key,value] of Object.entries({title:rule.title,recipient:rule.recipient,author:rule.owner,
      as_of:due,plan_id:rule.plan_id||'',compare_to:start.toISOString().slice(0,10)}))form.elements[key].value=value
  for(const name of ['as_of','plan_id','recipient'])form.elements[name].disabled=true
  form.querySelector('p').textContent='По регламенту «'+rule.title+'». Передачу нужно подтвердить отдельно.'
  form.querySelector('[type=submit]').textContent='Сохранить и связать'
}
