const states={frozen:'На утверждении',approved:'Состав утверждён',incomplete:'Есть пробелы',changed:'Перепроверить',verified:'Влияние проверено',revise:'К перевыпуску'}
const actions={watch:'Назначить наблюдение',observe:'Внести измерение',approve:'Утвердить состав',verify:'Зафиксировать проверку',revise:'Назначить перевыпуск',monitor:'Назначить меру',mitigated:'Подтвердить выполнение',evaluate:'Оценить результат'}
const effects={effective:'Эффективна',partial:'Частично эффективна',ineffective:'Неэффективна'}
const riskStates={watch:'Наблюдение',breach:'Порог нарушен',open:'Нужна мера',assigned:'На контроле',evaluate:'Оценить результат',accepted:'Риск принят',rework:'Нужна новая мера',stale:'Проверить заново'}
const levels=['low','medium','high']
const level=k=>({low:'низкая',medium:'средняя',high:'высокая'}[k]||'нет оценки')
const day=d=>new Date(d.length===10?d+'T12:00':d).toLocaleDateString('ru-RU')

function matrix(r,esc){
  const pos=(x,y)=>(2-levels.indexOf(y))*3+levels.indexOf(x)
  const from=pos(r.impact,r.likelihood),to=pos(r.residual_impact,r.residual_likelihood)
  const actual=r.evaluation?pos(r.evaluation.impact,r.evaluation.likelihood):-1
  const label=(x,y)=>esc((r.labels?.['chance_'+y]||level(y))+' / '+(r.labels?.['effect_'+x]||level(x)))
  return `<div class="cfg-matrix" aria-hidden="true">${Array.from({length:9},(_,i)=>
    `<i class="${from===i?'initial':''} ${to===i?'residual':''} ${actual===i?'actual':''}"></i>`).join('')}</div>
    <div><small>Вероятность / последствия</small>
    <span>Исходно · ${label(r.impact,r.likelihood)}</span>
    <span>Прогноз · ${label(r.residual_impact,r.residual_likelihood)}</span>
    ${r.evaluation?`<span>Факт · ${label(r.evaluation.impact,r.evaluation.likelihood)}</span>`:''}</div>`
}

