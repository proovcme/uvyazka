// Views of the selected plan. Only explicit document links are treated as evidence.
export const values={
  supervise:'Постановка на контроль',fulfil:'Отметка об исполнении',
  listed:'Приложение из перечня',in_text:'Одно приложение названо в тексте',bound_copy:'Сброшюровано',
  nested_total:'Суммарные листы с вложенными приложениями',no_mark:'Отметка не предусмотрена',
  acknowledge:'Подтверждение получения',investigate:'Разбор обращения',reply_draft:'Черновик ответа',
  reply_sent:'Отправка ответа',accept:'Заявитель принял решение',decline:'Заявитель отклонил решение',
  implement:'Исполнение решения',close_case:'Закрытие обращения',reopen_case:'Повторное открытие',
  segregate:'Изоляция',direct_return:'Немедленный возврат',prohibit:'Запрет передачи',custody:'Сохранная расписка',
  claim:'Претензия',sample_record:'Акт отбора',correction:'Исправление',retest:'Повторный контроль',
  restore:'Решение о возврате в остаток',supplier_return:'Возврат поставщику',cause:'Анализ причин',
  prevention:'Корректирующее действие',effectiveness:'Оценка результативности',
  use_lesson:'Применить',adapt_lesson:'Применить с изменениями',reject_lesson:'Не применять',undecided:'Нужен разбор',
  forecast:'Прогноз',design_value:'Проект',measured_value:'Факт',
  registered:'Регистрация',sent:'Отправка',received:'Получение',archived:'Передача в архив',
  standard:'Серийное',custom:'Индивидуальное',imported:'Импортное',
  full:'Сплошной',sampling:'Выборочный',conforms:'Соответствует',nonconforming:'Несоответствие',
  inconclusive:'Недостаточно данных',quality:'Документ качества',exception:'Акт при отсутствии документов',
  release:'Решение о передаче',ban:'Запрет передачи',sample:'Акт отбора пробы',
  transfer:'Перемещение',issue:'Выдача',return:'Возврат с участка',
  low:'Низкая',medium:'Средняя',high:'Высокая'
}
const status={pending:'Ожидает проверки',waiting:'Ждёт решения',rejected:'Несоответствие',
  banned:'Запрет передачи',review:'Перепроверить основания',recorded:'Решение записано'}
const comparison={inside:'В пределах',outside:'За границами',units:'Несопоставимо',missing:'Нет значения'}

