const iso=(s,n)=>new Date(Date.parse(s)+86400000*n).toISOString().slice(0,10)
const day=(s,opts={day:'numeric',month:'short'})=>new Date(s+'T12:00:00').toLocaleDateString('ru-RU',opts)
const num=x=>Number(x).toLocaleString('ru-RU')
const target=(project,edition)=>'/?'+new URLSearchParams({project,bi_view:'reports',edition})+'#bi'
const jump=(project,plan,version,key,protocol)=>{
  const query=new URLSearchParams({project,lc_plan:plan,lc_version:version,lc_tab:key?'model':'control'})
  if(key)query.set('lc_item',key)
  if(protocol)query.set('lc_protocol',protocol)
  return '/?'+query+'#lifecycle'
}
const url=project=>'/api/structure/report-control?'+new URLSearchParams({project_id:project})
async function request(path,options){
  const res=await fetch(path,options)
  const data=await res.json()
  if(!res.ok)throw Error(data.error||'Не удалось получить данные')
  return data
}
function edit(host,project,esc,{action,heading,hint,fields,hidden={},submit},done){
  const dialog=document.createElement('dialog')
  dialog.className='rc-dialog'
  host.append(dialog)
  dialog.innerHTML=`<form><header><h2>${esc(heading)}</h2><button type="button" aria-label="Закрыть">×</button></header>
    <p>${esc(hint)}</p>${[...fields,['actor','Кто вносит запись']].map(([key,title,options,value])=>`<label>${title}
      ${Array.isArray(options)?`<select name="${key}" ${key==='plan_id'?'':'required'}>${options.map(([k,label])=>`<option value="${esc(k)}">${esc(label)}</option>`).join('')}</select>`:
        `<input name="${key}" type="${options||'text'}" required value="${esc(value||'')}" maxlength="${key==='actor'?200:500}">`}</label>`).join('')}
    <output role="alert"></output><button type="submit" class="rc-primary">${submit}</button></form>`
  dialog.onclose=()=>dialog.remove()
  const form=dialog.querySelector('form')
  form.querySelector('button').onclick=()=>dialog.close()
  let key=crypto.randomUUID()
  form.oninput=()=>{key=crypto.randomUUID()}
  form.onsubmit=async e=>{
    e.preventDefault()
    const {actor,...values}=Object.fromEntries(new FormData(form))
    const button=form.querySelector('[type=submit]')
    if(!values.plan_id)delete values.plan_id
    for(const k of ['edition','decision'])if(k in values)values[k]=Number(values[k])
    const body=JSON.stringify({action,actor,fields:{...hidden,...values},request_id:key})
    button.disabled=true
    try{
      const token=await request('/api/structure/config')
      if(!dialog.isConnected)return
      await request(url(project),{method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':token.write_token},body})
      dialog.close()
      await done()
    }catch(error){form.querySelector('output').textContent=error.message}
    finally{button.disabled=false}
  }
  dialog.showModal()
}

export async function questions(host,project,esc,edition){
  if(!edition.data.items.length)return
  const state=await request(url(project))
  if(!host.isConnected)return
  const active=state.requests.filter(x=>x.edition===edition.edition)
  const byLine=new Map(active.map(x=>[x.line,x]))
  host.innerHTML=`<details class="rc-questions"><summary>Запросы решений · ${active.length} <span>Выбрать отклонение</span></summary>
    ${edition.data.items.map((row,i)=>{
      const item=byLine.get(i+1)
      return `<div><span><b>${esc(row.title)}</b><small>${esc(row.reason)}</small></span>${item?
        `<a href="/?${esc(new URLSearchParams({project,bi_view:'control',request:item.id}).toString())}#bi">${item.resolution?'Протокол':'На контроле'} ↗</a>`:
        `<button data-ask="${i}">Запросить решение</button>`}</div>`
    }).join('')}</details>`
  host.onclick=e=>{
    const button=e.target.closest('[data-ask]')
    if(!button)return
    const index=+button.dataset.ask,row=edition.data.items[index]
    edit(host,project,esc,{action:'request',heading:'Запрос решения',hint:row.title+' · '+row.reason,
      hidden:{edition:edition.edition,line:index+1},fields:[['title','Какое решение нужно'],['owner','Ответственный','text',row.owner],['due','Срок','date',iso(state.today,3)]],
      submit:'Поставить на контроль'},async()=>{
        await questions(host,project,esc,edition)
        host.querySelector('details').open=true
      })
  }
}

export async function controlPanel(host,project,esc){
  const $=s=>host.querySelector(s)
  const cdeUrl='/api/structure/cde?'+new URLSearchParams({project_id:project})
  let [data,cde]=await Promise.all([request(url(project)),request(cdeUrl).catch(()=>null)])
  let maps=[]
  function riskMaps(risks,target){
    const groups=new Map()
    for(const entry of risks){
      const {p,r}=entry,plan=p.baseline.configuration.plan
      if(!r.scale)continue
      const k=JSON.stringify([plan.plan_id,plan.revision,r.scale])
      if(!groups.has(k))groups.set(k,[])
      groups.get(k).push(entry)
    }
    maps=[...groups.values()].map(group=>box=>{
      const {r,p}=group[0],plan=p.baseline.configuration.plan
      const scale=plan.rows[r.scale]?.title||'Шкала плана'
      const levels=['low','medium','high']
      const caption=(k,v)=>esc(r.labels?.[k+'_'+v]||({low:'Низкая',medium:'Средняя',high:'Высокая'})[v])
      const modes={before:'Исходно',forecast:'Прогноз',actual:'Факт'}
      let mode='before',cell=null
      function drawMap(){
        const values=group.map(({r})=>mode==='forecast'?[r.residual_likelihood,r.residual_impact]:
          mode==='actual'?[r.evaluation?.likelihood,r.evaluation?.impact]:[r.likelihood,r.impact])
        const byCell=values.map(([y,x])=>levels.includes(x)&&levels.includes(y)?(2-levels.indexOf(y))*3+levels.indexOf(x):-1)
        const missing=byCell.filter(i=>i<0).length
        box.innerHTML=`<b>${esc(scale)} · план № ${plan.revision}</b><small>${esc(plan.name)} · рисков в комплектах ${group.length}</small>
          <div class="rc-map-switch">${Object.entries(modes).map(([v,n])=>`<button data-period="${v}" aria-pressed="${mode===v}">${n}</button>`).join('')}</div>
          <div class="rc-map-grid">
          ${levels.slice().reverse().map((y,row)=>`<span>${caption('chance',y)}</span>${levels.map((x,col)=>{
            const index=row*3+col,count=byCell.filter(i=>i===index).length
            return `<button data-square="${index}" aria-pressed="${cell===index}" aria-label="${caption('chance',y)}, ${caption('effect',x)} · ${count}" ${count?'':'disabled'}>${count||'·'}</button>`
          }).join('')}`).join('')}
          <span></span>${levels.map(x=>`<span>${caption('effect',x)}</span>`).join('')}</div>
          <small>↑ Вероятность　→ Последствия</small>
          ${missing?`<button data-square="-1" aria-pressed="${cell===-1}">Без оценки · ${missing}</button>`:''}
          <div aria-live="polite">${group.map(({p,r},i)=>cell===byCell[i]?`<a href="${target(p,p.id)}">№ ${p.id} · ${esc(r.title)} ↗</a>`:'').join('')}</div>`
      }
      box.onclick=e=>{
        const el=e.target.closest('button')
        if(!el)return
        e.stopPropagation()
        if(el.hasAttribute('data-period')){mode=el.dataset.period;cell=null}
        else cell=cell===Number(el.dataset.square)?null:Number(el.dataset.square)
        const selector=el.hasAttribute('data-period')?'[data-period="'+mode+'"]':'[data-square="'+el.dataset.square+'"]'
        drawMap()
        box.querySelector(selector)?.focus({preventScroll:true})
      }
      drawMap()
    })
    return maps.map(()=>'<div class="rc-risk-map"></div>').join('')
  }
  function distribution(){
    if(!cde)return '<section><p>Не удалось открыть реестр выдачи СОД.</p></section>'
    const groups=[
      ['Проверить',['conflict','uncertain','sending'],'overdue'],
      ['Рабочие',['draft'],'upcoming'],['На выдачу',['shared'],'open'],
      ['Опубликованы',['published'],'delivered'],['Заменены',['superseded'],'upcoming']
    ]
    const packages=cde.packages||[]
    const archiveIds=new Set(packages.map(p=>p.issue))
    const rows=cde.issues.filter(i=>i.state!=='withdrawn'&&!archiveIds.has(i.id))
    const sets=packages.filter(p=>p.state!=='withdrawn'&&!p.annulled)
    const docs=sets.flatMap(p=>p.lines.filter(l=>l.review).map(l=>({p,l})))
    const progress=[['accepted','Принято','#159683'],['returned','Возврат','#db7356'],['pending','Без ответа','#dba746']]
      .map(([status,title,color])=>({title,color,count:docs.filter(d=>d.l.review.status===status).length}))
    const flagged=docs.filter(({p,l})=>(l.review.status==='returned'&&!l.successor)||(p.review.overdue&&l.review.status==='pending'))
    const follow=docs.filter(({l})=>l.successor)
    const amendments=sets.flatMap(p=>p.review?.history.filter(e=>e.correction).map(e=>({p,e}))||[])
    const target=(p,id)=>'/?'+esc(new URLSearchParams({project,package:id,store:p.source_id}).toString())+'#cde'
    const copies=sets.flatMap(p=>(p.copies||[]).map(c=>({p,c})))
    const stages=[['open','Уведомить','#da7954'],['notified','Ждём отзыв','#d6a53e'],['recalled','Отозвано','#159683']]
      .map(([key,title,color])=>({title,color,rows:copies.filter(({c})=>c.state===key)}))
    const alignments=(cde.alignments||[]).filter((r,i,rows)=>rows.findIndex(x=>x.version===r.version&&x.previous===r.previous)===i)
    const checks=alignments.filter(x=>x.outdated)
    const catalogs=cde.surveys||[]
    const complete=sets.filter(p=>p.full)
    const letters=sets.filter(p=>p.state==='published')
    const marks=(cde.benchmarks||[]).filter(m=>m.state!=='replaced')
    const verified=letters.filter(p=>p.letters?.[0]?.dispatch?.outlook)
    const mailStatus=p=>{
      const check=p.letters[0].checks?.[0]
      if(!check)return 'Доставка не проверена'
      const counts=check.notices.reduce((a,n)=>{a[n.kind]=(a[n.kind]||0)+1;return a},{})
      const lines=[['failed','Недоставка'],['delayed','Задержка'],['auto','Автоответы'],['report','Уведомления'],['delivered','Доставлено сервером'],['relayed','Передано дальше'],['expanded','Рассылка раскрыта']]
        .filter(([k])=>counts[k]).map(([k,title])=>title+' · '+counts[k])
      const rows=check.notices.flatMap(n=>n.results||[])
      if(rows.length)lines.push('Строк по адресату '+rows.filter(r=>r.selected).length+' из '+rows.length)
      return (lines.join(' · ')||'Нет связанных уведомлений')+(check.partial?' · Поиск неполный':'')
    }
    const transfers=cde.transfers||[]
    const batches=[...new Map(packages.filter(p=>p.batch).map(p=>[p.batch.id,p])).values()]
    const handState={retired:'Закрыто',replaced:'Перенесено',sent:'Ждёт приёмки',accepted:'В работе',completed:'Выполнено',returned:'Возвращено',stale:'Проверить основание'}
    const riskState={breach:'Нарушен порог',watch:'Наблюдение',open:'Нужна мера',assigned:'На контроле',evaluate:'Оценить результат',accepted:'Риск принят',rework:'Новая мера',stale:'Проверить заново'}
    const continuity=transfers.length||batches.length?`<section class="rc-delivery rc-config"><header><h2>Передача и получение</h2></header>
      ${transfers.length?`<details class="rc-again" open><summary>Обязательства по этапам<b>${transfers.filter(t=>t.status==='completed').length} / ${transfers.length}</b></summary>
        ${transfers.map(t=>`<a href="/?${esc(new URLSearchParams({project,lc_plan:t.target}).toString())}#lifecycle">
        ${esc(t.title)} ↗<small>${esc(t.source_name)} → ${esc(t.target_name)}</small>
        <small>${handState[t.status]}${t.overdue?' · <strong>Срок прошёл</strong>':''} · ${esc(t.owner)} · ${day(t.due)}</small></a>`).join('')}</details>`:''}
      ${batches.map(p=>`<details class="rc-again" open><summary>Рассылка № ${p.batch.id} · ${p.batch.audit.state==='changed'?'проверить адресатов':'получили'}<b>${p.batch.received} / ${p.batch.total}</b></summary>
        <div class="rc-stripe" aria-hidden="true">${p.batch.rows.map(r=>`<i style="flex:1" data-mode="${r.received?'approved':r.retry?'revise':r.attempts?'frozen':'pending'}"></i>`).join('')}</div>
        ${p.batch.rows.map(r=>`<a href="${target(p,r.package)}">${esc(r.recipient)} ↗<small>${r.status==='withdrawn'?'Отозван':r.received?'Получено':r.retry?'<strong>Проверить повтор</strong>':r.attempts?'Ждём квитанцию':'Ждём отправку'} · № ${r.package} · Отправок ${r.attempts}</small></a>`).join('')}</details>`).join('')}</section>`:''
    const configs=sets.filter(p=>p.baseline)
    const changes=configs.filter(p=>['changed','revise','incomplete'].includes(p.baseline.status))
    const risks=configs.flatMap(p=>p.baseline.risks.map(r=>({p,r}))).sort((a,b)=>Number(b.r.overdue)-Number(a.r.overdue)||Number(a.r.done)-Number(b.r.done))
    const retries=letters.filter(p=>['failed','delayed','retry_pending','resent'].includes(p.delivery?.status))
    const states={changed:'Перепроверить',incomplete:'Пробелы',revise:'Перевыпустить',frozen:'На утверждении',verified:'Проверено',approved:'Утверждено',
      failed:'Недоставка',delayed:'Задержка',retry_pending:'Подтвердить повтор',resent:'Повтор отправлен'}
    const byStatus=['changed','incomplete','revise','frozen','verified','approved'].map(status=>({status,items:configs.filter(p=>p.baseline.status===status)})).filter(s=>s.items.length)
    const controls=configs.length||retries.length?`<section class="rc-delivery rc-config"><header><h2>Состав и риски</h2><a href="#cde">СОД ↗</a></header>
      ${configs.length?`<div class="rc-stripe" aria-hidden="true">${byStatus.map(g=>`<i data-mode="${g.status}" style="flex:${g.items.length}"></i>`).join('')}</div>
      ${byStatus.map(g=>`<details class="rc-again" ${g.items.some(p=>changes.includes(p))?'open':''}>
        <summary><em data-mode="${g.status}"></em> ${states[g.status]}<b>${g.items.length}</b></summary>
        ${g.items.map(p=>`<a href="${target(p,p.id)}">№ ${p.id} · ${esc(p.title)} ↗
          <small>${esc(p.baseline.changes[0]?.name||p.baseline.configuration.gaps[0]||p.recipient)} · ${p.baseline.changes.length?'Затронуто '+p.baseline.changes.length:'Источников '+p.baseline.configuration.sources.length}</small></a>`).join('')}</details>`).join('')}`:''}
      ${riskMaps(risks,target)}
      ${risks.length?`<details class="rc-again" open><summary>Оценено мер<b>${risks.filter(x=>x.r.evaluation).length} / ${risks.length}</b></summary>
        ${risks.map(({p,r})=>`<a href="${target(p,p.id)}">№ ${p.id} · ${esc(r.title)} ↗
          <small>${riskState[r.state]}${r.overdue?' · <strong>Просрочено</strong>':''} · ${esc(r.control?.owner||r.owner)} · ${r.due?day(r.due):'Без срока'}</small>
          <small>${r.watch?.value?esc(r.watch.value+' '+r.watch.unit+' · порог '+r.watch.threshold):esc(r.evaluation?.observed||r.control?.reason||r.response)}</small></a>`).join('')}</details>`:''}
      ${retries.length?`<details class="rc-again" open><summary>Контроль повтора<b>${retries.length}</b></summary>
        ${retries.map(p=>`<a href="${target(p,p.id)}">№ ${p.id} · ${esc(p.recipient)} ↗<small>${states[p.delivery.status]} · Отправок ${p.delivery.attempts}</small></a>`).join('')}</details>`:''}
    </section>`:''
    const tracking=copies.length||alignments.length||complete.length||letters.length||marks.length?`<section class="rc-delivery rc-tracking"><header><h2>Контроль редакций</h2><a href="#cde">СОД ↗</a></header>
      ${verified.length?`<details class="rc-again" open><summary>ZIP сверены с Outlook<b>${verified.length}</b></summary>
      ${verified.map(p=>`<a href="${target(p,p.id)}">№ ${p.id} · ${esc(p.recipient)} ↗<small>${p.receipt?.reply?'Ответ Outlook · Вх. № '+esc(p.receipt.incoming):p.receipt?'Получено':'Ждём квитанцию'}</small><small>${mailStatus(p)}</small></a>`).join('')}</details>`:''}
      ${marks.length?`<details class="rc-again" open><summary>Паспорта реперов<b>${marks.length}</b></summary>
        ${marks.map(m=>`<a href="/?${esc(new URLSearchParams({project,store:m.source_id,benchmarks:1}).toString())}#cde">${esc(m.name)} · ${m.height_m.toLocaleString('ru-RU')} м ↗<small>${esc(m.datum)} · класс ${esc(m.accuracy)} · ${m.state==='expired'?'Истёк':'До'} ${m.until}</small></a>`).join('')}</details>`:''}
      ${letters.length?`<details class="rc-again"><summary>Сопроводительные письма<b>${letters.filter(p=>p.letters?.[0]?.dispatch).length} / ${letters.length}</b></summary>
      <small>Подтверждена отправка последнего письма к комплекту</small>
      ${letters.map(p=>{const l=p.letters?.[0];return `<a href="${target(p,p.id)}">№ ${p.id} · ${esc(p.recipient)} ↗<small>${l?'Исх. № '+esc(l.number)+' · '+(l.dispatch?'Отправлено':'Ждём подтверждения'):'Письмо не зарегистрировано'}</small></a>`}).join('')}</details>`:''}
      ${complete.length?`<details class="rc-again" open><summary>Полный перевыпуск<b>${complete.length}</b></summary>
       ${complete.map(p=>`<a href="${target(p,p.id)}">${esc(p.series)} · № ${p.id} ↗<small>${esc(p.recipient)} · ${p.state!=='published'?'Готовится':!p.receipt?'Ждём получения':'Отозвано '+p.copies.filter(c=>c.recall).length+' из '+p.copies.length}</small></a>`).join('')}</details>`:''}
      ${catalogs.length?`<details class="rc-again" open><summary>Допуски XY и высот<b>${catalogs.length}</b></summary>
        ${catalogs.map(s=>{
          const n=Object.values(s.counts).reduce((a,b)=>a+b,0)
          const metric=(title,c)=>{
            const missing=n-(c.within||0)-(c.exceeded||0)
            return `<div class="rc-survey-bar">${[[c.within,'#159683'],[c.exceeded,'#d56849'],[missing,'#9dabc0']].filter(([v])=>v).map(([v,t])=>`<i style="flex:${v};background:${t}"></i>`).join('')}</div>
              <small>${title} · в допуске ${c.within||0} · превышений ${c.exceeded||0} · без оценки ${missing}</small>`
          }
          const url=new URLSearchParams({project_id:project,source_id:s.source_id,previous:s.previous,version:s.version,survey:s.id})
          return `<a href="/api/structure/cde/alignment?${esc(url.toString())}" target="_blank" rel="noopener">${esc(s.filename)} ↗
            ${s.outdated?`<small>Перепроверить · ${esc(s.outdated)}</small>`:metric('XY',s.counts)+(s.vertical?.outdated?`<strong>Перепроверить ΔH · ${esc(s.vertical.outdated)}</strong>`:s.vertical?metric('ΔH',s.vertical.counts):'')}
            ${s.nested?`<small>Точек во вставках · ${s.nested}${s.array_points?' · в массивах '+s.array_points:''}</small>`:''}
            ${!s.outdated&&s.pending?`<strong>Без согласования · ${s.pending}</strong>`:''}</a>
            ${s.recheck?`<a href="/api/structure/cde/alignment?${esc(url.toString())}&amp;recheck=1" target="_blank" rel="noopener">Сравнить ΔH · № ${s.recheck.previous} → № ${s.id} ↗<small>Новых превышений ${s.recheck.counts.new||0} · Вернулись в допуск ${s.recheck.counts.resolved||0} · Без пары ${s.recheck.counts.unpaired||0}</small>${s.recheck.pair_counts?.open?`<strong>Сопоставить опоры · ${s.recheck.pair_counts.open}</strong>`:''}${s.recheck.conflicts?`<small>Конкурирующих вариантов · ${s.recheck.conflicts}</small>`:''}${s.recheck.pair_counts?.accept?`<small>Пар подтверждено · ${s.recheck.pair_counts.accept}</small>`:''}</a>`:''}`
        }).join('')}</details>`:''}
      ${copies.length?`<div class="rc-copies">
        <div class="rc-wheel" style="--notified:${100*stages[0].rows.length/copies.length}%;--recalled:${100*(1-stages[2].rows.length/copies.length)}%"><b>${copies.length}</b></div>
        <div><strong>Прежние копии</strong>${stages.map(s=>`<span style="--key:${s.color}">${s.title}<b>${s.rows.length}</b></span>`).join('')}</div></div>
        ${stages.map(s=>s.rows.length?`<details class="rc-again" ${s===stages[0]?'open':''}><summary>${s.title}<b>${s.rows.length}</b></summary>
          ${s.rows.map(({p,c})=>`<a href="${target(p,p.id)}">${esc(c.recipient)} ↗<small>${esc(c.code)} · № ${c.previous} → № ${p.id}</small></a>`).join('')}</details>`:'').join('')}`:''}
      ${alignments.filter(r=>r.grid_counts).map(r=>`<details class="rc-again" open><summary>Изменения массивов<b>${r.grid_counts.groups}</b></summary>
        <a href="/api/structure/cde/alignment?${esc(new URLSearchParams({project_id:project,source_id:r.source_id,version:r.version,previous:r.previous,grids:1}).toString())}" target="_blank" rel="noopener">${esc(r.sources[1].path)} ↗<small>${r.outdated?'Архив · '+esc(r.outdated):`Добавлено ${r.grid_counts.added||0} · Удалено ${r.grid_counts.removed||0} · Локальных сдвигов ${r.grid_counts.moved||0}`}</small></a></details>`).join('')}
      ${alignments.length?`<details class="rc-again" open><summary>Привязки XY<b>${alignments.length}</b></summary>
        ${checks.length?`<strong>Перепроверить · ${checks.length}</strong>`:''}
        ${alignments.map(r=>`<a href="/api/structure/cde/alignment?${esc(new URLSearchParams({project_id:project,source_id:r.source_id,version:r.version,previous:r.previous}).toString())}" target="_blank" rel="noopener">${esc(r.sources[1].path)} ↗
          <small>№ ${r.previous} → № ${r.version} · ${esc(r.outdated||(r.result.errorC===null?'Без точки C':'Контроль C · '+r.result.errorC.toLocaleString('ru-RU',{maximumFractionDigits:5})+' мм'))}</small>
          ${r.refs?.length?`<small>Xref · подключено ${r.refs.filter(x=>x.source).length} из ${r.refs.length} · своих точек ${r.refs.reduce((n,x)=>n+(x.direct||0),0)}</small>${r.refs.some(x=>x.unit_warning)?'<strong>Проверить единицы Xref</strong>':''}`:''}
          ${r.tilted?`<small>Наклонных вставок · ${r.tilted}</small>`:''}</a>
          <a target="_blank" rel="noopener" href="/api/structure/cde/points?${esc(new URLSearchParams({project_id:project,source_id:r.source_id,version:r.version,previous:r.previous}).toString())}">Карта точек XYZ · № ${r.version} ↗</a>`).join('')}</details>`:''}
      </section>`:''
    const packagesView=sets.length?`<section class="rc-delivery"><header><h2>Комплекты · ${sets.length}</h2><a href="/?${esc(new URLSearchParams({project,package:sets[0].id,store:sets[0].source_id}).toString())}#cde">Описи ↗</a></header>
      ${[['Проверить','overdue'],['В работе','upcoming'],['Ждём получения','open'],['Получены','delivered']].map(([label,tone],idx)=>{
        const batch=sets.filter(p=>(p.receipt?3:p.review?.receipt_overdue?0:p.state==='published'?2:p.stale||p.missing||['conflict','uncertain','sending'].includes(p.state)?0:1)===idx)
        if(!batch.length)return ''
        return `<details data-tone="${tone}" ${idx===0?'open':''}><summary>${label}<span><i style="width:${100*batch.length/sets.length}%"></i></span><b>${batch.length}</b></summary>
          ${batch.map(p=>{
            const query=new URLSearchParams({project,store:p.source_id,package:p.id})
            return `<a href="/?${esc(query.toString())}#cde">${esc(p.title)} ↗<small>${esc(p.recipient)} · Файлов ${p.files}${p.stale?' · Заменено '+p.stale:''}</small>
              ${p.review?.receipt_overdue?`<small>Получение просрочено · ${esc(p.review.receipt_due)}</small>`:''}
              ${p.lines.filter(l=>l.status==='missing').map(l=>`<small>Не хватает · ${esc(l.code)} · ${esc(l.name)}</small>`).join('')}</a>`
          }).join('')}</details>`
      }).join('')}
      ${follow.length?`<details class="rc-again" open><summary>Повторная выдача<b>${follow.length}</b></summary>
        ${follow.map(({p,l})=>{
          const s=l.successor
          const label=({accepted:'Принято',returned:'Новый возврат',pending:'Ждём ответ'})[s.decision]||
            (s.state==='shared'?'К выдаче':'Проверить запись')
          return `<a href="${target(p,s.package)}"><b>${esc(s.code)} ↗</b> · ${esc(l.name)}
            <small>№ ${p.id}　→　№ ${s.package}　·　${label}</small></a>`
        }).join('')}</details>`:''}
      ${amendments.length?`<details class="rc-again"><summary>Исправления решений<b>${amendments.length}</b></summary>
        ${amendments.map(({p,e})=>`<a href="${target(p,p.id)}">${esc(e.items[0].code)} · ${esc(e.correction.reason)} ↗<small>${esc(e.evidence)}</small></a>`).join('')}</details>`:''}
      ${docs.length?`<div class="rc-review"><h3>Приёмка документов · ${docs.length}</h3>
        <div>${progress.map(g=>`<i style="flex:${g.count};background:${g.color}"></i>`).join('')}</div>
        ${progress.map(g=>`<span style="--key:${g.color}">${g.title} <b>${g.count}</b></span>`).join(' ')}</div>
        ${flagged.length?`<details data-tone="overdue"><summary>Возвраты и просрочки<b>${flagged.length}</b></summary>
          ${flagged.map(({p,l})=>`<a href="/?${esc(new URLSearchParams({project,package:p.id,store:p.source_id}).toString())}#cde">${esc(l.code)} · ${esc(l.name)} ↗<small>№ ${p.id} · ${esc(p.title)} · ${esc(l.review.reason||'Срок истёк '+p.review.due)}</small></a>`).join('')}</details>`:''}`:''}</section>`:''
    return continuity+controls+packagesView+tracking+`<section class="rc-delivery"><header><h2>Выдача из СОД</h2><a href="#cde">Файлы ↗</a></header>
      ${rows.length?groups.map(([label,keys,tone])=>{
        const batch=rows.filter(i=>keys.includes(i.superseded?'superseded':i.state))
        if(!batch.length)return ''
        return `<details data-tone="${tone}"><summary>${label}<span><i style="width:${100*batch.length/rows.length}%"></i></span><b>${batch.length}</b></summary>
          ${batch.map(i=>{
            const query=new URLSearchParams({project,store:i.source_id,issue:i.id})
            const source=cde.sources.find(s=>s.id===i.source_id)
            return `<a href="/?${esc(query.toString())}#cde">${esc(i.destination)} ↗
              <small>${esc(source.name)} · ${esc(i.recipient||'Получатель не задан')} · ${day((i.published_at||i.created_at).slice(0,10))}</small></a>`
          }).join('')}</details>`
      }).join(''):'<p>Здесь появятся рабочие и опубликованные редакции.</p>'}
      </section>`
  }
  let filter='all',date='',week=0,highlight=Number(new URL(location.href).searchParams.get('request'))
  const status={prepared:'Нет подтверждения',delivered:'Передан',today:'Сегодня',upcoming:'По графику',overdue:'Просрочено',open:'Ждёт решения',resolved:'Есть протокол'}
  const labels={scope:'Изменился состав планов',basis:'Изменились условия',missing:'Нет наблюдения',pending:'Ждём выпуск'}
  const reportLink=id=>`<a href="${esc(target(project,id))}">Выпуск № ${id} ↗</a>`
  let tasks=[]
  async function reload(){
    data=await request(url(project))
    filter='all';date='';highlight=0
    draw()
  }
  function draw(){
    const today=data.today
    const schedules=new Map(data.schedules.map(s=>[s.id,s]))
    tasks=[...data.calendar.map(c=>({...c,rule:schedules.get(c.schedule),kind:'report',title:schedules.get(c.schedule).title})),
      ...data.requests.map(r=>({...r,kind:'question',status:r.resolution?'resolved':r.due<today?'overdue':'open'}))]
      .sort((a,b)=>a.due.localeCompare(b.due))
    for(const t of tasks)t.done=['delivered','resolved'].includes(t.status)
    if(highlight)filter=tasks.some(t=>t.id===highlight&&t.done)?'done':'question'
    const open=tasks.filter(t=>!t.done)
    const overdue=open.filter(t=>t.due<today).length
    const next=open.filter(t=>t.due>=today&&t.due<=iso(today,6)).length
    const weekday=(new Date(today+'T12:00:00').getDay()+6)%7
    const first=iso(today,week*7-weekday)
    const days=Array.from({length:7},(_,i)=>iso(first,i))
    const forecast=data.forecasts.find(f=>f.status==='compared')
    host.innerHTML=`<div class="rc">
      <section class="rc-calendar"><header><div>
        <h2>${day(today,{weekday:'long',day:'numeric',month:'long'})}</h2>
        <p>${overdue?`<strong>Просрочено · ${overdue}</strong>${next?'　/　':''}`:''}${next?'На ближайшие 7 дней · '+next:overdue?'':'Нет срочных задач'}</p>
      </div><button class="rc-primary" data-new-rule>＋ Регламент</button></header>
      <div class="rc-strip"><button aria-label="Предыдущая неделя" data-step="-1">‹</button>
       ${days.map(d=>{
         const on=tasks.filter(t=>t.due===d&&!t.done)
         return `<button data-day="${d}" aria-pressed="${date===d}" class="${d===today?'today':''}" title="${day(d)} · ${on.length}">
           <span>${day(d,{weekday:'short'})}</span><b>${Number(d.slice(8))}</b>
           <span class="rc-dots">${on.slice(0,4).map(t=>`<i data-tone="${t.status}"></i>`).join('')}</span></button>`
       }).join('')}<button aria-label="Следующая неделя" data-step="1" ${week>=5?'disabled':''}>›</button></div>
      ${week?`<button data-this-week>Вернуться к текущей неделе · ${day(first)} — ${day(days[6])}</button>`:''}</section>
      <div class="rc-columns">
        <section><header><h2>На контроле</h2>${date?`<button data-clear>${day(date)} ×</button>`:''}</header>
        <nav>${[['all','Все'],['report','Выпуски'],['question','Решения'],['done','История']].map(([key,title])=>`<button data-filter="${key}" aria-pressed="${filter===key}">${title}</button>`).join('')}</nav>
        <div data-list></div></section>
        <div class="rc-right"><section><header><h2>Прогноз и факт</h2></header>
          ${forecast?comparison(forecast):'<p>Добавьте числовой прогноз при создании отчёта. Увязка сверит его с выпуском на указанную дату.</p>'}
          <details class="rc-more"><summary>Все прогнозы · ${data.forecasts.length}</summary>${data.forecasts.map(f=>`<div><b>${esc(f.metric)} · ${day(f.date)}</b>
            <small>${f.status==='compared'?`${f.expected} → ${f.actual}`:esc(labels[f.status])} · ${reportLink(f.edition)}</small>
            ${f.status==='basis'?`<small>${esc(f.assumptions||'—')} → ${esc(f.observed_assumptions||'—')}</small>`:''}</div>`).join('')}</details>
          </section>
          ${distribution()}
          <section><header><h2>Регламенты</h2></header>${data.schedules.map(s=>`<div class="rc-rule"><b>${esc(s.title)}</b>
            <small>${({weekly:'Еженедельно',fortnight:'Раз в две недели',monthly:'Ежемесячно'})[s.frequency]} · ${esc(s.recipient)}</small></div>`).join('')||'<p>Задайте получателя и первый срок выпуска.</p>'}</section></div>
      </div></div>`
    host.querySelectorAll('.rc-risk-map').forEach((box,i)=>maps[i](box))
    list()
  }
  function comparison(f){
    const max=Math.max(f.expected,f.actual,1)
    return `<div class="rc-compare"><small>${esc(f.metric)} · ${day(f.date)}</small>
      <strong>${num(f.actual)}</strong><span class="${f.delta>0?'up':''}">${f.delta===0?'По прогнозу':(f.delta>0?'+':'')+num(f.delta)+' к прогнозу'}</span>
      ${[['Прогноз',f.expected,f.edition],['Факт',f.actual,f.observed]].map(([label,n,id],i)=>`<div class="rc-bar"><a href="${esc(target(project,id))}">${label} ↗</a><span><i style="width:${100*n/max}%"></i></span><b>${num(n)}</b></div>`).join('')}</div>`
  }
  function list(){
    const visible=tasks.filter(t=>(!date||t.due===date)&&(filter==='done'?t.done:!t.done&&(filter==='all'||filter===t.kind)))
    if(filter==='done')visible.reverse()
    const show=visible.slice(0,12)
    const focus=visible.find(t=>t.id===highlight)
    if(focus&&!show.includes(focus))show.unshift(focus)
    function row(t){
      const idx=tasks.indexOf(t),issue=t.kind==='question',p=t.resolution?.protocol
      return `<details class="rc-task" ${t.id===highlight?'open':''}><summary><div class="rc-when"><b>${t.due===data.today?'Сегодня':day(t.due)}</b><small>${issue?'Решение':'Выпуск'}</small></div>
        <div><b>${esc(t.title)}</b><small>${esc(issue?t.owner:t.rule.owner)}</small></div>
        <span data-tone="${!t.done&&t.due<data.today?'overdue':t.status}">${status[t.status]}</span><i>⌄</i></summary>
        <div class="rc-basis">${issue?`${reportLink(t.edition)} · ${esc(t.source.plan)} · № ${t.source.revision}
          <p>${esc(t.source.title)} · ${esc(t.source.reason)}</p>
          <a href="${esc(jump(project,t.source.plan_id,t.source.revision,t.source.key))}">Основание ↗</a>
          ${p?`<p>${esc(t.resolution.note)} · ${esc(t.resolution.actor)}</p><a href="${esc(jump(project,p.plan_id,p.revision,null,p.id))}">${esc(p.protocol)} · ${p.outcome==='return'?'Возврат':'Переход'} ↗</a>`:`<button data-do="${idx}">Связать с протоколом</button>`}`:
          `${esc(t.rule.recipient)} · ${esc(data.plans[t.rule.plan_id]||'Все планы')}
          ${t.edition?reportLink(t.edition):''}
          ${t.delivery?`<p>Передано ${day(t.delivery.sent_on)} · ${esc(t.delivery.evidence)} · ${esc(t.delivery.actor)}</p>`:
          t.due>data.today?'':`<button data-do="${idx}">${t.edition?'Подтвердить передачу':'Указать выпуск'}</button>`}`}
        </div></details>`
    }
    $('[data-list]').innerHTML=show.map(row).join('')||'<p class="rc-empty">Здесь пока нет записей.</p>'
    if(visible.length>show.length){
      const more=document.createElement('button')
      more.textContent='Ещё · '+(visible.length-show.length)
      more.onclick=()=>{more.outerHTML=visible.filter(x=>!show.includes(x)).map(row).join('')}
      $('[data-list]').append(more)
    }
  }
  function open(t){
    if(!t)return edit(host,project,esc,{action:'schedule',heading:'Регламент отчёта',hint:'Дата среза совпадает со сроком выпуска.',
      fields:[['title','Название'],['owner','Ответственный'],['recipient','Получатель'],['plan_id','Состав',[['','Все планы'],...Object.entries(data.plans)]],
        ['frequency','Периодичность',[['weekly','Каждую неделю'],['fortnight','Раз в две недели'],['monthly','Каждый месяц']]],['first','Первый срок','date',data.today]],submit:'Добавить в календарь'},reload)
    if(t.kind==='question'){
      const options=data.protocols.filter(p=>p.plan_id===t.source.plan_id&&p.revision>=t.source.revision).map(p=>[p.id,p.protocol+' · версия '+p.revision])
      return edit(host,project,esc,{action:'resolve',heading:'Связать с протоколом',hint:options.length?t.title:'Сначала зарегистрируйте протокол в плане «'+t.source.plan+'».',
        fields:[['decision','Протокол',[['','Выберите протокол'],...options]],['note','Что решено']],hidden:{request:t.id},submit:'Сохранить связь'},reload)
    }
    const hidden={schedule:t.schedule,due:t.due}
    if(t.edition)return edit(host,project,esc,{action:'delivered',heading:'Передача выпуска № '+t.edition,hint:'Запись о состоявшейся передаче. Письмо не отправляется.',
      fields:[['sent_on','Дата передачи','date',data.today],['evidence','Номер письма или подтверждение']],hidden,submit:'Записать передачу'},reload)
    const options=data.editions.filter(e=>e.as_of===t.due&&e.plan_id===t.rule.plan_id&&normalize(e.recipient)===normalize(t.rule.recipient))
    if(!options.length){
      location.href='/?'+new URLSearchParams({project,bi_view:'reports',schedule:t.schedule,due:t.due})+'#bi'
      return
    }
    edit(host,project,esc,{action:'attach',heading:'Указать выпуск',hint:t.title+' · '+day(t.due),
      fields:[['edition','Выпуск',options.map(e=>[e.edition,'№ '+e.edition+' · '+e.title])]],hidden,submit:'Связать с выпуском'},reload)
  }
  host.onclick=e=>{
    const b=e.target.closest('button')
    if(!b||b.closest('dialog'))return
    const d=b.dataset
    if('newRule' in d)return open()
    if('do' in d)return open(tasks[d.do])
    highlight=0
    if('filter' in d){filter=d.filter;date=''}
    else if('day' in d){date=date===d.day?'':d.day;filter='all'}
    else if('step' in d){week+=+d.step;date=''}
    else if('thisWeek' in d){week=0;date=''}
    else if('clear' in d)date=''
    else return
    draw()
  }
  draw()
  if(highlight)$('.rc-task[open]')?.scrollIntoView({block:'center'})
}
function normalize(value){return value.trim().toLocaleLowerCase('ru')}