export function configuration({project,source,esc,publisher,post,form,link}){
  function view(p){
    const b=p.baseline,d=p.delta
    const diff=d?`<div class="pack-origin">${link(d.parent)} · ${d.lines.length?'Изменено позиций · '+d.lines.length:'Состав позиций сохранён'}
      ${d.lines.map(l=>`<small>${esc(l.code)} · ${({added:'Добавлена',removed:'Исключена',changed:'Изменена'})[l.state]} · ${l.before||'—'} → ${l.after||'—'}</small>`).join('')}</div>`:''
    if(!b)return diff
    const c=b.configuration,plan=c.plan
    const writable=publisher&&!p.annulled&&['shared','published'].includes(p.state)
    const button=(a,i)=>writable?`<button data-command="base-${a}${i==null?'':'-'+i}" data-pack="${p.id}">${actions[a]}</button>`:''
    const planLink=(item='')=>'/?'+esc(new URLSearchParams({project,lc_plan:plan.plan_id,lc_version:plan.revision,lc_item:item}).toString())+'#lifecycle'
    const align=x=>'/api/structure/cde/alignment?'+esc(new URLSearchParams({project_id:project,source_id:source.id,version:x.version,previous:x.previous}).toString())
    const counts=[['Позиции',c.lines.length],['Источники',c.sources.length],['Проверки',c.bindings.length+c.checks.length+(plan?1:0)],
      ['Решения',(plan?.decisions.length||0)+c.checks.reduce((n,x)=>n+x.decisions.length+x.pairs.length,0)]]
    const open=['changed','revise','incomplete'].includes(b.status)||b.risks.some(r=>r.overdue||['evaluate','rework','stale','breach'].includes(r.state))
    return diff+`<details class="cfg-box ${open?'attention':''}" ${open?'open':''}>
      <summary>Базовая конфигурация <b>${states[b.status]}</b></summary>
      <div class="cfg-flow">${counts.map(([k,n])=>`<div><strong>${n}</strong>${k}</div>`).join('')}</div>
      ${plan?`<a href="${planLink()}">${esc(plan.name)} · № ${plan.revision} ↗</a> · ${esc(plan.stage)} · ${plan.point==='TPKR'?'ТПКР':'ТПР'}
        ${plan.cycle?`<small>${esc(plan.cycle.phase)} → ${esc(plan.cycle.object_stage)} · ${esc(plan.cycle.model_cycle)}</small>`:''}`:''}
      ${c.gaps.map(g=>`<p>${esc(g)}</p>`).join('')}
      ${b.changes.length?`<section class="cfg-impact"><b>Влияние изменений · ${b.changes.length}</b>
        ${b.changes.map(x=>`<div>${x.previous?`<a target="_blank" rel="noopener" href="${align(x)}">${esc(x.name)} ↗</a>`:esc(x.name)}
        <small>${esc(x.reason)}${x.decisions?' · Решений '+x.decisions:''}${x.lines?.length?' · Строки Xref '+x.lines.join(', '):''}</small></div>`).join('')}</section>`:''}
      <details><summary>Состав и основания · ${day(b.created_at)}</summary>
        <small>${esc(b.actor)} · ${esc(b.reason)}<br>SHA-256 · ${esc(b.baseline)}</small>
        ${Object.entries(c.references||{}).map(([code,v])=>`<small>Ссылка · ${esc(code)} → редакция № ${v}</small>`).join('')}
        ${c.sources.map(s=>`<small>№ ${s.version} · ${esc(s.path)} · ${s.in_package?'В ZIP':'Зависимость'}${s.dataset?' · Снимок '+esc(s.dataset):''}</small>`).join('')}
        ${c.bindings.map(x=>`<a target="_blank" rel="noopener" href="${align(x)}">Привязка № ${x.id} · ${esc(x.basis)} ↗</a>`).join('')}
        ${c.checks.map(x=>`<small>${esc(x.file)} · Привязка № ${x.registration} · Не разобрано ${x.pending}</small>`).join('')}
        ${(plan?.decisions||[]).map(x=>`<small>Протокол · ${esc(x.protocol)}</small>`).join('')}
        ${b.events.map(e=>`<p>${day(e.at)} · ${esc(e.actor)} · ${actions[e.action]}${e.risk?' · '+esc(b.risks.find(r=>r.id===e.risk)?.title):''}
          <small>${esc(e.reason)}${e.action==='observe'?' · '+esc(e.value)+' '+esc(e.unit):''}${e.action==='evaluate'?` · ${esc(e.observed)} · ${effects[e.effect]} · ${level(e.likelihood)} / ${level(e.impact)} · ${e.acceptable?'Риск принят':'Нужна новая мера'}`:''}${e.owner?' · '+esc(e.owner)+' до '+day(e.due):''}</small></p>`).join('')}</details>
      <div class="cde-actions">${b.status==='frozen'?button('approve'):b.status==='changed'?button('verify')+button('revise'):''}</div>
      ${b.risks.map((r,i)=>`<div class="cfg-risk">
        <a href="${planLink(r.id)}">${esc(r.title)} ↗</a> · ${riskStates[r.state]}${r.overdue?' · Срок прошёл':''}
        <small>${esc(r.event)} → ${esc(r.consequence)}</small>
        <div class="cfg-level">${matrix(r,esc)}</div>
        ${esc(b.events.find(e=>e.risk===r.id&&e.action==='monitor')?.reason||r.response)}
        ${r.evaluation?`<div class="cfg-verdict"><b>${effects[r.evaluation.effect]}</b> · ${esc(r.evaluation.observed)}<small>${esc(r.evaluation.reason)}</small></div>`:''}<small>${esc(r.control?.owner||r.owner)}${r.due?' · до '+day(r.due):''} · ${esc(r.indicator)}</small>
        ${r.watch?`<p>${r.watch.limit==='max'?'Не выше':'Не ниже'} ${esc(r.watch.threshold)} ${esc(r.watch.unit)} · ${r.state==='breach'?'Назначьте новую меру':'Следующее измерение '+day(r.watch.due)}</p>
          ${r.readings.map(v=>`<small>${day(v.at)} · ${esc(v.value)} ${esc(v.unit)} · ${v.breach?'За границей':'В пределах'} · ${esc(v.reason)}</small>`).join('')}`:''}
        <div class="cde-actions">${r.state==='assigned'?button('mitigated',i):''}${r.state==='evaluate'?button('evaluate',i):r.state==='accepted'?button('watch',i):r.state==='watch'?button('observe',i):button('monitor',i)}</div>
      </div>`).join('')}</details>`
  }
  function command(p,cmd){
    const [,action,i]=cmd.split('-'),b=p.baseline,r=b.risks[i]
    const grade=(k,name)=>`<select required name="${name}"><option value="">Выберите</option>${levels.map(v=>`<option value="${v}">${esc(r.labels?.[k+'_'+v]||level(v))}</option>`).join('')}</select>`
    form(actions[action],`<p>№ ${p.id} · ${esc(p.title)}${r?' · '+esc(r.title):''}</p>
      ${['watch','observe'].includes(action)?`<p>${esc(r.indicator)}</p>
        ${action==='watch'?`<label>Единица<input required name="unit" maxlength="40"></label>
          <div class="pack-fields"><label>Граница<select name="limit"><option value="max">Не выше</option><option value="min">Не ниже</option></select></label>
          <label>Порог<input required inputmode="decimal" name="threshold"></label></div>`:
          `<label>Измерение · ${esc(r.watch.unit)}<input name="value" required inputmode="decimal"></label>`}
        <label>Следующее измерение<input required name="due" type="date"></label>`:''}
      ${action==='evaluate'?`<p>${esc(r.indicator)} · ${esc(r.control.reason)}</p>
        <label>Фактический показатель<input name="observed" maxlength="500" required></label>
        <label>Эффективность меры<select name="effect" required><option value="">Выберите</option>${Object.entries(effects).map(([v,n])=>`<option value="${v}">${n}</option>`).join('')}</select></label>
        <div class="pack-fields"><label>Вероятность${grade('chance','likelihood')}</label><label>Последствия${grade('effect','impact')}</label></div>
        <label>Остаточный риск<select name="acceptable" required><option value="">Решение</option><option value="yes">Приемлем</option><option value="no">Нужна новая мера</option></select></label>`:''}
      ${action==='monitor'?`<label>Ответственный<input name="owner" required maxlength="160" value="${esc(r.control?.owner||r.owner||'')}"></label>
        <label>Срок<input name="due" type="date" required value="${esc(r.due||'')}"></label>`:''}
      <label>${action==='monitor'?'Мероприятие':'Основание и подтверждающий документ'}<input name="reason" required maxlength="500" value="${action==='monitor'?esc(r.response):''}"></label>
      <p>Запись сохранится в истории комплекта. Состав ZIP и протоколы этапа сохранятся без изменений.</p>`,actions[action],
      values=>post({action:'baseline',source_id:source.id,fields:{package:p.id,action,risk:r?.id,expected:b.expected,stamp:b.current,...(['watch','observe'].includes(action)?{due:values.due,reason:values.reason,measurement:values}:action==='evaluate'?{reason:values.reason,evaluation:{...values,acceptable:values.acceptable==='yes'}}:values)}}))
  }
  return {view,command}
}