export function projectView(panel,tab,{snap,report,data,esc,labels,table,pick,button,blank,get,notice,sourceText}){
  const rows=snap.rows,s=report?.supply,q=report?.quality
  const links=ids=>ids.map(pick).join(' · ')||'—'
  const amount=(value,unit)=>value==null?'—':esc(value+' '+unit)
  const note=id=>report.issues.filter(i=>i.id===id).map(i=>`<div class="lc-attention">${esc(i.message)}</div>`).join('')
  const group=(title,body)=>`<div class="lc-pad lc-block"><h3>${esc(title)}</h3>${body}</div>`
  const record=(key,kind,name)=>data.historical?'':button('add-kind',name,`data-key="${kind}" data-context="${esc(key)}"`)
  const title=id=>pick(id)+(report.stale[id]?' · Перепроверить':'')
  function purchases(){
    const specs=Object.entries(s.specs).map(([id,line])=>{
      const r=rows[id],qty=v=>amount(v,r.unit)
      return `<tr><td>${title(id)}<br>${esc([r.spec_no,r.section,r.position,r.model].filter(Boolean).join(' · '))}${note(id)}</td>
        <td>${qty(r.quantity)}</td><td>${qty(line.ordered)}</td><td>${qty(line.received)}</td><td>${qty('retained' in line?line.retained:line.received)}</td><td>${qty('remaining_after_returns' in line?line.remaining_after_returns:line.received_remaining)}</td></tr>`
    })
    let body=table(['Спецификация','Потребность','В лотах','Поступило','За вычетом возвратов поставщику','До потребности'],specs)
    for(const lot of s.lots){
      body+=`<h3>Лот ${esc(lot.number)}</h3>`+table(['Позиция','Договор','Количество','Поставка до','Партии','Осталось получить'],
        lot.items.map(id=>{
          const p=s.purchases[id],r=rows[id]
          return `<tr><td>${title(id)}<br>${pick(p.spec)}${note(id)}</td><td>${links(p.contracts)}</td><td>${amount(r.quantity,r.unit)}</td>
            <td>${esc(r.due_on||'—')}</td><td>${links(p.deliveries)}</td><td>${amount('remaining_after_returns' in p?p.remaining_after_returns:p.received_remaining,r.unit)}</td></tr>`
        }))
    }
    const programs=Object.entries(s.programs).map(([id,spec])=>{
      const r=rows[id]
      return `<tr><td>${title(id)} · ${pick(spec)}${note(id)}</td>
        <td>${esc(r.norm_ref)} · ${esc(r.check_point)}<br>${esc(r.method)}</td>
        <td>${values[r.control_mode]}${r.control_mode==='sampling'?' · минимум '+esc(r.sample_count||'не указан'):''}<br>${esc(r.decision_rule)}</td>
        <td>${esc(r.reviewer||'—')}<br>${esc(r.event_on)}</td></tr>`
    })
    if(programs.length)body+='<h3>Перечни верификации</h3>'+table(['Перечень и позиция','Что и как проверять','Охват и критерий','Кто утвердил'],programs)
    const products=Object.entries(s.catalogs).map(([id,spec])=>{
      const r=rows[id]
      return `<tr><td>${title(id)} · ${esc(r.edition)}${note(id)}</td><td>${pick(spec)}</td><td>${esc([r.manufacturer,r.model,r.execution].filter(Boolean).join(' · '))}</td><td>${esc(r.condition||'—')}</td></tr>`
    })
    if(products.length)body+='<h3>Каталоги изготовителей</h3>'+table(['Выпуск','Спецификация','Изготовитель, марка и исполнение','Условия применения'],products)
    return body
  }
  function instances(batch){
    const items=Object.entries(s.serials).filter(([,v])=>v.batch===batch).flatMap(([id,serial])=>{
      const r=rows[id]
      return (serial.installations.length?serial.installations:[null]).map(k=>{
        const m=s.installations[k],row=rows[k]
        return `<tr><td>${title(id)}<br>${esc(r.manufacturer)} · № ${esc(r.serial_no)}${note(id)}
          ${m?record(id,'service_issue','Указать дефект'):''}</td>
          <td>${pick(serial.catalog)}<br>${esc([r.model,r.execution].filter(Boolean).join(' · '))}</td>${m?
          `<td>${title(k)} · ${esc(row.location)} · ${esc(row.tag)}${note(k)}<br>${esc(row.event_on)}</td>
          <td>${pick(m.issue)}<br>${pick(m.work)}</td><td>${links(m.tests)}</td>`:
          '<td colspan="3">Монтаж не зарегистрирован</td>'}</tr>`
      })
    })
    return items.length?'<h3>Экземпляры партии</h3>'+table(['Паспорт','Исполнение','Место монтажа','Выдача и работа','Испытания'],items):''
  }
  function receipt(id){
      const b=s.batches[id]
      const r=rows[id],qty=v=>amount(v,r.unit),c=rows[b.inspection]
      const destinations=b.balances?Object.entries(b.balances).map(([k,v])=>esc(k)+' · '+qty(v)).join('<br>'):'Остаток неизвестен'
      return group('Партия '+r.batch_no,`<div class="lc-row"><strong>${title(id)} · ${qty(r.quantity)}</strong>
        ${record(id,'batch_hold','+ Несоответствие')}</div>
        <p>${esc([r.supplier,r.received_on,r.location].join(' · '))} · ${pick(b.purchase)}</p>${note(id)}
        <div class="lc-path"><div><h4>Входной контроль · ${status[b.status]}</h4>${c?`${title(c.id)} · ${values[c.finding]} · ${esc(c.event_on)}<p>${esc(c.assessment)}</p>${note(c.id)}`:'Не зарегистрирован'}
        ${b.programs.map(k=>`<p>${pick(k)}${rows[k].control_mode==='sampling'?' · проб '+b.samples.length+', минимум '+esc(rows[k].sample_count||'не указан'):''}</p>`).join('')}
        ${b.documents.map(k=>`<p>${values[rows[k].purpose]} · ${title(k)} ${esc(rows[k].sample_id)}${note(k)}</p>`).join('')}</div>
        <div><h4>Остатки по записям</h4>${destinations}<p>Выдано за вычетом возвратов · ${qty(b.issued)}</p>
        ${b.cases?`<p>В изоляции · ${qty(b.isolated)}<br>Возврат поставщику · ${qty(b.sent_back)}</p>`:''}</div></div>
        ${casesFor(id)}
        ${b.movements.length?table(['Дата','Операция','Откуда или куда','Количество','Основание'],b.movements.map(k=>{
          const m=rows[k]
          return `<tr><td>${esc(m.event_on)}</td><td>${values[m.operation]}${note(k)}</td><td>${esc([m.location,m.destination].filter(Boolean).join(' → '))}</td><td>${amount(m.quantity,m.unit)}</td><td>${title(k)}</td></tr>`
        })):''}${instances(id)}`)
  }
  const caseNames={held:'Изоляция',corrected:'Нужен контроль',verified:'Нужно решение',returned:'Возврат поставщику',restored:'Возврат в остаток'}
  function casesFor(id){
    return Object.entries(s.batches[id].cases||{}).map(([key,c])=>{
      const r=rows[key]
      return `<div class="lc-case"><div class="lc-row"><h3>${title(key)} · ${amount(r.quantity,r.unit)}</h3>
        <b>${caseNames[c.state]}</b></div>
        <p>${esc([rows[id].batch_no,r.event_on,r.location,r.isolation,r.label_no&&'Ярлык '+r.label_no].filter(Boolean).join(' · '))}</p>
        ${note(key)}<ol>${c.actions.map(k=>{
          const a=rows[k]
          return `<li><time>${esc(a.event_on)}</time><div>${title(k)} · ${values[a.measure]}
          ${a.finding?' · '+values[a.finding]:''}${note(k)}
          ${a.measure==='claim'&&c.state==='returned'&&!Object.values(s.aftercare?.replacements||{}).some(v=>v.case===key)
            ?record(k,'replacement','Сверить восполнение'):''}</div></li>`
        }).join('')}</ol>${record(key,'hold_action','+ Записать действие')}</div>`
    }).join('')
  }
  function checks(){
    const controls=Object.entries(q.limits).map(([id,l])=>{
      const r=rows[id]
      const range=[r.minimum!=null?'≥ '+r.minimum:'',r.maximum!=null?'≤ '+r.maximum:''].filter(Boolean).join(' · ')
      return `<tr><td>${title(id)}<br>${pick(l.requirement)}<br>${pick(l.subject)}</td>
        <td>${esc(r.parameter)} · ${esc(r.condition)}<br>${esc(range+' '+r.unit)}${note(id)}
        ${l.conflicts.length?'Противоречит · '+links(l.conflicts):''}</td><td>${esc(r.method||'—')}<br>${esc(r.proof_type||'—')}</td>
        <td>${l.readings.map(t=>`${title(t.id)} · ${amount(rows[t.id].measured,rows[t.id].unit)}
        ${t.value!=null&&rows[t.id].unit!==r.unit?' → '+amount(t.value,r.unit):''}<br>
        <span class="${t.state!=='inside'||t.recheck?'lc-attention':''}">${comparison[t.state]}${t.proof_mismatch?' · уточнить вид документа':''}${t.recheck?' · перепроверить':''}</span>`).join('<br>')||'Нет данных'}</td></tr>`
    })
    const rules=Object.entries(q.exchange).map(([id,test])=>{
      const r=rows[id]
      return `<tr><td>${title(id)}${note(id)}</td><td>${esc(data.schema.kinds[r.target_kind])} · ${test.count} / ${r.min_count}</td>
       <td>${Object.entries(test.missing).map(([k,fields])=>pick(k)+' · '+fields.map(f=>esc(labels[f]||f)).join(', ')).join('<br>')||'Нет пропусков в найденных записях'}</td>
       <td>${links(test.outdated)}</td></tr>`
    })
    return (controls.length?group('Границы и измерения',table(['Показатель и основания','Условия','Метод и документ','Результат'],controls)):'')+
      (rules.length?group('Состав передачи',table(['Правило','Найдено / минимум','Чего не хватает','Перепроверить'],rules)):'')
  }
  function risks(){
    return Object.entries(q.risks).map(([scale,list])=>{
      const r=rows[scale],levels=['low','medium','high']
      const body=table(['Вероятность ↓ / Последствия →',...levels.map(k=>r['effect_'+k])],
        [...levels].reverse().map(chance=>`<tr><td>${esc(r['chance_'+chance])}</td>${levels.map(effect=>{
          const result=[]
          for(const item of list){
            const row=rows[item.id]
            for(const prefix of ['','residual_']){
              if(row[prefix+'likelihood']===chance&&row[prefix+'impact']===effect)
                result.push(`<div class="lc-risk ${prefix?'lc-after':''}">${prefix?'Остаточный':'Исходный'} · ${title(item.id)}</div>`)
            }
          }
          return `<td>${result.join('')||'—'}</td>`
        }).join('')}</tr>`))
      return group('Риски вариантов · '+r.title,`<p>Шкала · ${title(scale)}${note(scale)}</p>`+body+
        list.map(item=>{
          const row=rows[item.id]
          return `<div class="lc-quote">${title(item.id)} · ${esc(row.variant)}<p>${esc(row.event)} → ${esc(row.consequence)}</p>
          <p>${esc([row.response,row.owner,row.finish].filter(Boolean).join(' · '))}</p>
          ${item.missing.length?'Заполнить · '+item.missing.map(f=>esc(labels[f]||f)).join(', '):esc(row.indicator)}
          ${note(item.id)}</div>`
        }).join(''))
    }).join('')
  }
  if(tab==='appraisal'){
    const a=report?.appraisal
    panel.innerHTML=''
    if(!a){
      panel.innerHTML+=blank('Начните с требования и записей об оборудовании в разделе «Связи». Укажите справочную позицию для каждого варианта.')
      return
    }
    const row=(...cells)=>'<tr>'+cells.map(c=>`<td>${c}</td>`).join('')+'</tr>'
    const sections=[]
    function show(name,headers,items){
      if(items.length)sections.push(group(name,table(headers,items)))
    }
    const number=v=>v==null?'—':esc(String(v).replace('.',','))
    for(const [id,test] of Object.entries(a.comparisons)){
      const results=table(['Вариант','Расход, кВт·ч/м³','Изменение','Условия сравнения'],[
        row(pick(test.base),number(a.options[test.base].kwh_per_m3),'База',esc(rows[id].scope)),
        ...test.entries.map(t=>row(pick(t.option),number(a.options[t.option].kwh_per_m3),t.change_percent==null?'—':`<strong>${number(t.change_percent)} %</strong>`,
          t.blockers.length?`<span class="lc-attention">${esc(t.blockers.join(' · '))}</span>`:'Условия сопоставимы'))
      ])
      sections.push(`<div class="lc-pad lc-block"><h3>${title(id)}</h3>${results}${note(id)}
        <p>Минус означает меньший расход энергии на кубометр. Выбор оборудования остаётся за участниками проекта.</p></div>`)
    }
    show('Расход энергии',['Вариант и основания','Период и режим','Энергия и объём','кВт·ч/м³'],Object.entries(a.options).map(([id,item])=>{
      const r=rows[id]
      return row(title(id)+' · '+esc(r.model||'—')+'<br>'+pick(item.master)+' · '+pick(item.requirement)+note(id),
        esc(r.start+' — '+r.finish)+'<br>'+esc(r.mode)+' · '+amount(r.head_m,'м')+' · '+values[r.estimate_type]+'<br>'+esc(r.assumption),
        amount(r.energy,r.energy_unit||'')+'<br>'+amount(r.output_volume,r.volume_unit||''),
        number(item.kwh_per_m3)+(item.recheck?' · перепроверить':''))
    }))
    show('Справочник оборудования',['Позиция','Марки по источникам','Выбор для сравнения'],Object.entries(a.masters).map(([id,m])=>{
      const r=rows[id]
      return row(title(id)+'<br>'+esc(r.dictionary+' · '+r.item_code)+note(id),
        (m.conflict?'<strong>Марки различаются</strong><br>':'')+Object.entries(m.models).map(([k,v])=>pick(k)+' · '+esc(v||'—')).join('<br>'),
        (m.selected?pick(m.selected)+'<br>'+esc([r.resolution,r.reviewer].filter(Boolean).join(' · ')):'—')+(m.recheck?' · перепроверить':''))
    }))
    show('Применимость опыта',['Исходные условия','Новое применение','Вывод'],Object.entries(a.uses).map(([id,item])=>{
      const r=rows[id]
      return row(pick(item.lesson)+'<br>'+esc(rows[item.lesson].context),pick(item.target)+'<br>'+esc(r.context),
        title(id)+' · '+values[r.application]+'<br>'+esc([r.assessment,r.reviewer,r.event_on].filter(Boolean).join(' · '))+note(id))
    }))
    show('История документов',['Документ','Действие','Участник','Подтверждение и предыдущее событие'],
      Object.entries(a.events).sort(([a],[b])=>rows[a].event_on.localeCompare(rows[b].event_on)).map(([id,item])=>{
        const r=rows[id]
        return row(pick(item.subject)+'<br>'+esc(r.designation+' · ред. '+r.edition),values[r.action_type]+' · '+esc(r.event_on)+'<br>'+esc(r.process),
          esc(r.agent),title(id)+'<br>'+links(item.previous)+note(id))
      }))
    panel.insertAdjacentHTML('beforeend',sections.join(''))
    return
  }
  if(tab==='quality'){
    panel.innerHTML=q?checks()+risks():blank('Задайте требование к составу данных или свяжите показатель с требованием и предметом проверки.')
    return
  }
  if(!s){
    panel.innerHTML=blank('В меню «Добавить» выберите позицию спецификации, затем свяжите её с лотом и договором.')
    return
  }
  function inbox(){
    const states={received:'Получено',review:'На рассмотрении',draft:'Черновик',answered:'Ждём ответ заявителя',
      accepted:'К исполнению',declined:'Решение отклонено',implemented:'Исполнено',closed:'Закрыто',recheck:'Перепроверить'}
    const tickets=Object.entries(s.aftercare.complaints)
    const day=value=>value.split('-').reverse().join('.')
    const related=(kind,id)=>Object.entries(s.aftercare[kind]||{}).filter(([,v])=>v.ticket===id)
    const paperwork=(id,item)=>{
      const orders=related('instructions',id),files=related('filings',id),attachments=related('attachments',id)
      const stages={controlled:'На контроле',assigned:'Поручено',done:'Исполнено',recheck:'Перепроверить'}
      return `<div class="response-records">
        ${attachments.map(([key,a])=>`<div>${title(key)}<span>${esc(rows[key].attachment_name)}</span>
          <strong class="${a.status==='match'?'':'lc-attention'}">${esc(a.label)}</strong>
          ${a.inventory?`<details class="response-inventory"><summary>Отметка и опись · ${a.inventory.some(i=>['missing','different'].includes(i.status))?'есть вопросы':a.inventory.every(i=>i.status==='na')?'не применимо':'совпадают'}</summary>
            ${a.inventory.map(i=>`<p>${esc(i.title)} · ${i.status==='na'?'не применимо':`отметка ${esc(i.declared??'—')} · опись ${esc(i.inventory??'—')} · ${({different:'расхождение',missing:'нет данных',match:'совпадает'})[i.status]}`}</p>`).join('')}</details>`:''}</div>`).join('')}
        ${orders.map(([key,v])=>`<div>${title(key)}<span>${esc(rows[key].owner||'Исполнитель не назначен')} · ${rows[key].due_on?'до '+day(rows[key].due_on):'без срока'}
          <br>${v.actions.map(title).join(' · ')}</span><strong>${stages[v.status]} ${v.completed?day(v.completed):''}</strong>
          ${v.status!=='done'?record(key,'instruction_action','Отметить действие'):''}</div>`).join('')}
        ${files.map(([key,v])=>`<div>${title(key)}<span>Дело ${esc(rows[key].file_index)} · ${esc(rows[key].file_year)}
          <br>${day(rows[key].event_on)} · ${esc(rows[key].position_title)} · ${esc(rows[key].owner||'Ответственный не указан')}</span>
          <strong>${v.current?'Направлено в дело':'Перепроверить'}</strong></div>`).join('')}
        ${item.status==='closed'?note(id):''}
        <div class="record-actions">${record(id,'attachment_check','Проверить приложение')}
          ${record(id,'instruction','Добавить резолюцию')}
          ${item.status==='closed'&&!files.some(([,v])=>v.current)?record(id,'filing','Направить в дело'):''}</div>
      </div>`
    }
    return `<div class="response-list">${tickets.map(([id,item])=>{
      const r=rows[id], last=rows[item.last]
      const sources=k=>(report.external[k]?.communications||[]).map(src=>`<details class="response-source">
        <summary>${esc(src.channel)} · ${esc(src.start||src.date||'Источник')}</summary>${sourceText(src)}</details>`).join('')
      return `<article data-ticket="${esc(id)}" data-closed="${item.status==='closed'}">
        <div class="response-heading"><div><small>${esc(r.claim_no)} · ${esc(r.applicant)} · ${day(r.event_on)}</small>
          <h3>${title(id)}</h3></div><strong data-status="${item.status}">${states[item.status]}</strong></div>
        <div class="response-info"><div><small>Запрос заявителя</small>${esc(r.request_text)}</div>
          <div><small>Ответить до</small>${day(r.due_on)}</div><div><small>Первый ответ</small>
          ${item.first_reply?day(rows[item.first_reply].event_on):'Нет подтверждения'}</div>
          <div><small>Ответственный</small>${esc(r.owner||'Не назначен')}</div></div>
        <div class="response-next"><div>${esc(last?.next_step||last?.assessment||r.basis)}</div>
          ${item.status==='recheck'?'<strong>Проверьте основания в истории</strong>':record(id,'complaint_event',item.status==='closed'?'Открыть повторно':'+ Действие')}</div>
        ${item.status==='recheck'?note(id):''}
        ${paperwork(id,item)}
        <details class="response-history" open><summary>История · ${item.events.length+1}</summary>
          <ol>${[id,...item.events].map(k=>{
            const event=rows[k]
            const draft=event.response_step==='reply_sent'&&(!event.document||!event.reviewer)
            return `<li><time>${day(event.event_on)}</time><div><b>${k===id?'Регистрация':draft?values.reply_draft:values[event.response_step]}</b>
              <div>${title(k)}${event.reviewer?' · '+esc(event.reviewer):''}</div>
              ${event.letter_no?`<small>Письмо № ${esc(event.letter_no)} от ${event.letter_on?day(event.letter_on):'—'}</small>`:''}
              ${item.references?.[k]?`<small>На № ${esc(event.reply_to_no||'—')} от ${event.reply_to_on?day(event.reply_to_on):'—'} · ${({match:'реквизиты совпали',conflict:'расхождение',unknown:'нужна проверка'})[item.references[k]]}</small>`:''}
              ${event.assessment&&event.assessment!==event.title?esc(event.assessment):''}
              ${k===id?'':note(k)}${sources(k)}</div></li>`
          }).join('')}</ol>
        </details></article>`
    }).join('')}</div>`
  }
  function claims(){
    const block=(name,items,render)=>Object.keys(items).length?`<section><h3>${name}</h3>${Object.entries(items)
      .map(([id,line])=>`<article>${render(id,rows[id],line)}</article>`).join('')}</section>`:''
    const day=value=>value?.split('-').reverse().join('.')||'Срок не задан'
    const cell=(label,content)=>`<div><small>${label}</small>${content}</div>`
    const {issues,replacements,reviews}=s.aftercare
    return `<div class="claim-list">${block('Дефекты после монтажа',issues,(id,r,line)=>
      cell(day(r.event_on),title(id)+'<br>'+title(line.serial)+' · '+title(line.batch)+note(id))+
      cell('Место и работа',line.installations.map(key=>{
        const m=s.installations[key]
        return `${esc(rows[key].location)} · ${title(key)}<br>${title(m.work)} · ${links(m.tests)}`
      }).join('<br>')||'Уточните место монтажа')+
      cell(line.recorded?'Уведомление зарегистрировано':'Проверить уведомление',line.notices.map(k=>
        esc(rows[k].recipient)+'<br>'+title(k)+note(k)).join('<br>')+record(id,'consumer_notice','Добавить уведомление')))}
      ${block('Восполнение поставки',replacements,(id,r,line)=>{
        const unit=rows[line.case].unit
        return cell('Претензия № '+esc(r.claim_no),title(id)+'<br>'+title(line.claim)+' · '+title(line.batch))+
          cell('До '+day(r.due_on)+' · сверка '+day(r.event_on),`Возврат ${amount(rows[line.case].quantity,unit)} · получено ${amount(line.received,unit)}<br>
          ${line.deliveries.map(k=>title(k)+' · '+day(rows[k].received_on)).join('<br>')}`)+
          cell('Осталось восполнить · '+amount(line.remaining,unit),esc(r.assessment||'')+note(id))
      })}
      ${block('Распределение поставки',s.aftercare.shares||{},(id,r,line)=>
        cell('Партия',title(line.batch)+' · '+amount(rows[line.batch].quantity,r.unit))+
        cell('В счёт претензии',title(line.claim)+' · '+amount(r.quantity,r.unit))+
        cell('Основание',title(id)+note(id)+(line.serials.length?'<br>'+links(line.serials):'')))}
      ${block('Повторяемость причин',reviews,(id,r,line)=>
        cell(esc(rows[line.case].cause_code)+' · '+esc(rows[line.spec].title),title(id)+'<br>'+esc(r.indicator||'Критерий не указан'))+
        cell('После меры от '+day(r.event_on),line.later.length?links(line.later):'Повторов не найдено')+
        cell('Проверка · '+day(r.due_on),line.decisions.map(k=>title(k)+' · '+esc(rows[k].assessment)).join('<br>')+note(id)))}</div>`
  }
  supplyDesk(panel,{s,rows,report,snap,esc,pick,amount,receipt,purchases,casesFor,caseNames,table,blank,get,claims,inbox})
}

