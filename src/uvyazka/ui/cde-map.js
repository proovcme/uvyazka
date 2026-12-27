const left={
  same:['Без изменений','#56cfff'],replaced:['Замена файла','#b69bff'],edited:['Правка описи','#ec95ed'],
  added:['Добавлено','#61efcf'],incomplete:['Без файла','#f9b269'],removed:['Исключено','#97a9c5']
}
const right={
  accepted:['Принято','#51e4b7'],returned:['Возврат','#ff807d'],pending:['Ждём ответ','#ffce72'],
  outside:['Вне приёмки','#97a9c5']
}
const labels={...left,...right}
const fields={code:'обозначение',kind:'вид',path:'путь',name:'название',version:'редакция',sha256:'содержимое'}
const verdict=row=>row.after?.review?.status||'outside'

// Each document consumes the same width on both sides, including removed positions.
export function drawMap(host,data,esc,download){
  const rows=data.rows
  const group=(dict,key)=>Object.keys(dict).map(id=>({id,rows:rows.filter(r=>key(r)===id)})).filter(g=>g.rows.length)
  const a=group(left,r=>r.status),b=group(right,verdict)
  const n=Math.max(a.length,b.length),height=Math.max(195,n*61)
  const unit=Math.min(13,height*.62/Math.max(...a.concat(b).map(g=>g.rows.length+1))/1.5,
    (height-29*n)/rows.length)
  function nodes(groups,end){
    const space=(height-rows.length*unit)/groups.length
    let pos=0
    return groups.map(g=>{
      const [name,color]=labels[g.id],h=g.rows.length*unit
      g.y=pos+space/2
      pos+=space+h
      return `<button data-node="${g.id}" aria-pressed="false" style="top:${(g.y+h/2)*100/height}%;--node:${color};--h:${Math.max(h,9)}px">
        ${end?'':name}<b>${g.rows.length}</b>${end?name:''}</button>`
    }).join('')
  }
  const start=nodes(a,false),end=nodes(b,true)
  const bands=a.flatMap(x=>b.map(y=>{
    const count=x.rows.filter(r=>verdict(r)===y.id).length
    if(!count)return ''
    const h=count*unit,u=x.y,v=y.y,id=x.id+'-'+y.id
    x.y+=h;y.y+=h
    return `<g data-band="${id}"><title>${left[x.id][0]} → ${right[y.id][0]} · ${count}</title>
      <defs><linearGradient id="flow-${id}" gradientUnits="userSpaceOnUse" x2="400" y2="0">
      <stop stop-color="${left[x.id][1]}"/><stop offset="1" stop-color="${right[y.id][1]}"/></linearGradient></defs>
      <path d="M0 ${u} C198 ${u} 202 ${v} 400 ${v} v${h} C202 ${v+h} 198 ${u+h} 0 ${u+h} Z" fill="url(#flow-${id})" stroke="url(#flow-${id})" stroke-width=".8" fill-opacity=".52"/>
      <path d="M0 ${u+h/2} C198 ${u+h/2} 202 ${v+h/2} 400 ${v+h/2}" stroke="white" fill="none" stroke-dasharray="3 72" opacity=".8"/></g>`
  })).join('')
  host.innerHTML=`<div class="flow-axis"><span>Состав</span><span>Приёмка</span></div>
    <div class="flow-grid" style="height:${height}px"><div>${start}</div>
    <svg viewBox="0 0 400 ${height}" preserveAspectRatio="none" aria-hidden="true">${bands}</svg>
    <div>${end}</div></div><div class="flow-index"></div>`
  const index=host.querySelector('.flow-index')
  const version=l=>!l?'—':l.version?download(l):l.kind==='reference'?'Ссылочный':'Без файла'
  let active=''
  function filter(key){
    active=key===active?'':key
    const keys=active.split('-')
    const selected=rows.filter(r=>!active||keys.every(k=>k===r.status||k===verdict(r)))
    host.querySelectorAll('[data-band]').forEach(g=>g.classList.toggle('dim',!!active&&!keys.every(k=>g.dataset.band.split('-').includes(k))))
    host.querySelectorAll('[data-node]').forEach(el=>el.setAttribute('aria-pressed',keys.includes(el.dataset.node)))
    index.innerHTML=`<details ${active?'open':''}><summary>${active?keys.map(k=>labels[k][0]).join(' → '):'Все позиции'} · ${selected.length}</summary>
      <div class="flow-list">${selected.map(r=>{
        const item=r.after||r.before,answer=r.after?.review
        const title=l=>l?esc(l.name):'—'
        return `<div><div><strong>${r.changes.includes('code')?esc(r.before.code)+' → ':''}${esc(r.code)}</strong> · ${r.changes.includes('name')?title(r.before)+' → ':''}${title(item)}
        <small>${left[r.status][0]}${r.changes.length?' · '+r.changes.map(k=>fields[k]).join(', '):''}</small></div>
        <div>${version(r.before)} → ${version(r.after)}
          ${r.changes.includes('path')?`<small>${esc(r.before.path||'—')} → ${esc(r.after.path||'—')}</small>`:''}</div>
        <div style="color:${right[verdict(r)][1]}">${right[verdict(r)][0]}${answer?.reason?'<small>'+esc(answer.reason)+'</small>':''}</div></div>`
      }).join('')}</div></details>${active?'<button data-reset>Сбросить ×</button>':''}`
  }
  host.onclick=e=>{
    const el=e.target.closest('[data-node],[data-band],[data-reset]')
    if(el)filter(el.dataset.node||el.dataset.band||'')
  }
  filter('')
}

export function mountMap(host,list,get,esc,project,store,focus,q){
  const published=list.filter(p=>p.state==='published')
  const current=list.find(p=>p.id===focus)||published[0]||list[0]
  const previous=list.find(p=>p.id===(current.full||current.reissue)?.package)||published.find(p=>p.id<current.id&&p.recipient===current.recipient)||list.find(p=>p!==current)
  const select=(title,chosen)=>`<label>${title}<select>${list.map(p=>`<option value="${p.id}" ${p===chosen?'selected':''}>№ ${p.id} · ${esc(p.title)}${p.state==='published'?'':' (без выдачи)'}</option>`).join('')}</select></label>`
  host.innerHTML=`<div class="flow-title">Карта изменений</div><div class="flow-pair">${select('Было',previous)}<button aria-label="Поменять местами">⇄</button>${select('Стало',current)}</div>
    <div class="flow-plot"></div>`
  const [a,b]=host.querySelectorAll('select'),plot=host.querySelector('.flow-plot')
  let seq=0
  async function update(){
    const token=++seq
    if(a.value===b.value){plot.textContent='Выберите два разных комплекта';return}
    plot.textContent='Сверяем описи…'
    try{
      const data=await get('/api/structure/cde/packages?'+new URLSearchParams({project_id:project,source_id:store,previous:a.value,current:b.value}))
      if(token===seq)drawMap(plot,data,esc,l=>`<a href="/api/structure/cde/version?${q('version',l.version)}" title="${esc(l.path)}" download>№ ${l.version} ↓</a>`)
    }catch(e){if(token===seq)plot.textContent=e.message}
  }
  a.onchange=b.onchange=update
  host.querySelector('button').onclick=()=>{const v=a.value;a.value=b.value;b.value=v;update()}
  update()
}
