const css='/project-time.css'
if(!document.querySelector(`link[href="${css}"]`)){
  const s=document.createElement('link')
  s.rel='stylesheet';s.href=css;document.head.append(s)
}
const days=t=>t?t.slice(0,10).split('-').reverse().join('.'):'—'
const when=t=>t?days(t)+' · '+t.slice(11,19):'—'
const status={review:'Нужны проверки',waiting:'К рассмотрению',returned:'Возврат',proceed:'Решение о переходе',
  sent:'Передано',accepted:'Принято',stale:'Пересмотр',completed:'Выполнено',replaced:'Перенесено',retired:'Закрыто',
  planning:'Опись',published:'Опубликовано',received:'Получено',shared:'На выдачу',draft:'Черновик',sending:'Публикация',
  uncertain:'Проверить отправку',conflict:'Конфликт',withdrawn:'Отозван',monitor:'Назначено',evaluate:'Оценено',
  mitigated:'Выполнено',watch:'Наблюдение',observe:'Измерение',approve:'Утверждено',verify:'Перепроверено',revise:'Перевыпуск'}
const types={expected:'План поставки',verification:'Квитанция сверки',profile:'Профиль',run:'Проверка по профилю',link:'Связь элементов',plan:'План',decision:'Решение',file:'СОД',document:'Документ',model:'Модель',transfer:'Обязательство',check:'Проверка',package:'Комплект',
  added:'Добавлено',removed:'Исключено',changed:'Изменено',same:'Без изменений',requirement:'Требование',design:'Проект',work:'Работа',
  evidence:'Основание',contract:'Договор',risk_case:'Риск',reading:'Измерение',installation:'Монтаж',equipment:'Оборудование',
  specification:'Спецификация',limit:'Ограничение',purchase:'Закупка',delivery:'Поставка',exchange_rule:'Требования к данным'}
const sections={elements:'Элементы',types:'Типы',systems:'Системы',levels:'Уровни',layers:'Слои',blocks:'Блоки',layouts:'Листы',views:'Виды',schedules:'Спецификации',relationships:'Связи'}
const titles={id:'Код',kind:'Тип записи',request_id:'Запрос',owner:'Ответственный',basis:'Основание',title:'Название',quantity:'Проект',actual:'Выполнено',claimed:'Предъявлено',
  paid:'Оплачено',contract_quantity:'По договору',unit:'Ед. изм.',finish:'Срок',method:'Метод',criterion:'Критерий',depends:'Связи',
  document:'Источник',minimum:'Минимум',maximum:'Максимум',event_on:'Дата',statement:'Ведомость',measured:'Измерение',response:'Мера',
  model:'Модель',tag:'Марка',consequence:'Последствие',event:'Событие',indicator:'Показатель',role:'Вид проверки'}