function supplyDesk(panel,{s,rows,report,snap,esc,pick,amount,receipt,purchases,casesFor,caseNames,table,blank,get,claims,inbox}){
  const entries=Object.entries(s.batches)
  const positions=Object.entries(s.specs)
  const problems=new Set(report.issues.map(i=>i.id))
  const counts=entries.reduce((n,[,b])=>n+Object.keys(b.cases||{}).length,0)
  function badge(id,b){
    const cases=Object.values(b.cases||{})
    if(['banned','rejected'].includes(b.status))return ['hold',status[b.status]]
    const current=cases.find(c=>!['returned','restored'].includes(c.state))
    if(current)return ['hold',caseNames[current.state]]
    if(cases.some(c=>c.recheck))return ['warn','Проверить возврат']
    if(b.status!=='recorded')return ['warn',status[b.status]]
    if([id,b.inspection,...b.movements,...b.documents].some(k=>problems.has(k)))return ['warn','Проверить записи']
    return ['ok',status[b.status]]
  }
  entries.sort(([a,x],[b,y])=>Number(badge(a,x)[0]==='ok')-Number(badge(b,y)[0]==='ok')||
    rows[a].received_on.localeCompare(rows[b].received_on))
  const pending=entries.filter(([id,b])=>badge(id,b)[0]!=='ok')
  const isolated=entries.filter(([,b])=>Number(b.isolated)>0)
  const meta=(label,value,detail,cls='')=>`<div class="lc-metric ${cls}"><span>${label}</span><strong>${value}</strong><small>${detail}</small></div>`
  function progress(id,line){
    const net=s.aftercare&&'retained' in line
    const r=rows[id],goal=Number(r.quantity),n=net?line.retained:line.received
    const ratio=goal>0&&n!=null?Math.min(1,Number(n)/goal):null
    const steps=Number.isInteger(goal)&&goal>0&&goal<=48&&Number.isInteger(Number(n))?goal:0
    const bar=ratio==null?'':steps?Array.from({length:steps},(_,idx)=>`<i class="${idx<Number(n)?'filled':''}"></i>`).join(''):
      `<i class="filled" style="flex:${ratio}"></i><i style="flex:${1-ratio}"></i>`
    return `<div class="lc-progress"><div>${pick(id)}<small>${net?'За вычетом возвратов':'Поступило'}</small></div>
      <strong>${esc(n??'—')} <span>из ${amount(r.quantity,r.unit)}</span></strong>
      <div class="lc-gauge" aria-hidden="true">${bar}</div></div>`
  }
  const compact=positions.length===1
  const highlight=isolated.length===1?amount(isolated[0][1].isolated,rows[isolated[0][0]].unit):String(isolated.length)
  const sentBack=entries.filter(([,b])=>Number(b.sent_back)>0)
  const unknown=entries.some(([,b])=>b.cases&&b.isolated==null)
  const views=[['batches','Партии',entries.length],['issues','Несоответствия',counts],['stock','Остатки'],['lots','Закупки',s.lots.length]]
  const tickets=s.aftercare?.complaints
  const hasClaims=['issues','replacements','reviews','shares'].some(k=>Object.keys(s.aftercare?.[k]||{}).length)
  if(hasClaims)views.splice(2,0,['claims','Претензии'])
  if(tickets)views.unshift(['inbox','Обращения',Object.keys(tickets).length])
  panel.classList.add('lc-supply')
  panel.innerHTML=`<div class="lc-overview">
    ${compact?progress(...positions[0]):meta('Спецификация',positions.length,'позиций в плане')}
    ${meta('Требуют внимания',pending.length,'из '+entries.length+' партий',pending.length?'amber':'')}
    ${meta('В изоляции',unknown?'—':highlight,unknown?'уточните количество':isolated.length===1?esc(rows[isolated[0][0]].batch_no):'партий',isolated.length?'rust':'')}
    ${meta('Возврат поставщику',unknown?'—':sentBack.length===1?amount(sentBack[0][1].sent_back,rows[sentBack[0][0]].unit):sentBack.length,
      unknown?'уточните количество':sentBack.length===1?esc(rows[sentBack[0][0]].batch_no):'партий с возвратом')}
  </div>
  <div class="lc-board"><div class="lc-board-head">
    <div role="group" aria-label="Учёт поставок">${views.map(([key,label,n])=>`<button data-pane="${key}">${label}${n==null?'':`<span>${n}</span>`}</button>`).join('')}</div>
    <div data-filters></div></div><div data-deliveries></div></div>`
  const body=panel.querySelector('[data-deliveries]'),filters=panel.querySelector('[data-filters]')
  const overview=panel.querySelector('.lc-overview')
  const stockOverview=overview.innerHTML
  function responseOverview(){
    const items=Object.values(tickets)
    const count=(...states)=>items.filter(t=>states.includes(t.status)).length
    const open=items.length-count('closed')
    return meta('Открытые обращения',open,'из '+items.length+' в плане')+
      meta('Без ответа',items.filter(t=>!t.first_reply&&t.status!=='recheck').length,'нет подтверждения отправки')+
      meta('Отклонено',count('declined'),'нужно новое решение',count('declined')?'amber':'')+
      meta('Перепроверить',count('recheck'),'сведения и основания',count('recheck')?'rust':'')
  }
  const fmt=d=>d.split('-').reverse().join('.')
  function list(only=false){
    const visible=only?pending:entries
    if(!visible.length){body.innerHTML=blank(only?'Нет партий с вопросами.':'Поступления ещё не зарегистрированы.');return}
    body.innerHTML=`<div class="lc-shipment-labels"><span>Партия и лот</span><span>Поставщик</span><span>Поступление</span><span>Количество</span><span>Статус</span></div>`+
      visible.map(([id,b])=>{
        const r=rows[id], [state,label]=badge(id,b)
        const qty=amount(r.quantity,r.unit)
        return `<details class="lc-shipment"><summary>
        <span><b>${esc(r.batch_no)}</b><small>${esc(rows[b.purchase].lot_no)}</small></span>
          <span>${esc(r.supplier)}<small>${esc(r.model||'Марка не указана')}</small></span>
          <span>${fmt(r.received_on)}</span><strong>${qty}</strong>
          <span><span class="lc-state ${state}">${esc(label)}</span></span>
        </summary><div data-entry="${esc(id)}"></div></details>`
      }).join('')+'<p class="lc-caption">Раскройте партию, чтобы увидеть основания проверки, движения и монтаж.</p>'
    for(const detail of body.querySelectorAll('details'))detail.ontoggle=()=>{
      const slot=detail.querySelector('[data-entry]')
      if(detail.open&&!slot.children.length)slot.innerHTML=receipt(slot.dataset.entry)
    }
  }
  let generation=0
  async function stock(through){
    const id=++generation
    body.innerHTML=blank('Сверяем движения…')
    try{
      const selected=through?await get('structure/lifecycle-stock',{revision:snap.revision,through}):null
      if(id!==generation||!panel.isConnected)return
      body.innerHTML=table(['Партия','По местам хранения','В изоляции','Выдано','Поставщику'],entries.map(([key,b])=>{
        const r=rows[key],v=selected?selected.batches[key]:b
        if(v.arrived===false)return `<tr><td>${esc(r.batch_no)}</td><td colspan="4">Ещё не поступила</td></tr>`
        const qty=n=>amount(n,r.unit)
        const locations=v.balances?Object.entries(v.balances).map(([name,value])=>esc(name)+' · '+qty(value)).join('<br>'):'Остаток неизвестен'
        const issues=selected?v.issues.map(x=>x.message):report.issues.filter(i=>b.movements.includes(i.id)).map(i=>i.message)
        if(selected?v.stale.length:report.stale[key])issues.push('Основание изменилось')
        return `<tr><td>${pick(key)}</td><td>${locations}<div class="lc-attention">${esc(issues.join(' · '))}</div></td>
          <td>${qty(!selected&&!b.cases&&v.balances?'0':v.isolated)}</td><td>${qty(v.issued)}</td>
          <td>${qty(!selected&&!b.cases&&v.balances?'0':v.sent_back)}</td></tr>`
      }))+`<p class="lc-caption">${through?'На конец дня '+fmt(through):'По всем движениям версии'}. Спорные движения включены. Запись об остатке не разрешает выдачу.</p>`
    }catch(error){if(id===generation&&panel.isConnected)body.innerHTML=blank('Не удалось получить остатки. '+error.message)}
  }
  function show(view){
    generation++
    overview.innerHTML=view==='inbox'?responseOverview():stockOverview
    for(const button of panel.querySelectorAll('[data-pane]'))button.setAttribute('aria-pressed',String(button.dataset.pane===view))
    filters.innerHTML=''
    if(view==='inbox'){
      body.innerHTML=inbox()
      filters.innerHTML='<input type="search" aria-label="Поиск обращения" placeholder="Номер, дело или год"><label><input type="checkbox"> Только открытые</label>'
      filters.oninput=()=>{
        const terms=filters.querySelector('[type=search]').value.toLowerCase().trim().split(/\s+/)
        const opened=filters.querySelector('[type=checkbox]').checked
        for(const row of body.querySelectorAll('[data-closed]')){
          const id=row.dataset.ticket, r=rows[id]
          const text=[r.title,r.claim_no,r.letter_no,r.applicant,r.owner,r.request_text].join(' ').toLowerCase()
          const files=Object.entries(s.aftercare.filings||{}).filter(([,v])=>v.ticket===id)
          const fields=files.map(([key])=>[rows[key].file_index,rows[key].file_year].join(' ').toLowerCase())
          row.hidden=(row.dataset.closed==='true'&&opened)||!['',...fields].some(file=>terms.every(t=>text.includes(t)||file.includes(t)))
        }
        body.querySelector('.lc-empty')?.remove()
        if(!body.querySelector('[data-closed]:not([hidden])'))body.insertAdjacentHTML('beforeend',blank('Нет обращений по выбранным условиям.'))
      }
    }
    if(view!=='inbox')filters.oninput=null
    if(view==='claims')body.innerHTML=claims()
    if(view==='lots')body.innerHTML=`<div class="lc-pad">${purchases()}</div>`
    if(view==='issues')body.innerHTML=entries.map(([id])=>casesFor(id)).join('')||blank('Несоответствия не зарегистрированы.')
    if(view==='batches'){
      filters.innerHTML='<label><input type="checkbox"> Только с вопросами</label>'
      filters.querySelector('input').onchange=e=>list(e.target.checked)
      list()
    }
    if(view==='stock'){
      filters.innerHTML='<label>Остатки на дату <input type="date" aria-label="Остатки на дату"></label>'
      filters.querySelector('input').onchange=e=>stock(e.target.value)
      stock('')
    }
  }
  for(const button of panel.querySelectorAll('[data-pane]'))button.onclick=()=>show(button.dataset.pane)
  show(tickets?'inbox':hasClaims?'claims':entries.length?'batches':'lots')
}
