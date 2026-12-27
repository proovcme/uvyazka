const states={retired:'Закрыто после пересмотра',replaced:'Перенесено',sent:'Ждёт приёмки',accepted:'В работе',completed:'Выполнено',returned:'Возвращено',stale:'Проверить основание'}
const labels={replace:'Перенести',retired:'Закрыть с основанием',sent:'Передать обязательство',accepted:'Принять',returned:'Вернуть',completed:'Подтвердить выполнение'}
const date=s=>new Date(s).toLocaleDateString('ru-RU',{timeZone:'UTC'})
export function handovers({data,project,esc,button,planId,dialog,post,load,notice}){
  const {history,targets,choices}=data.handover
  const canSend=!data.historical&&choices.length
  const planLink=(id,name,rev)=>`<a href="/?${esc(new URLSearchParams({project,lc_plan:id,lc_version:rev}).toString())}#lifecycle">${esc(name)}${rev?' · № '+rev:''} ↗</a>`
  const act=(action,i)=>button('handover',labels[action],`data-key="${action}" data-index="${i}"`)
  const html=!history.length&&!canSend?'':`<details class="lc-transfer" ${history.length?'open':''}>
    <summary>Передача обязательств · ${history.filter(t=>t.status==='completed').length} из ${history.length} выполнено</summary>
    ${history.map((t,i)=>{
      const incoming=t.target===planId&&!data.historical
      const step=['sent','accepted','completed'].indexOf(t.status)
      return `<article id="handover-${t.id}">
       <div><small>${planLink(t.source,t.source_name,t.revision)} → ${planLink(t.target,t.target_name,t.target_revision)}</small>
        <h3>№ ${t.id} · ${esc(t.title)}</h3>
        ${t.previous?`<small>Из № ${t.previous} · ${esc(t.previous_protocol)}</small>`:''}
        ${t.events.at(-1).successor?`<small>Перенесено в № ${t.events.at(-1).successor} · ${esc(t.events.at(-1).protocol)}</small>`:''}
        <span>${esc(t.owner)} · до ${date(t.due)} · <a href="/?${esc(new URLSearchParams({project,lc_plan:t.source,lc_version:t.revision,lc_control:1,lc_protocol:t.decision}).toString())}#lifecycle">${esc(t.protocol)} ↗</a></span>
        <details><summary>История · ${t.events.length}</summary>${t.events.map(e=>`<p>${date(e.at)} · ${esc(e.actor)} · ${states[e.action]}<br>${esc(e.reason)}</p>`).join('')}</details></div>
        <div><b>${states[t.status]}${t.overdue?' · Срок прошёл':''}</b>
         <div class="lc-stages">${['Передано','Принято','Выполнено'].map((v,n)=>`<span class="${n<=step?'passed':''}">${v}</span>`).join('')}</div>
         ${!data.historical&&t.source===planId&&t.status==='stale'?act('retired',i)+(canSend?act('replace',i):'<small>Для переноса нужны протокол и связанный следующий план текущей версии.</small>'):''}
         ${incoming&&t.status==='sent'?act('accepted',i)+act('returned',i):incoming&&t.status==='accepted'?act('completed',i):''}
        </div></article>`
    }).join('')}
    ${canSend?act('sent',0):''}</details>`
  function open(action,index){
    const t=history[index],send=action==='sent'||action==='replace'
    const box=dialog()
    box.innerHTML=`<form><h2>${labels[action]}</h2>${action==='replace'?`<p>Из № ${t.id} · ${esc(t.protocol)} · ${esc(t.title)}</p>`:''}${send?`
      <label>Основание и обязательство<select name="choice">${choices.map((c,i)=>`<option value="${i}">${esc(c.protocol)} · ${esc(c.title)}</option>`).join('')}</select></label>
      <label>Следующий этап<select name="destination">${targets.map((p,i)=>`<option value="${i}">${esc(p.name)} · ${esc(p.stage)}</option>`).join('')}</select></label>
      <label>Ответственный на следующем этапе<input name="owner" required maxlength="200" value="${esc(targets[0].owner)}"></label>
      <label>Срок<input type="date" name="due" required></label>
      <small>Передача фиксирует поручение. Решение о переходе на этап оформляется отдельно.</small>`:
      `<p>${esc(t.title)} · ${esc(t.protocol)}<br>${esc(t.owner)} · до ${date(t.due)}</p>`}
      <label>${send?'Передал':action==='completed'?'Исполнил':'Представитель принимающей стороны'}<input name="actor" required maxlength="200"></label>
      <label>Основание и подтверждающий документ<input name="reason" required maxlength="500"></label>
      <div role="alert"></div><div><button class="lc-primary">${labels[action]}</button> <button type="button" data-cancel>Отмена</button></div></form>`
    const form=box.querySelector('form')
    form.querySelector('[data-cancel]').onclick=()=>box.close()
    if(send)form.elements.destination.onchange=()=>{form.elements.owner.value=targets[form.elements.destination.value].owner}
    form.onsubmit=async e=>{
      e.preventDefault()
      e.stopPropagation()
      const {choice,destination,...values}=Object.fromEntries(new FormData(form))
      const c=choices[choice],p=targets[destination]
      const ref=send?{item:c.item,decision:c.decision,target:p.plan_id,target_revision:p.revision}:{transfer:t.id,expected:t.expected}
      if(action==='replace')Object.assign(ref,{transfer:t.id,expected:t.expected})
      e.submitter.disabled=true
      try{
        await post('lifecycle-handover',{...ref,...values,revision:data.snapshot.revision,action})
        box.close()
        await load()
      }catch(err){notice(err.message)}finally{e.submitter.disabled=false}
    }
    box.showModal()
  }
  return {html,open}
}