const tabs={overview:'Состояние',impact:'Связи',trace:'Требования',quality:'Качество ИМ',models:'Поставка моделей',profiles:'Профили',schedule:'План поставок',lineage:'История элементов',cde:'СОД',changes:'Все изменения'}
const stages={verification:'Верификация',validation:'Валидация'}
const fmt=v=>v==null?'—':typeof v==='object'?JSON.stringify(v):String(v)
export async function mountTime(host,project,esc,exportCSV){
  const search=new URL(location.href).searchParams
  let opts={},tab=search.get('tm_view')||'overview',key,seq=0,d
  if(!Object.hasOwn(tabs,tab))tab='overview'
  for(const name of ['plan','at','compare','other'])if(search.get('tm_'+name))opts[name]=search.get('tm_'+name)
  host.className='tm'
  const q=s=>host.querySelector(s)
  const e=s=>esc(String(s??''))
  const href=params=>'/?'+e(new URLSearchParams({project,...params}).toString())
  const link=(p,id='')=>href({lc_plan:p.id,lc_version:p.revision,lc_item:id})+'#lifecycle'
  const btn=(title,name,value,extra='')=>`<button data-${name}="${e(value)}" ${extra}>${e(title)}</button>`
  const tag=(text,color='')=>`<span class="tm-tag ${color}">${e(text)}</span>`
  const selected=()=>d.plans.find(p=>p.id===d.plan)
  const name=k=>d.nodes.find(n=>n.id===k)?.title||k
  const jump=k=>btn(name(k),'node',k)
  function display(field,v){
    if(v==null)return '—'
    if(field==='depends'&&Array.isArray(v))return v.map(name).map(e).join(', ')||'—'
    if(field==='kind')return e(types[v]||v)
    if(typeof v==='boolean')return v?'Да':'Нет'
    if(typeof v==='object'){
      const label=v.locator||v.title||v.edition||(Array.isArray(v)?'Записей · '+v.length:'Состав значения')
      return `<details><summary>${e(label)}</summary><code>${e(fmt(v))}</code></details>`
    }
    return e(v)
  }
  const blank=msg=>`<p class="tm-empty">${msg}</p>`
  const activeIdx=()=>d.index
  const tracks={all:['Все события'],plans:['Планы и решения','plan','decision','transfer'],
    delivery:['Профили и проверки','expected','profile','run','check'],links:['Связи элементов','link'],
    models:['Файлы и модели','model','file','document'],packages:['Комплекты СОД','verification','package','baseline','issue','control','receipt','response','letter','dispatch','roster','measure']}
  let track=search.get('tm_track')
  if(!Object.hasOwn(tracks,track))track='all'
  const inTrack=v=>track==='all'||v.kinds.some(k=>tracks[track].includes(k))
  function nextIndex(step,from=activeIdx()){
    for(let i=from+step;i>=0&&i<d.ticks.length;i+=step)if(inTrack(d.ticks[i]))return i
    return -1
  }
  let playing=false,timer
  function stop(){
    playing=false
    clearTimeout(timer)
    const control=q('[data-play]')
    if(control){control.textContent='▶ По событиям';control.setAttribute('aria-pressed','false')}
  }
  async function advance(start=false){
    if(!playing||!host.isConnected)return stop()
    let next=nextIndex(1)
    if(start&&next<0)next=nextIndex(1,-1)
    const tick=d.ticks[next]
    if(!tick)return stop()
    await move(tick.at)
    if(!q('[data-play]')||nextIndex(1)<0)return stop()
    if(playing)timer=setTimeout(advance,1650)
  }
  function url(){
    const a=new URL(location.href)
    for(const k of [...a.searchParams.keys()])if(k.startsWith('tm_')||k.startsWith('bi_'))a.searchParams.delete(k)
    a.searchParams.set('bi_view','time')
    if(track!=='all')a.searchParams.set('tm_track',track)
    if(tab==='cde'&&search.get('tm_package'))a.searchParams.set('tm_package',search.get('tm_package'))
    for(const [k,v] of Object.entries({...opts,view:tab}))if(v)a.searchParams.set('tm_'+k,v)
    history.replaceState(null,'',a)
  }
  async function load(){
    const id=++seq
    host.setAttribute('aria-busy','true')
    try{
      const res=await fetch('/api/structure/project-time?'+new URLSearchParams({project_id:project,...opts}))
      const data=await res.json()
      if(id!==seq||!host.isConnected)return
      if(!res.ok)throw Error(data.error||'Срез недоступен')
      d=data;key=null;render()
    }catch(err){
      if(id===seq)host.innerHTML=blank(e(err.message))+btn('К текущему состоянию','latest',1)
    }finally{if(id===seq)host.removeAttribute('aria-busy')}
  }
  function timeline(){
    const n=d.ticks.length,index=activeIdx()
    const bins=Math.min(120,n),bars=Array.from({length:bins},()=>0)
    d.ticks.forEach((v,i)=>bars[Math.floor(i*bins/n)]+=v.count)
    const highlights=new Set()
    let hits=0
    d.ticks.forEach((v,i)=>{if(inTrack(v)){hits++;highlights.add(Math.floor(i*bins/n))}})
    const max=Math.max(...bars,1)
    const pct=n<=1?100:Math.max(0,100*index/(n-1))
    return `<div class="tm-time">
      <div class="tm-line"><div><small>СОСТОЯНИЕ ПРОЕКТА · ${opts.at?'АРХИВ':'СЕЙЧАС'}</small>
        <h2 data-moment>${when(d.at)}</h2><small>${e(d.last_event||'Нет событий на эту дату')}</small></div>
        <div class="tm-line">${btn('←','step',-1,'aria-label="Предыдущий момент" '+(nextIndex(-1)<0?'disabled':''))}
        ${btn('→','step',1,'aria-label="Следующий момент" '+(nextIndex(1)<0?'disabled':''))}
        ${hits>0&&n>1?btn(playing?'Ⅱ Пауза':'▶ По событиям','play',1,`aria-pressed="${playing}"`):''}
        ${opts.at?btn('Сравнить с текущим','from',1):''} ${btn('Сейчас','latest',1)}</div></div>
      <div class="tm-tracks" role="group" aria-label="Шаг стрелок и воспроизведения">${Object.entries(tracks).map(([id,[label]])=>btn(label,'track',id,`aria-pressed="${track===id}"`)).join('')}</div>
      ${n?`<div class="tm-ruler" style="--pct:${pct}%">
        <div class="tm-bars" aria-hidden="true">${bars.map((v,i)=>`<i style="height:${Math.round(10+90*Math.sqrt(v/max))}%" class="${i<=Math.floor(index*bins/n)?'on':''} ${track!=='all'&&highlights.has(i)?'marked':''}"></i>`).join('')}</div>
        <input aria-label="Момент регистрации" data-tick type="range" min="0" max="${n-1}" value="${Math.max(index,0)}" ${n<2?'disabled':''}></div>
        <div class="tm-line"><small>${days(d.ticks[0].at)}</small><small>${track==='all'?'Шкала событий · '+n+' моментов':'Шаг по выборке · '+hits+' из '+n}</small><small>${days(d.ticks.at(-1).at)}</small></div>`:''}
      </div>`
  }
  function render(){
    const p=selected()
    const option=(id,title,active)=>`<option value="${e(id)}" ${active?'selected':''}>${e(title)}</option>`
    const alternatives=d.plans.filter(v=>p?.object&&v.object===p.object&&v.id!==p.id)
    host.innerHTML=timeline()+`<div class="tm-filter">
       <label>Срез на конец дня<input type="date" data-date value="${d.at.slice(0,10)}" max="${d.today}"></label>
       <label>Сравнить с<input type="date" data-before value="${d.compare.slice(0,10)}" max="${d.at.slice(0,10)}" ${opts.other?'disabled':''}></label>
       <label>План<select data-plan>${!p?option('','Выберите план',true):''}${d.plans.map(v=>option(v.id,v.name+' · № '+v.revision,v.id===p?.id)).join('')}</select></label>
       <label>Вариант для сравнения<select data-other>${option('','Тот же план',!opts.other)}${alternatives.map(v=>option(v.id,v.name+' · № '+v.revision,v.id===opts.other)).join('')}</select></label>
      </div>
      <div class="tm-line tm-caption"><small>${opts.other?'Планы одного объекта · сопоставление по кодам записей':`С ${when(d.compare)} · регистрация по времени сервера`} · ${d.base_revision?'№ '+d.base_revision:'Нет исходной версии'} → ${d.revision?'№ '+d.revision:'—'}</small>
        ${btn('Зафиксировать ссылку','pin',1)} ${btn('Скачать изменения CSV','csv',1)}</div>
      <div role="group" aria-label="Сведения на дату" class="tm-tabs">${Object.entries(tabs).map(([v,n])=>btn(n,'tab',v,`aria-pressed="${v===tab}"`)).join('')}</div>
      <div data-body></div><p class="tm-note">Срез по сохранённым записям. Файлы заново не читались. Внешние изменения до регистрации неизвестны. Время на шкале распределено по событиям.</p>`
    url();body()
  }
  function exceptions(){
    const items=[['archive','Архивы с пробелами','cde'],['delivery','Снимки с отклонениями','models'],['links','Связи на пересмотр','lineage'],['profiles','Проверки по профилям с замечаниями','profiles'],['expected','Просроченные поставки','schedule'],['verification','Квитанции на контроле','cde']]
    return `<section class="tm-indicators"><div class="tm-line"><h3>Контроль изменений</h3><small>${when(d.compare)} → ${when(d.at)}</small></div>
      <div class="tm-columns">${items.map(([id,label,view])=>{
        const a=d.indicators.before[id],b=d.indicators.after[id]
        const scale=Math.max(a.total,b.total,1)
        const bar=(v,period)=>`<span class="tm-meter"><small>${period}</small><span><i style="width:${100*v.attention/scale}%"></i></span><b>${v.total?v.attention+' / '+v.total:'—'}</b></span>`
        return `<button data-tab="${view}">${label} ↗${bar(a,'Было')}${bar(b,'Стало')}<small>${b.unchecked?'Без проверки · '+b.unchecked:b.total?'Всего · '+b.total:'Нет записей'}</small></button>`
      }).join('')}</div></section>`
  }
  function overview(){
    const p=selected()
    const ready=d.plans.filter(v=>['waiting','proceed'].includes(v.status))
    const groups=new Map()
    for(const v of d.plans){
      if(!groups.has(v.object))groups.set(v.object,[])
      groups.get(v.object).push(v)
    }
    const group=([object,plans])=>{
      const proceed=plans.filter(v=>v.status==='proceed').length
      const waiting=plans.filter(v=>v.status==='waiting').length
      const count=plans.length-proceed-waiting
      return `<details class="tm-object" ${object===p?.object||groups.size===1?'open':''}>
        <summary>${object?'Объект · '+e(object):'Без объекта'} · ${plans.length}
          <div class="tm-track" aria-hidden="true">${plans.map(v=>`<i class="${v.status}"></i>`).join('')}</div>
          <small>Требуют внимания ${count} · К рассмотрению ${waiting} · Переход ${proceed}</small>
        </summary>
        ${plans.map(v=>`<button class="tm-plan" data-select="${e(v.id)}" aria-pressed="${v===p}"><span>${e(v.name)}<small>${e(v.stage)} · № ${v.revision}</small></span>${tag(status[v.status],['review','returned'].includes(v.status)?'warm':'ok')}</button>`).join('')}
      </details>`
    }
    const tiles=[['Планы',d.plans.length,'quality'],['Требуют внимания',d.plans.length-ready.length,'blockers'],
      ['Источники',d.files.length+d.documents.length,'cde'],['Получено комплектов',d.packages.filter(v=>v.receipt).length+' / '+d.packages.length,'cde']]
    const works=d.nodes.filter(n=>n.kind==='work'&&n.change!=='removed')
    return `<div class="tm-stats">${tiles.map(([t,v,a])=>`<button data-${a==='blockers'?'blockers':'tab'}="${a}"><strong>${v}</strong>${t}</button>`).join('')}</div>
      ${exceptions()}
      <div class="tm-pair"><section><h3>Готовность к переходу</h3>
        ${[...groups].map(group).join('')||blank('К этому моменту нет сохранённых планов.')}</section>
        <section>${p?`<small>${e(p.stage)} · ${p.point==='TPKR'?'ТПКР':'ТПР'} · версия ${p.revision}</small><h3>${e(p.name)}</h3>
         <p>${e(p.title)} · ${e(p.actor)}</p><small>${e(p.reason)} · ${when(p.at)}</small>
         <p>${p.decision?`<b>${e(p.decision.protocol)}</b> · ${e(p.decision.actor)} · ${e(p.decision.reason)}<br>${when(p.decision.at)}`:'Протокола для этой версии в срезе нет.'}</p>
         ${p.reasons.map(reason=>`<p class="tm-alert">${e(reason)}</p>`).join('')}
         <a href="${link(p)}">Открыть план № ${p.revision} ↗</a>
         <h4>Влияние изменений · ${d.affected.length}</h4>
         ${d.nodes.filter(n=>n.affected).slice(0,8).map(n=>`<div class="tm-item">${jump(n.id)}${tag(n.change==='same'?'Зависит от изменения':types[n.change],'warm')}</div>`).join('')||blank('Изменений записей между срезами нет.')}
         ${works.length?`<h4>Объёмы работ</h4>${works.map(n=>`<p>${jump(n.id)}<small>Проект ${e(n.data.quantity??'—')} · Факт ${e(n.data.actual??'—')} · В акте ${e(n.data.claimed??'—')} ${e(n.data.unit)}</small></p>`).join('')}`:''}`:blank('Выберите план или откройте документы СОД.')}
        </section></div>`
  }

  function impact(){
    const n=d.nodes.find(x=>x.id===key)||d.nodes.find(x=>x.change==='changed')||d.nodes.find(x=>x.affected)||d.nodes[0]
    if(!n)return blank('В выбранном срезе нет записей этого плана.')
    const tier=(title,ids)=>`<div><h4>${title} · ${ids.length}</h4>${ids.map(k=>`<div>${jump(k)}</div>`).join('')||'—'}</div>`
    const affected=new Set([n.id])
    for(const id of affected)for(const child of d.nodes.find(x=>x.id===id)?.children||[])affected.add(child)
    return `<section><div class="tm-line"><h3>От основания к последствиям</h3>
      <select data-focus aria-label="Запись">${d.nodes.map(v=>`<option value="${e(v.id)}" ${v===n?'selected':''}>${e(v.title)}</option>`).join('')}</select></div>
      <div class="tm-graph">${tier('Основания',n.parents)}
        <div class="tm-core"><small>${e(types[n.kind]||n.kind)}</small><h3>${e(n.title)}</h3>
        ${tag(types[n.change],n.change!=='same'?'warm':'ok')}<p>${e(n.basis)}</p>${e(n.owner)}</div>
        ${tier('Зависят напрямую',n.children)}</div>
      <small>Связи обеих версий · выберите узел для перехода. Косвенно затронуто ${Math.max(0,affected.size-1-n.children.length)}.</small>
      ${n.issues.map(x=>`<p class="tm-alert">${e(x)}</p>`).join('')}
      ${n.delta.length?`<h4>Разница версий</h4>${n.delta.map(f=>`<div class="tm-diff"><b>${e(titles[f.field]||f.field)}</b><del>${display(f.field,f.before)}</del><span>${display(f.field,f.after)}</span></div>`).join('')}`:''}
      ${n.document?`<p>Источник · ${e(n.document.locator)} · ${e(n.document.edition||'')}</p>`:''}
      ${n.change!=='removed'?`<a href="${link(selected(),n.id)}">Открыть запись плана ↗</a>`:''}
      <details><summary>Реквизиты записи</summary>${Object.entries(n.data).map(([k,v])=>`<p>${e(titles[k]||k)} · ${e(v)}</p>`).join('')}</details>
      <h4>Записи плана · ${d.nodes.length}</h4>
      ${d.nodes.map(v=>`<div class="tm-item">${jump(v.id)}${tag(types[v.change],v.affected?'warm':'')}</div>`).join('')}</section>`
  }
  function trace(){
    return `<section><h3>Матрица прослеживаемости · ${d.trace.length}</h3>
    <p>Связи с решениями и результатами проверки на момент сохранения плана.</p>
    ${d.trace.map(t=>`<article class="tm-req"><h4>${jump(t.id)}</h4><div class="tm-columns">
      <div><small>Проектные решения</small>${t.decisions.map(jump).join(' ')||'Нет связей'}</div>
      ${Object.entries(stages).map(([k,v])=>`<div><small>${v}</small>${tag(t[k].passed?'Подтверждено':t[k].ids.length?'Проверить':'Не назначено',t[k].passed?'ok':'warm')}${t[k].ids.map(jump).join('')}</div>`).join('')}</div>
      <details><summary>Вся цепочка · ${t.chain.length} · С замечаниями ${t.issues.length}</summary>${t.chain.map(jump).join(' ')}</details></article>`).join('')||blank('В этом плане нет требований.')}</section>`
  }
  function quality(){
    const p=selected()
    if(!p)return blank('Нет плана для оценки.')
    const labels={owners:'Назначен ответственный',implemented:'Есть проектное решение',checked:'Проверено требование',contracts:'Работа связана с договором'}
    return `<div class="tm-pair"><section><h3>Паспорт качества · № ${p.revision}</h3>
      ${Object.entries(p.metrics).map(([k,v])=>`<div class="tm-grade">${e(labels[k]||k)} <b>${v.total?v.count+' / '+v.total:'Нет данных'}</b>
       <div><i style="width:${v.total?100*v.count/v.total:0}%"></i></div></div>`).join('')}
      <h4>Правила поставки данных плана</h4>
      ${Object.entries(d.rules).map(([id,r])=>`<p>${jump(id)} · записей ${r.count}
        <small>Неполных ${Object.keys(r.missing).length} · Перепроверить ${r.outdated.length}</small></p>`).join('')||'Правила не заданы'}
      <small>Отдельные показатели полноты. Для перехода нужен протокол.</small></section>
      <section><h3>Замечания · ${p.issues}</h3><small>Перепроверить записей · ${p.stale}</small>
       ${d.nodes.filter(n=>n.issues.length).map(n=>`<p>${jump(n.id)}<small>${n.issues.map(e).join(' · ')}</small></p>`).join('')||blank('Замечаний в сохранённой проверке нет.')}
       ${d.missing?.length?`<p>Не хватает проверок · ${d.missing.map(k=>e(stages[k]||k)).join(', ')}</p>`:''}</section></div>`
  }
  function models(){
    return `<section><h3>Входной контроль моделей</h3>
      <p>Укажите раздел, минимум записей и обязательные поля через запятую. Проверяются только извлечённые данные конкретного снимка. Ноль считается заполненным значением.</p>
      ${d.models.map((m,i)=>{
        const c=m.check
        return `<details class="tm-model" ${i?'':'open'}><summary>${e(modelLabel(m))} · ${when(m.at)} ${tag(!c?'Без проверки':c.passed?'По правилу пройдено':'Есть пробелы',!c?'':c.passed?'ok':'warm')}</summary>
          ${(m.coverage||[]).map(w=>`<p class="tm-alert">${e(typeof w==='string'?w:w.message||'Есть ограничения чтения модели')}</p>`).join('')}
          <p>${Object.entries(m.counts).map(([k,v])=>e(sections[k]||k)+' · '+v).join('　')}</p>
          ${c?`<p>${e(c.basis)} · ${e(c.actor)} · ${when(c.at)}<br>${e(sections[c.section]||c.section)} · Проверено ${c.total} · Минимум ${c.minimum} · С отклонениями ${c.invalid}
          <small>${c.fields.map(k=>e(k)+' · пропусков '+(c.missing[k]||0)).join(' / ')}</small></p>
          ${c.examples.length?`<details><summary>Примеры отклонений · ${c.examples.length}</summary>${c.examples.map(x=>`<p>${e(x.native_id)} · ${x.missing.map(e).join(', ')} ${Object.entries(x.mismatched||{}).map(([k,v])=>e(k)+' = '+e(v)).join(', ')}</p>`).join('')}</details>`:''}`:''}
          ${rules(m,i)}
          ${!opts.at?`<form class="tm-check" data-model="${i}"><label>Раздел<select name="section">${Object.keys(sections).map(k=>`<option value="${k}" ${c?.section===k?'selected':''}>${sections[k]}</option>`).join('')}</select></label>
            <label>Минимум<input type="number" min="1" max="500000" required name="minimum" value="${c?.minimum||1}"></label>
            <label>Поля<input required name="fields" value="${e(c?.fields.join(', ')||'native_id, name')}"></label>
            <label>Основание<input name="basis" required maxlength="500" placeholder="ТЗ, пункт" value="${e(c?.basis||'')}"></label>
            ${Object.entries({unit:'Единица',classifier:'Классификатор'}).map(([k,label])=>`<label>${label} · путь к полю<input name="${k}Path" placeholder="${k==='unit'?'properties.unit':'category'}" value="${e(c?.constraints?.[k]?.path)}"></label><label>Допустимые значения через запятую<input name="${k}Values" value="${e(c?.constraints?.[k]?.values.join(', '))}"></label>`).join('')}
            <button>Проверить и записать</button><output role="alert"></output></form>`:'Для новой проверки перейдите в «Сейчас».'}</details>`
      }).join('')||blank('Нет зарегистрированных снимков моделей.')}</section>`
  }
  const receiptStatus={import:'На рассмотрении',confirm:'Квитанция подтверждена',reject:'Квитанция отклонена'}
  function verification(p){
    const events=p.verifications,latest=events[0]
    const form=review=>`<form data-proof="${p.id}">
      ${review?'':'<label>Внешняя квитанция JSON<input type="file" name="proofFile" accept=".json" required></label>'}
      <label>${review?'Основание решения':'Источник квитанции'}<input name="reason" required maxlength="500"></label>
      ${review?'<button value="confirm">Подтвердить квитанцию</button><button value="reject">Отклонить</button>':'<button value="import">Зарегистрировать</button>'}
      <output role="status"></output></form>`
    return `<div class="tm-proof"><h4>Квитанция внешней сверки</h4>
      ${latest?`<p>${tag(latest.receipt.verified?'Состав совпал':'Ошибка сверки',latest.receipt.verified?'ok':'warm')} ${e(receiptStatus[latest.action])}</p>
         <small>Источник · ${e(latest.source)}<br>Время из квитанции · ${e(latest.receipt.checked_at)}</small>`:'<small>Пока нет зарегистрированной квитанции</small>'}
      ${!opts.at&&latest?.action==='import'?form(true):''}
      ${!opts.at?`<details><summary>Импортировать квитанцию</summary>
      <p>Источник подтверждает специалист. Приёмка комплекта ведётся отдельно.</p>${form(false)}</details>`:''}
      ${events.length?`<details><summary>История · ${events.length}</summary>${events.map(v=>`<p>${btn(when(v.at),'instant',v.at)} ${e(receiptStatus[v.action])}<br>${e(v.reason)} · ${e(v.actor)}</p>`).join('')}</details>`:''}</div>`
  }
  const planStates={waiting:'Ожидается',overdue:'Просрочено',passed:'Пройдено',failed:'Отклонения',stale:'Перепроверить'}
  function planForm(t){
    const ps=d.profiles.filter(p=>!t||p.profile===t.profile)
    return `<details class="tm-editor"><summary>${t?'Изменить срок или ответственного':'＋ Запланировать поставку'}</summary>
      <form class="tm-check" data-plan-entry="${t?.item||0}">
        <label>Модель<input required name="title" value="${e(t?.title)}"></label>
        <label>Профиль<select name="uid" required>${ps.map(p=>`<option value="${p.id}">${e(p.title)} · № ${p.revision}</option>`).join('')}</select></label>
        <label>Ответственный<input required name="owner" value="${e(t?.owner)}"></label>
        <label>Срок<input type="date" name="due" required value="${e(t?.due||d.today)}"></label>
        <label>Основание<input name="reason" required></label><button>Сохранить</button><output role="status"></output>
      </form></details>`
  }
  function schedule(){
    const items=[...d.expected].sort((a,b)=>a.due.localeCompare(b.due))
    const today=d.at.slice(0,10)
    const stamps=[today,...items.flatMap(t=>[t.due,t.received].filter(Boolean))].map(Date.parse)
    const start=Math.min(...stamps)-86400000,end=Math.max(...stamps)+86400000
    const pos=v=>100*(Date.parse(v)-start)/(end-start)
    const chip=t=>tag(planStates[t.status],t.status==='passed'?'ok':t.status==='waiting'?'':'warm')
    return `<section class="tm-schedule"><div class="tm-line"><h3>План поставок · ${items.length}</h3>${btn('Профили','tab','profiles')}</div>
      ${!opts.at&&d.profiles.length?planForm(null):''}
      <div class="tm-sum">${Object.keys(planStates).map(k=>`<span class="state-${k}"><b>${items.filter(v=>v.status===k).length}</b> ${planStates[k]}</span>`).join('')}</div>
      <div class="tm-line"><small>${days(new Date(start).toISOString())}</small><small>◆ Срок　● Предъявлено　│ Срез ${days(today)}</small><small>${days(new Date(end).toISOString())}</small></div>
      ${items.map(t=>{
        const profile=d.profiles.find(p=>p.profile===t.profile),a=pos(t.due),b=pos(t.received||today)
        const label=r=>modelLabel(d.models.find(m=>m.dataset===r.dataset))
        const original=profile.journal.find(r=>r.id===t.run)
        return `<details class="tm-expect state-${t.status}" data-entry="${t.item}"><summary>
          <div class="tm-line"><b>${e(t.title)} · ${days(t.due)}</b>${chip(t)}</div>
          <small>${e(t.owner)} · ${e(t.profile_title)}${t.received?' · Предъявлено '+days(t.received)+(t.late?' с опозданием':''):''}</small>
          <div class="tm-rail" aria-hidden="true"><i style="left:${pos(today)}%"></i>
            <span style="left:${Math.min(a,b)}%;width:${Math.abs(b-a)}%"></span><b style="left:${a}%"></b>
            ${t.received?`<em style="left:${b}%"></em>`:''}</div></summary>
          ${original?`<p>${e(label(original))} · протокол № ${t.run} · ${original.passed?'Условия выполнены':'Есть отклонения'}</p>`:''}
          ${opts.at?'':`<form data-present="${t.item}" class="tm-check"><label>Результат по действующей редакции<select name="run" required><option value="">Выберите протокол</option>
            ${profile.runs.filter(r=>!r.stale&&r.id!==t.run).map(r=>`<option value="${r.id}">№ ${r.id} · ${e(label(r))} · ${r.passed?'Пройдено':'Отклонения'}</option>`).join('')}</select></label>
            <label>Основание<input required name="reason"></label><button>Связать с поставкой</button><output role="status"></output></form>${planForm(t)}`}
          ${t.history.map(h=>`<div class="tm-item">${btn(when(h.at),'instant',h.at)}<span>${e(h.owner)} · срок ${days(h.due)} · ${e(h.reason)}${h.run?' · протокол № '+h.run:''}</span></div>`).join('')}
        </details>`
      }).join('')||blank(d.profiles.length?'На этот момент поставки не назначены.':'Сначала создайте профиль поставки.')}
      <small>Просрочка относится к непредъявленным позициям. Дата предъявления фиксируется при привязке протокола.</small></section>`
  }
  function groups(){
    const rows=d.links.flatMap(v=>v.replacements.map(x=>({v,x})))
    if(!rows.length)return ''
    const grouped=new Map()
    for(const row of rows){
      const id=row.x.dataset||row.x.name
      if(!grouped.has(id))grouped.set(id,[])
      grouped.get(id).push(row)
    }
    return `<section class="tm-reviews"><h3>Пересмотр по моделям · ${rows.length}</h3>
      ${[...grouped.values()].map(group=>{
        const first=group[0].x
        const part=(chunk,i)=>`<div class="tm-batch">
          ${chunk.map(({v,x})=>`<div class="tm-replacement" data-pair="${v.link}" data-end="${x.side}">
          <div class="tm-line"><b>${e(v.title)} · ${e(v[x.side].native_id)}</b>${v.review?.decision==='defer'&&v.review.dataset===x.dataset?tag('Отложено','warm'):''}</div>
          <small>${e(v.standard)} · ${e(v.edition)} · п. ${e(v.clause)} · ${e(v.reason)}</small>
          <div data-choices></div></div>`).join('')}
          ${!opts.at&&first.dataset?btn('Подобрать для группы · '+chunk.length,'group',i+1):''}<output role="status"></output></div>`
        return `<details open><summary>${e(first.name)} · связей ${group.length}</summary>
          ${!first.dataset?blank('Прочитайте новую редакцию в СОД для подбора.'):''}
          ${Array.from({length:Math.ceil(group.length/20)},(_,i)=>part(group.slice(i*20,i*20+20),i)).join('')}</details>`
      }).join('')}<small>Для каждой связи нужно отдельное решение. Редакция норматива сохраняется.</small></section>`
  }
  async function propose(b){
    const box=b.closest('.tm-batch'),out=box.querySelector(':scope > output')
    const rows=[...box.querySelectorAll('[data-pair]')].map(el=>{
      const v=d.links.find(x=>x.link===+el.dataset.pair)
      const x=v.replacements.find(x=>x.side===el.dataset.end)
      return {el,v,x}
    })
    b.disabled=true;out.textContent='Подбираем кандидатов…'
    try{
      const token=(await (await fetch('/api/structure/config')).json()).write_token
      const response=await fetch('/api/structure/group-suggest?'+new URLSearchParams({project_id:project}),{
        method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':token},
        body:JSON.stringify({dataset:rows[0].x.dataset,sources:rows.map(({v,x})=>v[x.side])})})
      const r=await response.json()
      if(!response.ok)throw Error(r.error)
      if(!box.isConnected)return
      rows.forEach(({el,v,x},i)=>{
        const h=r.options[i]
        el.querySelector('[data-choices]').innerHTML=`<form data-decision="${v.link}" class="tm-check">
          <div class="tm-wide">Найдено ${h.matched} из ${h.total} ${h.tied>1?tag('Равные варианты · '+h.tied,'warm'):''}
          ${h.items.map(o=>`<label class="tm-pick"><input type="radio" name="choice" value="${e(o.object)}">
            <span><b>${e(o.native_id)} · ${e(o.name||o.category)} · ${o.score} балл.</b>
            <small>${o.reasons.map(e).join(' · ')}${o.conflicts.length?' · Расхождения '+o.conflicts.map(e).join(', '):''}</small></span></label>`).join('')}</div>
          <label>Основание в СОД<select name="version">${d.editions.map(f=>`<option value="${f.version}" ${v.document.version===f.version?'selected':''}>${e(f.name)} · № ${f.version}</option>`).join('')}</select></label>
          <label>Причина решения<input required name="reason"></label>
          ${h.items.length?'<button value="accept">Заменить элемент</button>':''}<button value="defer">Отложить</button>
          <output role="status"></output></form>`
      })
      out.textContent=''
    }catch(error){out.textContent=error.message}
    finally{b.disabled=false}
  }
  function archive(p){
    if(!p.baseline)return ''
    const url='/api/structure/cde/archive?'+e(new URLSearchParams({project_id:project,source_id:p.source,package:p.id}))
    return `<div class="tm-archive"><b>Архив конфигурации · ${p.baseline.sources.length} файлов</b>
      ${p.baseline.gaps.length?`<details><summary>Пробелы состава · ${p.baseline.gaps.length}</summary>${p.baseline.gaps.map(e).join('<br>')}</details>`:''}
      <p><a download href="${url}">Скачать ZIP с описью и зависимостями ↓</a></p>
      <details><summary>Проверить без Увязки</summary>
      <p>Передайте опись отдельно по доверенному каналу. Скачайте программу и запустите её на компьютере с Python 3.</p>
      <p><a download href="${url.replace('/archive?','/manifest?')}">Опись JSON ↓</a> · <a download href="/api/structure/cde/verifier">Программа проверки ↓</a></p>
      <code>python verify_configuration.py configuration-${p.id}.zip configuration-${p.id}.json --receipt proof.json</code>
      <small>Проверяются состав и контрольные суммы. Подлинность описи подтверждает передающая сторона.</small></details>
      <form data-archive="${url}"><label>Сверить сохранённый ZIP с этой версией<input type="file" name="file" accept=".zip" required></label>
      <button>Проверить архив</button><output role="status"></output></form>${verification(p)}</div>`
  }
  function rules(m,i){
    if(!m.history.length)return ''
    return `<details class="tm-rule"><summary>Редакции правил · ${m.history.length}</summary>
      ${m.history.map(c=>`<article><div class="tm-line"><b>№ ${c.id} · ${e(c.basis)}</b>${tag(c.passed?'Пройдено':'Есть отклонения',c.passed?'ok':'warm')}</div>
        <small>${btn(when(c.at),'instant',c.at)} · ${e(c.actor)} ${c.inherited?' · По правилу № '+c.inherited:''}</small>
        <p>${e(sections[c.section])} · от ${c.minimum} · ${c.fields.map(e).join(', ')}</p>
        ${Object.entries(c.constraints||{}).map(([k,v])=>`<p>${k==='unit'?'Единица':'Классификатор'} · ${e(v.path)} → ${v.values.map(e).join(', ')}<small>Отклонений ${c.mismatch[v.path]||0} · Пропусков ${c.missing[v.path]||0}</small></p>`).join('')}
        <form data-repeat="${c.id}" data-origin="${i}"><button>Воспроизвести</button>
        ${!opts.at&&d.models.length>1?`<label>Применить к другому снимку<select name="target"><option value="">Выберите снимок</option>${modelOptions(-1,i)}</select></label><button value="apply">Записать проверку</button>`:''}
        <output role="status"></output></form></article>`).join('')}</details>`
  }
  function modelLabel(m){
    if(!m)return 'Снимок недоступен'
    return (m.version?m.name.split('/').slice(1).join('/')||m.name:m.name)+(m.version?' · № '+m.version:'')
  }
  function modelOptions(index,skip=-1){
    return d.models.map((m,i)=>i===skip?'':`<option value="${i}" ${index===i?'selected':''}>${e(modelLabel(m))} · ${when(m.at)} · ${i+1}</option>`).join('')
  }
  function profileForm(p){
    const rules=d.models.flatMap(m=>m.history.map(c=>({m,c})))
      .filter(({m})=>!p||m.format?.toUpperCase()===p.format)
    if(!rules.length)return blank('Сначала сохраните проверку во вкладке «Поставка моделей».')
    return `<details class="tm-editor"><summary>${p?'Изменить состав правил':'＋ Назначить профиль'}</summary>
      <form class="tm-check" data-profile="${p?.id||0}">
      <label>Дисциплина<input required name="discipline" maxlength="100" placeholder="Генплан" value="${e(p?.discipline)}" ${p?'readonly':''}></label>
      <label>Этап<input required name="stage" maxlength="100" placeholder="РД" value="${e(p?.stage)}" ${p?'readonly':''}></label>
      <fieldset class="tm-wide"><legend>Правила одного формата</legend>
        ${rules.map(({m,c})=>`<label class="tm-pick"><input type="checkbox" name="rules" value="${c.id}" ${p?.rules.some(x=>x.uid===c.id)?'checked':''}>
        <span><b>№ ${c.id} · ${e(c.basis)}</b> · ${e(m.format?.toUpperCase())} · ${e(modelLabel(m))}
        <small>${e(sections[c.section])} · от ${c.minimum} · ${c.fields.map(e).join(', ')} ${Object.values(c.constraints||{}).map(v=>e(v.path)+' → '+v.values.map(e).join(', ')).join(' · ')}</small></span></label>`).join('')}
      </fieldset>
      <label>Основание<input name="reason" required maxlength="500"></label>
      <button>${p?'Назначить новую редакцию':'Назначить профиль'}</button><output class="tm-wide" role="status"></output></form></details>`
  }
  function profiles(){
    const model=ds=>d.models.find(m=>m.dataset===ds)
    return `<section class="tm-profiles"><div class="tm-line"><h3>Профили поставки · ${d.profiles.length}</h3>
      ${btn('К правилам','tab','models')}</div>
      <small>Для дисциплины, этапа и формата действует одна редакция. Изменение состава требует повторной проверки прежних поставок.</small>
      ${opts.at?'':profileForm(null)}
      ${d.profiles.map(p=>{
        const ready=p.runs.filter(r=>!r.stale&&r.passed).length
        const review=p.runs.filter(r=>r.stale).length
        const failed=p.runs.length-ready-review
        const verdict=r=>r.stale?'Повторить':r.passed?'Пройдено':'Отклонения'
        const available=d.models.filter(m=>m.format?.toUpperCase()===p.format)
        return `<article class="tm-profile" data-profile-card="${p.profile}"><div class="tm-line"><h3>${e(p.title)}</h3>${tag('Редакция '+p.revision,'ok')}</div>
          <div class="tm-pair"><div><small>Действует с ${when(p.at)} · ${e(p.actor)}</small><p>${e(p.reason)}</p>
          ${p.rules.map(r=>`<div class="tm-item"><span>№ ${r.uid} · ${e(r.basis)}</span>${tag(sections[r.section]||r.section)}</div>`).join('')}
          ${opts.at?'':profileForm(p)}</div>
          <div class="tm-run"><b>Итоги по снимкам · ${p.runs.length}</b>
          <div class="tm-track" aria-hidden="true">${p.runs.map(r=>`<i class="${r.stale?'review':r.passed?'proceed':'returned'}"></i>`).join('')}</div>
          <small>Пройдено ${ready} · Отклонения ${failed} · Повторить ${review}</small>
          ${p.runs.map(r=>`<div class="tm-item"><span>${e(modelLabel(model(r.dataset)))}<small>Редакция ${r.revision} · ${when(r.at)}</small></span>${tag(verdict(r),r.passed&&!r.stale?'ok':'warm')}</div>`).join('')}
          ${opts.at?'':`<form data-run="${p.id}"><label>Снимок ${e(p.format)}<select name="targetDataset" required><option value="">Выберите снимок</option>
            ${available.map(m=>`<option value="${e(m.dataset)}">${e(modelLabel(m))} · ${when(m.at)}</option>`).join('')}</select></label>
            <button>Проверить по профилю</button><output role="status"></output></form>`}</div></div>
          <div class="tm-revisions">${p.history.map(v=>`<article>${btn('№ '+v.revision+' · '+when(v.at),'instant',v.at)}
            <p>${e(v.reason)}</p><small>${v.rules.map(r=>'№ '+r.uid+' '+e(r.basis)).join(' · ')}</small></article>`).join('')}</div>
          <details><summary>Протоколы проверок · ${p.journal.length}</summary>
          ${p.journal.map(r=>`<div class="tm-item">${btn(when(r.at),'instant',r.at)} <b>${e(modelLabel(model(r.dataset)))} · ред. ${r.revision}</b>
            ${tag(verdict(r),r.passed?'ok':'warm')}</div>
            ${r.checks.map(c=>`<p>№ ${c.uid} · ${e(c.basis)} · ${c.passed?'Пройдено':'Проверить'}
              <small>Записей ${c.total} · Минимум ${c.minimum} · С отклонениями ${c.invalid}
               ${Object.keys(c.missing).map(k=>' · Нет '+e(k)+' — '+c.missing[k]).join('')}
               ${Object.keys(c.mismatch).map(k=>' · Не совпало '+e(k)+' — '+c.mismatch[k]).join('')}</small></p>`).join('')}`).join('')}</details>
          </article>`
      }).join('')||blank('На этот момент нет назначенных профилей.')}</section>`
  }
  async function candidates(form){
    const fields=form.elements,area=form.querySelector('[data-options]')
    const ref=()=>({left:{dataset:d.models[fields.leftModel.value].dataset,object:fields.left.value},
                   dataset:d.models[fields.rightModel.value].dataset})
    if(!fields.left.value){area.textContent='Сначала выберите исходный элемент слева.';return}
    const payload=JSON.stringify(ref())
    area.textContent='Сопоставляем элементы…'
    try{
      const token=(await (await fetch('/api/structure/config')).json()).write_token
      const res=await fetch('/api/structure/model-suggest?'+new URLSearchParams({project_id:project}),{
        method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':token},body:payload})
      const r=await res.json()
      if(!form.isConnected||payload!==JSON.stringify(ref()))return
      if(!res.ok)throw Error(r.error)
      area.innerHTML=`<div class="tm-line"><b>Проверено ${r.total} · Подходят ${r.matched} · Показано ${r.items.length}</b>
        ${r.tied>1?tag('Одинаковый лучший результат · '+r.tied,'warm'):''}</div>
        <small>Баллы отражают совпавшие признаки. Проверьте выбор по документации.</small>
        ${r.items.map(v=>`<button type="button" class="tm-candidate" data-pick="${e(v.object)}" data-label="${e([v.native_id,v.name,v.category,v.layer].filter(Boolean).join(' · '))}">
          <span><b>${e(v.native_id)} · ${e(v.name||v.category)} · ${e(v.layer)}</b>
          <small>${v.reasons.map(e).join(' · ')}</small>
          ${v.conflicts.length?tag('Расхождения · '+v.conflicts.join(', '),'warm'):v.weak?tag('Мало признаков','warm'):''}</span>
          <span class="tm-score">Баллы · ${v.score} <i style="width:${100*v.score/r.items[0].score}%"></i></span></button>`).join('')||blank('Совпадений недостаточно. Доступен ручной поиск.')}`
    }catch(error){area.textContent=error.message}
  }
  function lineage(){
    const stale=d.links.filter(v=>v.reasons.length).length
    const node=v=>`<div><small>${e(modelLabel(d.models.find(m=>m.dataset===v.dataset)))}</small><b>${e(v.name||v.category||'Элемент')} · ${e(v.native_id)}</b><small>${e(v.layer)} · ${when(d.models.find(m=>m.dataset===v.dataset)?.at)}</small></div>`
    const doc=v=>`<a href="/api/structure/cde/version?${e(new URLSearchParams({project_id:project,source_id:v.document.source,version:v.document.version}))}">${e(v.document.name)} · № ${v.document.version} ↓</a>`
    return `${groups()}<section><div class="tm-line"><h3>История элементов · ${d.links.length}</h3>
      ${tag('Перепроверить · '+stale,stale?'warm':'ok')}</div>
      <p>Связи подтверждает специалист. При смене документа или модели потребуется пересмотр.</p>
      ${!opts.at?d.models.length>=2&&d.editions.length?editor():blank('Нужны два снимка и документ СОД.'):blank('Чтобы записать новую связь, перейдите к текущему состоянию.')}
      ${d.links.map(v=>`<article class="tm-link"><div class="tm-line"><h4>${e(v.title)} · редакция ${v.revision}</h4>
        ${!opts.at?btn('Пересмотреть','revise',v.link):''}</div>
        ${v.reasons.map(r=>`<p class="tm-alert">${e(r)}</p>`).join('')}
        <div class="tm-graph">${node(v.left)}<div class="tm-core"><small>Основание связи</small><b>${e(v.standard)} · ${e(v.edition)}</b>
        <small>п. ${e(v.clause)}</small></div>${node(v.right)}</div>
        <p>${doc(v)} · ${e(v.reason)}</p>
        ${v.review?tag(v.review.decision==='defer'?'Решение отложено':'Элемент заменён',v.review.decision==='defer'?'warm':'ok'):''}
        ${v.selection?`<small>Выбор из предложенных · ${v.selection.reasons.map(e).join(' · ')} · кандидатов ${v.selection.matched}
          ${v.selection.tied>1?' · с равным лучшим результатом '+v.selection.tied:''} ${v.selection.conflicts.length?' · расходятся '+v.selection.conflicts.map(e).join(', '):''}</small>`:''}
        ${v.preview?.length?`<div class="tm-properties"><div class="tm-diff"><small>Свойство</small><small>Было</small><small>Стало</small></div>
          ${v.preview.map(r=>`<div class="tm-diff"><b>${e(({start:'Начало',end:'Конец',length:'Длина',radius:'Радиус',width:'Ширина',height:'Высота',layer:'Слой'})[r.field]||r.field)}</b>
          <del>${e(r.before)}</del><span>${e(r.after)}</span></div>`).join('')}</div>`:''}
        ${v.changed?`<details><summary>Различаются свойства · ${v.changed}</summary>${v.fields.map(e).join(', ')}${v.changed>60?' …':''}</details>`:'<small>Извлечённые свойства совпадают.</small>'}
        <div class="tm-revisions">${v.history.map(h=>`<article>${btn('№ '+h.revision+' · '+when(h.at),'instant',h.at)}
        <p>${e(h.left.native_id)} → ${e(h.right.native_id)} · ${doc(h)}</p>
        <small>${e(h.standard)} · ${e(h.edition)} · п. ${e(h.clause)}${h.review?(h.review.decision==='accept'?' · Замена':' · Отложено'):''}<br>${e(h.actor)} · ${e(h.reason)}</small></article>`).join('')}</div>
      </article>`).join('')||blank('На этот момент нет зарегистрированных связей.')}</section>`
  }
  function editor(v=null){
    const side=(s,label)=>`<fieldset data-side="${s}"><legend>${label}</legend>
      <label>Снимок<select name="${s}Model">${modelOptions(v?d.models.findIndex(m=>m.dataset===v[s].dataset):s==='left'?1:0)}</select></label>
      <label>Название, слой или ID<input maxlength="200" name="${s}Query"></label>
      <button type="button" data-find>Найти элементы</button><button type="button" data-more hidden>Ещё</button>
      <label>Элемент<select name="${s}" required>${v?`<option value="${e(v[s].object)}">${e(v[s].native_id)} · ${e(v[s].name||v[s].category)}</option>`:'<option value="">Сначала выполните поиск</option>'}</select></label>
      <small role="status"></small></fieldset>`
    return `<details class="tm-editor" ${v?'open':''}><summary>${v?'Пересмотр · '+e(v.title):'＋ Связать элементы'}</summary>
      <form class="tm-check" data-link="${v?.link||''}" data-expected="${v?.revision||0}">
      ${side('left','Откуда')}${side('right','Куда')}
      <div class="tm-wide"><button type="button" data-suggest>Подобрать во втором снимке</button>
      <div data-options aria-live="polite"></div></div>
      <label>Название связи<input required name="title" value="${e(v?.title)}"></label>
      <label>Основание в СОД<select name="version" required><option value="">Выберите документ</option>${d.editions.map(f=>`<option value="${f.version}" ${v?.document.version===f.version?'selected':''}>${e(f.name)} · № ${f.version}</option>`).join('')}</select></label>
      ${Object.entries({standard:'Нормативный документ',edition:'Редакция',clause:'Пункт',reason:'Причина и основание'}).map(([k,label])=>`<label>${label}<input required name="${k}" value="${k==='reason'?'':e(v?.[k])}"></label>`).join('')}
      <button>${v?'Сохранить новую редакцию':'Подтвердить связь'}</button><output role="alert"></output></form></details>`
  }
  async function find(box,offset){
    const side=box.dataset.side,form=box.closest('form').elements
    const select=form[side],more=box.querySelector('[data-more]'),status=box.querySelector('small')
    const query=form[side+'Query'].value,dataset=d.models[form[side+'Model'].value].dataset
    const params=new URLSearchParams({project_id:project,dataset,query,offset})
    status.textContent='Поиск…'
    try{
      const res=await fetch('/api/structure/model-elements?'+params),r=await res.json()
      if(!box.isConnected||form[side+'Query'].value!==query||d.models[form[side+'Model'].value].dataset!==dataset)return
      if(!res.ok)throw Error(r.error)
      if(!offset)select.innerHTML='<option value="">Выберите элемент</option>'
      for(const row of r.items)select.add(new Option([row.native_id,row.name,row.category,row.layer].filter(Boolean).join(' · '),row.object))
      more.hidden=r.more===null;more.dataset.more=r.more
      status.textContent=select.length>1?'Показано · '+(select.length-1):'Ничего не найдено'
    }catch(error){status.textContent=error.message}
  }
  function cde(){
    return `<div class="tm-pair"><section><h3>Комплекты · ${d.packages.length}</h3>
      ${d.packages.map(p=>`<details ${String(p.id)===search.get('tm_package')?'open':''}><summary>№ ${p.id} · ${e(p.title)} ${tag(p.receipt?'Получено':status[p.issue]||'Опись')}</summary>
        <p>${e(p.recipient)} · № ${p.revision} · ${when(p.at)}</p>
        ${archive(p)}
        ${p.letter?`<p>Исх. № ${e(p.letter.number)} от ${days(p.letter.issued)} · Отправок ${p.attempts?.length||0}</p>`:''}
        ${p.receipt?`<p>Получено ${days(p.receipt.received_on)} · зарегистрировано ${when(p.receipt.recorded_at)} · ${e(p.receipt.evidence)}</p>`:''}
        ${p.plan_changed||p.changed.length?`<p class="tm-alert">Сменились основания · ${p.plan_changed?'план ':''}${p.changed.map(e).join(', ')}</p>`:''}
        ${p.roster?`<p>Список сверил ${e(p.roster.actor)} · ${e(p.roster.reason)}</p>`:''}
        ${p.control?`<p>${e(status[p.control.action])} · ${e(p.control.reason)}</p>`:''}
        ${p.lines.map(l=>`<small>${e(l.code)} · ${e(l.name)} · ${l.version?'№ '+l.version:'Без файла'} ${e(status[p.reviews?.[l.code]])}</small>`).join('')}
        ${Object.entries(p.measures||{}).map(([k,v])=>`<p>${e(k)} · ${e(status[v.action])} · ${e(v.reason)} ${e(v.value??v.observed)} ${e(v.unit)} ${v.breach?tag('Порог нарушен','warm'):''}</p>`).join('')}
        <a href="${href({store:p.source,package:p.id})}#cde">Текущая карточка ↗</a></details>`).join('')}
       <h3>Обязательства · ${d.transfers.length}</h3>
       ${d.transfers.map(t=>`<p>${e(t.title)} ${tag(status[t.action])}<small>${e(t.owner)} · ${days(t.due)} · ${e(t.protocol)}</small></p>`).join('')}</section>
      <section><h3>Источники проекта</h3>${[...d.files,...d.documents].map(f=>`<details><summary>${e(f.name)}${f.version?' · № '+f.version:''}</summary>
       <small>Зарегистрировано ${when(f.at)} · SHA-256 ${e(f.sha256)}</small></details>`).join('')||blank('Нет сохранённых версий.')}</section></div>`
  }
  function changes(){
    return `<section><details><summary>Журнал до выбранного момента · последние ${d.log.length}</summary>
       ${d.log.map(x=>`<div class="tm-item">${btn(when(x.at),'instant',x.at)}<span>${e(x.title)}</span></div>`).join('')}</details>
       <h3>Изменения между срезами · ${d.changes.length}</h3>
      <p>Последнее состояние каждой изменённой записи за период. Сравнение вариантов доступно в разделе «Связи».</p>
      ${d.changes.map(c=>`<div class="tm-item"><span>${tag(types[c.kind])} ${e(c.title)}</span><b>${e(status[c.before]||c.before||'—')} → ${e(status[c.after]||c.after||'—')}</b></div>`).join('')||blank('Изменений за период нет.')}</section>`
  }
  function body(){
    q('[data-body]').innerHTML=({overview,trace,quality,impact,cde,models,profiles,schedule,lineage,changes})[tab]()
    if(tab==='cde'&&search.get('tm_package'))q('details[open] .tm-archive')?.scrollIntoView({block:'center'})
  }
  function move(at){
    if(at)opts.at=at
    else delete opts.at
    if(opts.compare&&at){
      const start=opts.compare.length===10?opts.compare+'T23:59:59.999999':opts.compare
      if(at.length===10?start.slice(0,10)>at:start>at)delete opts.compare
    }
    delete opts.other
    return load()
  }
  host.oninput=ev=>{
    stop()
    if(ev.target.matches('[data-tick]')){
      const i=+ev.target.value
      q('[data-moment]').textContent=when(d.ticks[i].at)
      q('.tm-ruler').style.setProperty('--pct',(100*i/Math.max(1,d.ticks.length-1))+'%')
    }
  }
  host.onchange=ev=>{
    stop()
    const f=ev.target,v=f.value
    if(f.matches('[data-side] select,[data-side] input')){
      const form=f.closest('form')
      form.querySelector('[data-options]').replaceChildren()
      if(form.dataset.picked)form.elements.right.value=''
      delete form.dataset.picked
    }
    if(f.matches('[data-side] select[name$=Model], [data-side] input')){
      const box=f.closest('[data-side]')
      box.querySelector('select[required]').innerHTML='<option value="">Повторите поиск</option>'
      box.querySelector('[data-more]').hidden=true
      box.querySelector('small').textContent=''
    }
    if(f.matches('[data-tick]'))move(d.ticks[+v].at)
    if(f.matches('[data-date]'))move(v)
    if(f.matches('[data-before]')){
      if(v)opts.compare=v===d.at.slice(0,10)?d.at:v
      else delete opts.compare
      delete opts.other;load()
    }
    if(f.matches('[data-plan]')){opts.plan=v;delete opts.other;load()}
    if(f.matches('[data-other]')){if(v)opts.other=v;else delete opts.other;load()}
    if(f.matches('[data-focus]')){key=v;body()}
  }
  host.onclick=ev=>{
    const b=ev.target.closest('button')
    if(b?.dataset.play){
      if(playing)return stop()
      if(host.hasAttribute('aria-busy'))return
      playing=true
      advance(true)
      return
    }
    stop()
    if(b?.dataset.group)return propose(b)
    if(b?.matches('[data-suggest]'))return candidates(b.closest('form'))
    if(b?.dataset.pick){
      const form=b.closest('form'),select=form.elements.right
      select.replaceChildren(new Option(b.dataset.label,b.dataset.pick,true,true))
      form.dataset.picked=b.dataset.pick
      for(const row of form.querySelectorAll('[data-pick]'))row.setAttribute('aria-pressed',String(row===b))
      return
    }
    if(b?.matches('[data-find],[data-more]'))return find(b.closest('[data-side]'),+b.dataset.more||0)
    if(b?.dataset.revise){
      q('.tm-editor').outerHTML=editor(d.links.find(x=>x.link===+b.dataset.revise))
      q('.tm-editor').scrollIntoView({block:'center'})
      return
    }
    if(!b||b.closest('form'))return
    const a=b.dataset
    if(a.latest){delete opts.at;delete opts.other;delete opts.compare;load();return}
    if(a.from){opts.compare=d.at;move();return}
    if(a.instant)return move(a.instant)
    if(a.track){track=a.track;render();return}
    if(a.step){const v=d.ticks[nextIndex(Number(a.step))];if(v)move(v.at)}
    if(a.pin){opts.at=d.at;opts.compare=d.compare;if(d.plan)opts.plan=d.plan;render();q('[data-pin]').textContent='Ссылка в адресной строке'}
    if(a.blockers){
      for(const row of host.querySelectorAll('.tm-plan')){
        const v=d.plans.find(v=>v.id===row.dataset.select)
        row.hidden=!['review','returned'].includes(v.status)
        if(!row.hidden)row.closest('details').open=true
      }
      const title=q('.tm-pair h3')
      title.textContent='Требуют внимания · '+d.plans.filter(v=>['review','returned'].includes(v.status)).length+' '
      title.insertAdjacentHTML('beforeend',btn('Все планы','tab','overview'))
      title.scrollIntoView({block:'center'})
      return
    }
    if(a.select){opts.plan=a.select;delete opts.other;load()}
    if(a.tab||a.node){
      tab=a.tab||'impact';key=a.node;render()
      if(a.node)q('.tm-tabs').scrollIntoView({block:'start'})
    }
    if(a.csv){
      const rows=[['Время','Начало','Область','Запись','Поле','Было','Стало']]
      for(const c of d.changes)rows.push([d.at,d.compare,types[c.kind],c.title,'',c.before,c.after])
      for(const n of d.nodes)for(const item of n.delta)rows.push([d.at,opts.other?d.at:d.compare,selected()?.name,n.title,titles[item.field]||item.field,fmt(item.before),fmt(item.after)])
      exportCSV(rows,'срез-'+d.at.slice(0,10))
    }
  }
  host.onsubmit=async ev=>{
    ev.preventDefault()
    const form=ev.target,f=Object.fromEntries(new FormData(form)),out=form.querySelector('output')
    const submit=ev.submitter||form.querySelector('button:not([type=button])')
    submit.disabled=true
    out.textContent='Проверяем…'
    try{
      const token=(await (await fetch('/api/structure/config')).json()).write_token
      if(!form.isConnected)return
      const {archive,link,repeat,model,profile,run}=form.dataset
      let action,payload,idx=model
      const {planEntry,present,proof,decision}=form.dataset
      if(planEntry||present){
        const t=d.expected.find(x=>x.item===+(planEntry||present))
        action='delivery-plan'
        payload={uid:t?.active||+f.uid,item:t?.item||null,expected:t?.id||0,reason:f.reason,
          ...(present?{run:+f.run}:{title:f.title,owner:f.owner,due:f.due})}
      }else if(proof){
        const p=d.packages.find(v=>v.id===+proof)
        action='archive-evidence'
        payload={key:p.source,package:p.id,action:submit.value,expected:p.verifications[0]?.id||0,reason:f.reason}
        if(f.proofFile){
          if(f.proofFile.size>16384)throw Error('Квитанция превышает 16 КБ')
          try{payload.receipt=JSON.parse(await f.proofFile.text())}catch{throw Error('Выберите квитанцию JSON')}
        }
      }else if(decision){
        const side=form.closest('[data-pair]').dataset.end,v=d.links.find(x=>x.link===+decision)
        if(submit.value==='accept'&&!f.choice)throw Error('Выберите элемент или отложите решение')
        action='group-decision'
        payload={link:v.link,side,dataset:v.replacements.find(x=>x.side===side).dataset,object:f.choice,
          version:+f.version,reason:f.reason,decision:submit.value,expected:v.revision}
      }else if(archive){
        payload=f.file
      }else if(profile!==undefined){
        action='profile-save'
        payload={discipline:f.discipline,stage:f.stage,rules:new FormData(form).getAll('rules').map(Number),reason:f.reason,expected:+profile}
      }else if(run!==undefined){
        action='profile-apply'
        const spec=d.profiles.find(p=>p.id===+run)
        payload={uid:+run,dataset:f.targetDataset,expected:spec.runs.find(r=>r.dataset===f.targetDataset)?.id||0}
      }else if(link!==undefined){
        action='model-link'
        const side=k=>({dataset:d.models[f[k+'Model']].dataset,object:f[k]})
        payload={left:side('left'),right:side('right'),suggested:form.dataset.picked===f.right,link:link?+link:null,expected:+form.dataset.expected,
          title:f.title,standard:f.standard,edition:f.edition,clause:f.clause,reason:f.reason,version:+f.version}
      }else if(repeat){
        action='model-repeat';payload={uid:+repeat}
        if(submit.value==='apply'){
          if(!f.target)throw Error('Выберите другой снимок')
          idx=f.target
          payload.dataset=d.models[idx].dataset
          payload.expected=d.models[idx].check?.id||0
        }
      }else{
        action='model-delivery'
        const m=d.models[model],csv=v=>v.split(',').map(s=>s.trim()),constraints={}
        for(const k of ['unit','classifier']){
          const path=f[k+'Path'].trim(),values=f[k+'Values'].trim()
          if(path||values){
            if(!path||!values)throw Error('Заполните путь и разрешённые значения вместе')
            constraints[k]={path,values:csv(values)}
          }
        }
        payload={section:f.section,basis:f.basis,fields:csv(f.fields),minimum:+f.minimum,constraints,
          dataset:m.dataset,expected:m.check?.id||0}
      }
      const res=await fetch(archive||'/api/structure/'+action+'?'+new URLSearchParams({project_id:project}),{
        method:'POST',headers:{'Content-Type':archive?'application/octet-stream':'application/json','X-Uvyazka-Token':token},
        body:archive?payload:JSON.stringify(payload)})
      const r=await res.json()
      if(!res.ok)throw Error(r.error)
      if(!form.isConnected)return
      if(archive){out.textContent=`Состав и содержимое совпадают · ${r.count} файлов. Пробелов исходной конфигурации · ${r.gaps.length}`;return}
      if(repeat&&submit.value!=='apply'){
        out.textContent=(r.matches?'Результат совпал':'Результат изменился')+` · Проверено ${r.total} · С отклонениями ${r.invalid}`
        return
      }
      const pending=decision?[...host.querySelectorAll('[data-pair]')].filter(row=>+row.dataset.pair!==+decision).map(row=>({
        id:row.dataset.pair,side:row.dataset.end,box:row.querySelector('[data-choices]'),
        version:d.links.find(v=>v.link===+row.dataset.pair).revision
      })):[]
      await load()
      if(decision){
        for(const row of pending){
          const dest=q(`[data-pair="${row.id}"][data-end="${row.side}"] [data-choices]`)
          if(dest&&d.links.find(v=>v.link===+row.id)?.revision===row.version)dest.replaceWith(row.box)
        }
        const note=document.createElement('p')
        note.className='tm-notice';note.setAttribute('role','status')
        note.textContent=r.title+(r.review.decision==='accept'?' · Элемент заменён':' · Решение отложено')
        q('[data-body]')?.prepend(note)
        return
      }
      if(proof){
        const block=q(`[data-proof="${proof}"]`)?.closest('.tm-archive')
        if(block){block.closest('details').open=true;block.scrollIntoView({block:'center'})}
        return
      }
      if(planEntry||present){
        const entry=q(`[data-entry="${r.item}"]`)
        if(entry){entry.open=true;entry.scrollIntoView({block:'center'})}
        return
      }
      if(profile!==undefined||run!==undefined){
        const card=q(`[data-profile-card="${r.profile}"]`)
        if(card&&run!==undefined)card.querySelector(':scope > details').open=true
        card?.scrollIntoView({block:'start'})
        return
      }
      const el=link!==undefined?q('.tm-link'):q(`[data-model="${idx}"]`)?.closest('details')
      if(el){el.open=true;el.scrollIntoView({block:'center'})}
    }catch(error){out.textContent=error.message}
    finally{submit.disabled=false}
  }
  await load()
}
