'use strict'
const $=s=>document.querySelector(s)
const data=JSON.parse($('#data').textContent),layers=data.layers
const factors={mm:1,cm:10,m:1000,km:1000000}
const names={mm:'мм',cm:'см',m:'м',km:'км'}
const labels=['Было','Стало'],colors=['#ffa982','#4fe6d0']
const canvas=$('canvas'),ctx=canvas.getContext('2d')
let w,h,zoom=1,center=[0,0],overlay=false,changes=false,applied=false,solution=null,drag=null
const add=([x,y],[a,b])=>[x+a,y+b]
const sub=([x,y],[a,b])=>[x-a,y-b]
const mul=([x,y],s)=>[x*s,y*s]
const lengthOf=p=>Math.hypot(...p)
const rotate=([x,y],angle)=>[x*Math.cos(angle)-y*Math.sin(angle),x*Math.sin(angle)+y*Math.cos(angle)]
const fmt=(n,d=3)=>Number(n.toFixed(d)).toLocaleString('ru-RU',{maximumFractionDigits:d})
const controls=[],pairs=[],indices=layers.map(l=>new Map(l.entities.filter(e=>!e.raw).map(e=>[e.id,e])))
let lens=false,focusXY=null
let paintSurvey=null
const text=(el,tag,s)=>{const node=document.createElement(tag);node.textContent=s;el.append(node);return node}
function references(){
  if(!data.refs?.length)return
  const panel=$('#alignmentPanel')
  const box=text(panel,'details','')
  panel.prepend(box)
  box.id='xrefPanel'
  box.open=true
  const loaded=data.refs.filter(r=>r.source).length
  text(box,'summary','Внешние ссылки · '+loaded+' / '+data.refs.length)
  text(box,'small','Только опоры POINT. Проверьте единицы и базу вставки. После выбора нажмите «Показать на плане», чтобы раскрыть следующий уровень.')
  const controls=[]
  for(const ref of data.refs){
    const row=text(box,'label',(ref.depth?'↳ ':labels[+ref.key.split(':')[0]]+' · ')+ref.name)
    row.className='refNode'
    row.style.marginLeft=Math.min(ref.depth,4)*10+'px'
    row.style.width='auto'
    if(ref.stop){text(row,'small',ref.stop);continue}
    const sel=text(row,'select','')
    sel.add(new Option('Пропустить ссылку',''))
    for(const o of data.options){
      const option=new Option('№ '+o.version+' · '+o.path,o.version)
      option.disabled=ref.excluded.includes(o.version)||data.refs.some(a=>a.source?.path===o.path&&ref.excluded.includes(a.source.version))
      if(option.disabled)option.text+=' · цикл'
      sel.add(option)
    }
    if(ref.source){
      if(!data.options.length)sel.add(new Option('№ '+ref.source.version+' · '+ref.source.path,ref.source.version))
      sel.value=ref.source.version
      text(row,'small',(names[ref.source.unit]||'нет единиц')+' → '+(names[ref.parent_unit]||'нет единиц')+' · '+ref.base)
      text(row,'small','На плане '+ref.placed+' · своих '+ref.direct+' · вложенных '+(ref.placed-ref.direct))
      if(ref.unit_warning)text(row,'small','Проверьте масштаб вставки. Единицы различаются или не заданы.').style.color='var(--yellow)'
      const reg=data.registrations[0],stored=reg?.refs?.find(r=>r.key===ref.key)
      if(!data.preview&&stored){
        const lines=data.surveys.filter(s=>s.registration===reg.id).reduce((n,s)=>n+(s.xref_lines?.[ref.key]?.length||0),0)
        text(row,'small','В привязке '+(stored.anchors?.length||0)+' · строк каталогов '+lines)
        if(stored.outdated)text(row,'small',stored.outdated).style.color='var(--yellow)'
      }
      if(ref.tilted)text(row,'small','В наклонных вставках · '+ref.tilted)
      if(ref.skipped)text(row,'small','Пропусков · '+ref.skipped).style.color='var(--yellow)'
    }
    sel.disabled=!data.editor
    controls.push([ref,sel])
  }
  if(loaded){
    const pins=layers.flatMap((l,i)=>l.entities.filter(e=>e.xref).map(e=>[e,i]))
    if(pins.length){
      const zoomPins=text(box,'button','◇ Приблизить опоры · '+pins.length)
      zoomPins.onclick=()=>{
        all.checked=true
        mode(true)
        $('#cut').value=50
        const coords=pins.map(([e,i])=>world(e.points[0],i))
        const xs=coords.map(p=>p[0]),ys=coords.map(p=>p[1])
        center=[(Math.min(...xs)+Math.max(...xs))/2,(Math.min(...ys)+Math.max(...ys))/2]
        zoom=Math.min((w-120)/(Math.max(...xs)-Math.min(...xs)||1),(h-120)/(Math.max(...ys)-Math.min(...ys)||1))
        draw()
        if(innerWidth<941)$('#stage').scrollIntoView({block:'center'})
      }
    }else text(box,'p','Нет доступных опор Xref в пространстве модели.').style.color='var(--yellow)'
  }
  if(data.editor){
    const button=text(box,'button','Показать на плане')
    button.onclick=()=>{
      const pins={}
      for(const [ref,sel] of controls){
        const o=data.options.find(x=>x.version===+sel.value)
        if(o&&(!ref.parent||pins[ref.parent]?.version===data.xref[ref.parent]?.version))pins[ref.key]={version:o.version,dataset:o.dataset}
      }
      const url=new URL(location.href)
      for(const field of ['survey','grids','recheck'])url.searchParams.delete(field)
      url.searchParams.set('xref',JSON.stringify(pins))
      location.assign(url)
    }
    if(!data.options.length)text(box,'small','Прочитайте внешний DWG или DXF в этом хранилище.')
  }
  if(data.preview){
    text(box,'p','Предпросмотр. Проверьте привязку и сохраните её для работы с каталогами.').style.color='var(--yellow)'
    text(box,'a','Вернуться к сохранённой привязке').href=location.pathname+'?'+new URLSearchParams([...new URLSearchParams(location.search)].filter(([k])=>k!=='xref'))
    $('#surveyTab').disabled=true
  }
}
references()
layers.forEach((l,i)=>{
  const source=l.source,label=labels[i]+' · № '+source.version
  const stats=l.blocks||{}
  if(l.entities.some(e=>e.xref||e.tilted))text($('#alignmentPanel'),'small',label+' · ◇ опоры Xref или наклонных вставок. Жёлтый центр обозначает наклон.')
  if(stats.tilted)text($('#alignmentPanel'),'p',label+' · Наклонных вставок '+stats.tilted).style.color='var(--b)'
  if(stats.skipped)text($('#alignmentPanel'),'p',label+' · Пропущено вставок '+stats.skipped+'. Проверьте блоки в исходнике.').style.color='var(--yellow)'
  text($('#info'),'p',label+' · Опор во вставках '+(stats.nested||0)+' · Точек в определениях '+(stats.definitions||0)+' · Пропущено вставок '+(stats.skipped||0))
  const row=text($('.sources'),'div',''),name=text(row,'div',label)
  text(name,'small',source.path).title=source.path
  text($('#info'),'p',label+' · '+source.path+' · INSUNITS '+(names[l.unit]||'не заданы')+' · SHA-256 '+source.sha256)
  $(i?'#new':'#old').textContent=label
  const select=text(row,'select','')
  select.setAttribute('aria-label',label+' · единица')
  select.add(new Option('—',''))
  for(const [key,title] of Object.entries(names))select.add(new Option(title,key))
  select.value=l.unit||''
  select.onchange=reset
  controls.push(select)
})
$('#raw-note').hidden=!layers.some(l=>l.entities.some(e=>e.raw))
document.title='Увязка · '+data.format+' · '+layers[1].source.path
const priority={POINT:0,CIRCLE:1,LINE:2,LWPOLYLINE:3,TEXT:4,MTEXT:5}
const available=indices.map(index=>[...index.values()].filter(e=>e.focus).sort((a,b)=>priority[a.kind]-priority[b.kind]))
const common=available[0].filter(e=>indices[1].get(e.id)?.kind===e.kind&&indices[1].get(e.id).focus)
const suggested=[]
if(common.length){
  const first=common[0]
  suggested.push(first.id)
  const diff=e=>sub(e.points[0],first.points[0])
  const far=fn=>common.reduce((best,e)=>fn(e)>fn(best)?e:best)
  const b=far(e=>lengthOf(diff(e))/(priority[e.kind]===priority[first.kind]?1:10))
  const [x,y]=diff(b)
  if(lengthOf([x,y])>0){
    suggested.push(b.id)
    const area=e=>Math.abs(x*diff(e)[1]-y*diff(e)[0])/(priority[e.kind]===priority[first.kind]?1:10)
    const c=far(area)
    if(area(c)>0)suggested.push(c.id)
  }
}
for(const [n,letter] of ['A','B','C'].entries()){
  const row=text($('#pairs'),'div','')
  row.className='pair'
  text(row,'b',letter)
  pairs.push(available.map((items,i)=>{
    const sel=text(row,'select','')
    sel.setAttribute('aria-label',letter+' · '+labels[i])
    sel.add(new Option('—',''))
    const subset=items.slice(0,2000)
    if(suggested[n]&&!subset.some(e=>e.id===suggested[n]))subset.push(indices[i].get(suggested[n]))
    for(const e of subset)sel.add(new Option(e.id+' · '+e.kind,e.id))
    sel.value=suggested[n]||''
    sel.onchange=reset
    return sel
  }))
}
const anchor=(n,i)=>indices[i].get(pairs[n][i].value)?.points[0]
const unit=i=>factors[controls[i].value]
function solve(){
  if(!unit(0)||!unit(1))throw Error('Укажите единицы обоих чертежей.')
  const points=[0,1].map(i=>pairs.map((_,n)=>{
    const p=anchor(n,i)
    return p&&mul(p,unit(i))
  }))
  const [[a,b,c],[d,e,f]]=points
  if(!a||!b||!d||!e)throw Error('Укажите две пары опорных точек.')
  const ab=sub(b,a),de=sub(e,d)
  const baseline=lengthOf(ab),second=lengthOf(de)
  if(Math.min(baseline,second)<1e-8)throw Error('Выберите разные точки A и B.')
  const angle=Math.atan2(ab[1]*de[0]-ab[0]*de[1],ab[0]*de[0]+ab[1]*de[1])
  const translation=sub(a,rotate(d,angle))
  const residual=(u,v)=>lengthOf(sub(sub(u,a),rotate(sub(v,d),angle)))
  if(!!c!==!!f)throw Error('Для проверки укажите C в обоих чертежах.')
  if(c&&[sub(c,a),sub(c,b),sub(f,d),sub(f,e)].some(v=>lengthOf(v)<1e-8))throw Error('Контрольная точка C совпадает с опорной.')
  return {angle,translation,origin:a,from:d,baseline,second,errorB:residual(b,e),errorC:c?residual(c,f):null}
}
function check(){
  const target=$('#result')
  target.replaceChildren()
  solution=null
  try{
    solution=solve()
    const {angle,translation,errorB,errorC}=solution
    const mm=v=>fmt(v,5)+' мм'
    for(const [key,value] of [['Поворот',fmt(angle*180/Math.PI,6)+'°'],['Сдвиг X',mm(translation[0])],['Сдвиг Y',mm(translation[1])],
      ['Расхождение B',mm(errorB)],['Контроль C',errorC===null?'Нет пары':mm(errorC)]]){
      const metric=text(target,'div',key)
      metric.className='metric'
      text(metric,'b',value)
    }
    $('#note').textContent=applied?'Совмещение действует только в этом окне. Сверьте расхождения с допуском проекта.':
      'Проверьте пары и единицы перед применением. Масштаб по точкам не подгоняется.'
  }catch(e){target.textContent=e.message;$('#note').textContent='Для привязки доступны первые 2 000 опор каждого чертежа в основном скоплении.'}
  $('#apply').disabled=!solution
  $('#apply').textContent=applied?'Вернуть исходные координаты':'Применить к виду'
  $('#export').disabled=!applied
  $('#register').hidden=!data.editor||!$('#surveyPanel').hidden
  $('#register').disabled=!applied
  $('#register').title=applied?'Сохранить параметры в проекте':'Сначала примените привязку к виду'
  $('#badge').textContent=applied?'Привязка XY · по A и B':'Исходные координаты'
}
function reset(){
  applied=false
  check()
  fit()
}
function world(p,i){
  if(!applied)return p
  const point=mul(p,unit(i))
  return i?add(solution.origin,rotate(sub(point,solution.from),solution.angle)):point
}
const screen=([x,y])=>[w/2+(x-center[0])*zoom,h/2-(y-center[1])*zoom]
const here=(x,y)=>[center[0]+(x-w/2)/zoom,center[1]-(y-h/2)/zoom]
const all=$('#all'),raw=$('#raw')
const included=e=>(all.checked||e.focus)&&(!e.raw||raw.checked)
const matches=new Set()
const visible=e=>included(e)&&(!changes||!matches.has(e.id))
function differences(){
  const after=new Map(layers[1].entities.filter(included).map(e=>[e.id,e]))
  matches.clear()
  let modified=0,removed=0
  for(const a of layers[0].entities.filter(included)){
    const b=after.get(a.id)
    if(!b){removed++;continue}
    after.delete(a.id)
    const sameRadius=Math.abs(a.radius*(applied?unit(0):1)-b.radius*(applied?unit(1):1))<=1e-6
    if(a.kind===b.kind&&sameRadius&&a.points.length===b.points.length&&
       a.points.every((p,i)=>lengthOf(sub(world(p,0),world(b.points[i],1)))<=1e-6))matches.add(a.id)
    else modified++
  }
  $('#legend').textContent='Только раньше · '+removed+'　 Только сейчас · '+after.size+'　 Изменились · '+modified+'　 Скрыто совпадений · '+matches.size
}
function fit(){
  if(changes)differences()
  let l=Infinity,r=-Infinity,t=-Infinity,b=Infinity
  layers.forEach((layer,i)=>{
    for(const e of layer.entities){
      if(!included(e))continue
      const radius=e.radius*(applied?unit(i):1)
      for(const point of e.points){
        const [x,y]=world(point,i)
        l=Math.min(l,x-radius);r=Math.max(r,x+radius);t=Math.max(t,y+radius);b=Math.min(b,y-radius)
      }
    }
  })
  if(!Number.isFinite(l)){center=[0,0];zoom=1}
  else{
    center=[(l+r)/2,(b+t)/2]
    zoom=Math.min((w-74)/(r-l||1),(h-84)/(t-b||1))
  }
  draw()
}
function mode(on,only=false){
  overlay=on
  changes=only
  if(changes)differences()
  $('#legend').hidden=!changes
  $('#diff').setAttribute('aria-pressed',changes)
  $('#swipe').setAttribute('aria-pressed',!on)
  $('#over').setAttribute('aria-pressed',on&&!changes)
  $('#cut').setAttribute('aria-label',on?'Доля новой редакции':'Положение шторки')
  draw()
}
$('#swipe').onclick=()=>mode(false)
$('#over').onclick=()=>mode(true)
$('#diff').onclick=()=>mode(true,true)
$('#apply').onclick=()=>{
  applied=!applied
  check()
  $('#cut').value=50
  mode(applied)
  fit()
}
$('#cut').oninput=draw
$('#all').onchange=$('#raw').onchange=$('#fit').onclick=fit
$('#export').onclick=()=>{
  if(!solution||!applied)return
  const payload={format:data.format,xref:data.refs,operation:'after_to_before_XY_mm',sources:layers.map((l,i)=>({
    ...l.source,dataset:l.dataset,declared:l.unit,selected:controls[i].value,
    points:pairs.map((pair,n)=>({id:pair[i].value,xy:anchor(n,i)||null}))})),...solution}
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:'application/json'}))
  a.download='uvyazka-xy.json'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}

function line(x,y,a,b){
  ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(a,b);ctx.stroke()
}
function circle(x,y,r,fill=false){
  ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);fill?ctx.fill():ctx.stroke()
}
function paint(e,i){
  const [x,y]=screen(world(e.points[0],i))
  if(e.points.length>1){
    ctx.beginPath();ctx.moveTo(x,y)
    for(let n=1;n<e.points.length;n++)ctx.lineTo(...screen(world(e.points[n],i)))
    ctx.stroke()
  }else if(e.radius)circle(x,y,e.radius*zoom*(applied?unit(i):1))
  else if(e.kind==='POINT'){
    if(e.xref||e.tilted){
      ctx.save()
      ctx.translate(x,y)
      ctx.rotate(Math.PI/4)
      ctx.lineWidth=1.6
      ctx.fillStyle='#0a1a2e'
      ctx.fillRect(-6,-6,12,12)
      ctx.strokeRect(-6,-6,12,12)
      ctx.fillStyle=e.tilted?'#ffe388':'#e5f5ff'
      circle(0,0,2.7,true)
      ctx.restore()
    }else{circle(x,y,3,true);circle(x,y,6)}
  }else ctx.strokeRect(x-2.5,y-2.5,5,5)
}
function magnify(cut,fraction){
  const radius=Math.min(105,w*.25,h*.25)
  const [x,y]=focusXY||[w*.62,h*.48]
  const u=Math.max(radius+4,Math.min(x,w-radius-4)),v=Math.max(radius+4,Math.min(y,h-radius-4))
  ctx.save()
  ctx.fillStyle='#061322';ctx.strokeStyle='#ffe388';ctx.lineWidth=2
  ctx.shadowColor='#010712';ctx.shadowBlur=22
  circle(u,v,radius,true);ctx.shadowBlur=0
  ctx.save()
  ctx.clip()
  ctx.translate(u,v);ctx.scale(3,3);ctx.translate(-x,-y)
  layers.forEach((layer,i)=>{
    ctx.save()
    if(!overlay){
      ctx.beginPath();ctx.rect(i?cut:0,0,i?w-cut:cut,h);ctx.clip()
    }else{
      ctx.globalAlpha=Math.min(1,(i?fraction:1-fraction)*1.6)
      ctx.globalCompositeOperation='lighter'
    }
    ctx.lineWidth=.85;ctx.strokeStyle=ctx.fillStyle=colors[i]
    for(const e of layer.entities)if(visible(e))paint(e,i)
    ctx.restore()
  })
  ctx.restore()
  circle(u,v,radius)
  ctx.lineWidth=1;line(u-10,v,u+10,v);line(u,v-10,u,v+10)
  ctx.fillStyle='#ffe388';ctx.font='bold 12px Segoe UI';ctx.textAlign='center'
  ctx.fillText('×3',u,v-radius+20)
  ctx.restore()
}
$('#lens').onclick=()=>{
  lens=!lens;focusXY=null
  $('#lens').setAttribute('aria-pressed',lens)
  draw()
}
function draw(){
  if(!w||!h)return
  ctx.clearRect(0,0,w,h)
  const fraction=Number($('#cut').value)/100,cut=w*fraction
  ctx.lineWidth=1
  const gap=10**Math.floor(Math.log10(100/zoom))*zoom
  const step=gap<24?gap*5:gap
  const [ox,oy]=screen([0,0])
  ctx.strokeStyle='#7794b51c'
  for(let x=ox%step;x<w;x+=step)line(x,0,x,h)
  for(let y=oy%step;y<h;y+=step)line(0,y,w,y)
  ctx.strokeStyle='#8eadcc40'
  line(ox,0,ox,h);line(0,oy,w,oy)
  const totals=[]
  layers.forEach((layer,i)=>{
    ctx.save()
    if(!overlay){
      ctx.beginPath()
      ctx.rect(i?cut:0,0,i?w-cut:cut,h)
      ctx.clip()
    }else{
      ctx.globalAlpha=i?Math.min(1,fraction*1.6):Math.min(1,(1-fraction)*1.6)
      ctx.globalCompositeOperation='lighter'
    }
    ctx.lineWidth=changes?2.5:1.65
    ctx.strokeStyle=ctx.fillStyle=colors[i]
    let count=0
    for(const e of layer.entities){
      if(!visible(e))continue
      count++
      paint(e,i)
    }
    totals.push(count+' / '+layer.entities.length)
    ctx.restore()
  })
  if(!overlay){
    ctx.save()
    ctx.shadowColor='#88daff';ctx.shadowBlur=12
    ctx.lineWidth=1.5;ctx.strokeStyle='#d5efff';line(cut,0,cut,h)
    ctx.fillStyle='#e2f5ff';circle(cut,h/2,15,true)
    ctx.strokeStyle='#102842';ctx.shadowBlur=0
    for(const d of [-1,1]){
      line(cut+3*d,h/2-4,cut+7*d,h/2);line(cut+3*d,h/2+4,cut+7*d,h/2)
    }
    ctx.restore()
  }
  ctx.font='bold 12px Segoe UI'
  ctx.textAlign='center'
  if(!changes&&!paintSurvey)pairs.forEach((pair,n)=>{
    const pts=pair.map((_,i)=>anchor(n,i)&&screen(world(anchor(n,i),i)))
    if(overlay&&pts.every(Boolean)){
      ctx.strokeStyle='#ffe3888c'
      ctx.setLineDash([4,4]);line(...pts[0],...pts[1]);ctx.setLineDash([])
    }
    pts.forEach((p,i)=>{
      if(!p||(!overlay&&(i?p[0]<cut:p[0]>cut)))return
      if(overlay&&i&&pts[0]&&lengthOf(sub(pts[0],p))<7)return
      const [x,y]=p
      ctx.fillStyle='#0a1a2e';ctx.strokeStyle=applied?'#ffe388':colors[i]
      circle(x,y,10,true);circle(x,y,10)
      ctx.fillStyle=ctx.strokeStyle;ctx.fillText('ABC'[n],x,y+4)
    })
  })
  if(paintSurvey)paintSurvey()
  if(lens)magnify(cut,fraction)
  $('#coverage').textContent='Показано примитивов　'+totals.join('　·　')
  $('#ratio').textContent=overlay?'Новая · '+Math.round(100*fraction)+' %':'Шторка · '+Math.round(100*fraction)+' %'
}
function zoomAt(x,y,scale){
  const before=here(x,y)
  zoom=Math.max(1e-14,Math.min(1e12,zoom*scale))
  center=add(center,sub(before,here(x,y)))
  draw()
}
$('#minus').onclick=()=>zoomAt(w/2,h/2,.72)
$('#plus').onclick=()=>zoomAt(w/2,h/2,1.4)
canvas.onwheel=e=>{e.preventDefault();zoomAt(e.offsetX,e.offsetY,e.deltaY>0?.85:1.18)}
canvas.onpointerdown=e=>{
  canvas.setPointerCapture(e.pointerId)
  if(lens){focusXY=[e.offsetX,e.offsetY];draw();return}
  drag={x:e.offsetX,y:e.offsetY,center,cut:!overlay&&Math.abs(e.offsetX-w*$('#cut').value/100)<24}
}
canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=()=>{drag=null}
canvas.onpointermove=e=>{
  const x=e.offsetX,y=e.offsetY
  if(lens){focusXY=[x,y];draw()}
  canvas.style.cursor=!overlay&&Math.abs(x-w*$('#cut').value/100)<24?'ew-resize':drag?'grabbing':'grab'
  if(drag){
    if(drag.cut)$('#cut').value=x*100/w
    else center=add(drag.center,[(drag.x-x)/zoom,(y-drag.y)/zoom])
    draw()
  }
  const pos=here(x,y)
  $('#pointer').textContent='X '+fmt(pos[0])+'   Y '+fmt(pos[1])+(applied?' мм':' · CAD')
}
new ResizeObserver(()=>{
  const scale=window.devicePixelRatio||1
  w=canvas.clientWidth;h=canvas.clientHeight
  canvas.width=w*scale;canvas.height=h*scale
  ctx.setTransform(scale,0,0,scale,0,0)
  fit()
}).observe($('#stage'))
const sheet=$('#sheet')
const metadata={system:'Система координат',heights:'Система высот',axes:'Направления осей'}
for(const [i,l] of layers.entries()){
  const column=text($('#sheet section'),'div','')
  text(column,'strong',labels[i]+' · № '+l.source.version).className=i?'new':'old'
  for(const [key,name] of Object.entries(metadata)){
    const input=text(text(column,'label',name),'input','')
    input.name=key+i;input.required=true;input.maxLength=180
  }
}
function historyList(){
  const host=$('#history')
  host.replaceChildren()
  if(!data.registrations.length)return
  text(host,'h2','Привязки · '+data.registrations.length)
  for(const entry of data.registrations){
    const details=text(host,'details','')
    const stamp=new Date(entry.recorded_at).toLocaleDateString('ru-RU')
    const title=text(details,'summary','№ '+entry.id+' · '+stamp+(entry.outdated?' · Перепроверить':''))
    if(entry.outdated){
      title.className='warning'
      text(details,'p',entry.outdated)
    }
    text(details,'p',entry.basis)
    entry.sources.forEach((s,i)=>text(details,'p',labels[i]+' · '+[s.system,s.heights,s.axes,names[s.unit]].join(' · ')))
    if(!entry.outdated){
      const button=text(details,'button','Загрузить точки и единицы')
      button.onclick=()=>{
        entry.sources.forEach((s,i)=>{
          controls[i].value=s.unit
          pairs.forEach((pair,j)=>{pair[i].value=s.handles[j]||''})
          for(const k of Object.keys(metadata))sheet.querySelector('[name="'+k+i+'"]').value=s[k]
        })
        reset()
        $('#apply').focus()
      }
    }
  }
}
historyList()
$('#register').onclick=()=>{sheet.querySelector('output').textContent='';sheet.showModal()}
sheet.querySelector('[type=button]').onclick=()=>sheet.close()
sheet.querySelector('form').onsubmit=async e=>{
  e.preventDefault()
  const button=sheet.querySelector('[type=submit]')
  if(button.disabled||!applied||!data.editor)return
  const values=new FormData(e.target)
  const sources=layers.map((l,i)=>({dataset:l.dataset,unit:controls[i].value,handles:pairs.map(p=>p[i].value||null),
    ...Object.fromEntries(Object.keys(metadata).map(k=>[k,values.get(k+i)]))}))
  const fields={xref:data.xref,previous:layers[0].source.version,version:layers[1].source.version,sources,
    basis:values.get('basis'),expected:data.registrations[0]?.id||0}
  const params=new URLSearchParams(location.search)
  button.disabled=true
  try{
    const config=await fetch('/api/structure/config')
    const token=(await config.json()).write_token
    const response=await fetch('/api/structure/cde?'+new URLSearchParams({project_id:params.get('project_id')}),{
      method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':token},
      body:JSON.stringify({action:'alignment',source_id:params.get('source_id'),fields})})
    const entry=await response.json()
    if(!response.ok)throw Error(entry.error||'Не удалось сохранить привязку')
    if(data.preview){location.reload();return}
    data.registrations.unshift(entry)
    $('#arrayChanges').hidden=!entry.grids?.length
    for(const survey of data.surveys)survey.outdated||='Привязка изменена'
    historyList()
    sheet.close()
    $('#note').textContent='Сохранена привязка № '+entry.id
  }catch(err){sheet.querySelector('output').textContent=err.message}
  finally{button.disabled=false}
}
check()
function surveyControls(){
  const tab=$('#surveyTab'),picker=$('#surveyPicker'),catalog=$('#catalog')
  const note=$('#surveyNote'),importer=$('#survey'),approval=$('#approval')
  const states={exceeded:['Превышение','#ff9177'],within:['В допуске','#4fe6d0'],unknown:['Без допуска','#ffda7d'],
    missing:['Не найдено','#c1b2fe'],invalid:['Ошибка строки','#ffaece']}
  const query=new URLSearchParams(location.search)
  let current,active,vertical=false
  const measure=r=>vertical?r.vertical:r
  const delta=v=>v==null?'—':(v>0?'+':'')+fmt(v,3)
  const newest=()=>data.registrations[0]
  const mm=value=>value==null?'—':((value!==0&&Math.abs(value)<.00005)?'≈0':fmt(value,4))+' мм'
  const color=r=>states[measure(r).status][1]
  function profile(){
    const panel=$('#profile'),bars=$('#bars')
    panel.hidden=!current?.vertical||$('#surveyPanel').hidden
    bars.replaceChildren()
    if(panel.hidden)return
    $('#benchmark').textContent=current.vertical.datum+' · '+current.vertical.benchmark
    const extent=Math.max(1,...current.rows.map(r=>Math.max(r.vertical.limit||0,Math.abs(r.vertical.delta[1]||0))))
    const scale=46/extent
    for(const row of current.rows){
      const {limit,status,delta:pair}=row.vertical
      const value=pair[1],b=text(bars,'button','')
      b.dataset.line=row.line
      b.style.setProperty('--tone',states[status][1])
      b.title=row.id+' · '+states[status][0]+' · ±'+mm(limit)
      text(b,'b',delta(value))
      if(limit!=null){
        const band=text(b,'i','')
        band.style.top=71-limit*scale+'px';band.style.height=limit*scale*2+'px'
      }else text(b,'i','').hidden=true
      if(value!=null){
        const mark=text(b,'em','')
        mark.style.top=71-Math.max(0,value*scale)+'px';mark.style.height=Math.max(2,Math.abs(value*scale))+'px'
      }
      text(b,'span',row.id)
      b.onclick=()=>{if(!vertical){vertical=true;showCatalog()}select(row,true)}
    }
  }
  canvas.addEventListener('pointerup',e=>{
    if(!paintSurvey||!drag||drag.cut||Math.hypot(e.offsetX-drag.x,e.offsetY-drag.y)>5)return
    let best=null,nearest=16
    for(const row of current.rows){
      if(!row.target)continue
      const [x,y]=screen(row.target)
      const distance=Math.hypot(e.offsetX-x,e.offsetY-y)
      if(distance<nearest){nearest=distance;best=row}
    }
    if(!best)return
    select(best)
    const list=$('#pinList'),el=list.querySelector('[aria-pressed=true]')
    list.scrollTop+=el.getBoundingClientRect().top-list.getBoundingClientRect().top-50
    if(innerWidth<940)$('#pointCard').scrollIntoView({block:'center'})
  },true)
  function paint(){
    if(!current||!active)return
    ctx.save()
    ctx.font='600 12px Segoe UI';ctx.textAlign='center'
    for(const row of [...current.rows.filter(r=>r!==active),active]){
      if(!row.target)continue
      const [x,y]=screen(row.target)
      if(x<0||x>w||y<0||y>h)continue
      const selected=row===active
      ctx.fillStyle=color(row);ctx.strokeStyle=color(row)
      ctx.globalAlpha=selected?.25:.12
      circle(x,y,selected?22:14,true)
      ctx.globalAlpha=1
      ctx.lineWidth=selected?2:1.2
      circle(x,y,selected?14:9)
      circle(x,y,4,true)
      if(selected||current.rows.length<16){
        const tx=Math.max(32,Math.min(x,w-32)),ty=y<36?y+26:y-26
        ctx.fillStyle='#061322'
        ctx.fillRect(tx-31,ty-10,62,20)
        ctx.fillStyle=color(row)
        ctx.fillText(row.id.slice(0,10),tx,ty+4,58)
      }
    }
    ctx.restore()
  }
  function vector(row,canvas){
    const c=canvas.getContext('2d')
    const [old,now]=row.readings
    canvas.width=500;canvas.height=272
    c.scale(2,2);c.translate(125,68)
    const extent=Math.max(row.limit||0,...row.readings.map(p=>p?.distance||0),.000001)
    const scale=53/extent
    const segment=(x,y,u,v)=>{c.beginPath();c.moveTo(x,y);c.lineTo(u,v);c.stroke()}
    const disk=(r,fill,stroke,x=0,y=0)=>{
      c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fillStyle=fill;c.fill()
      c.strokeStyle=stroke;c.stroke()
    }
    c.strokeStyle='#29465e'
    segment(-120,0,120,0);segment(0,-62,0,62)
    if(row.limit!=null)disk(row.limit*scale,'#30dcab15','#41d8b8')
    c.fillStyle='#9fb7ce';c.font='11px Segoe UI';c.fillText('+Y',5,-52);c.fillText('+X',101,-6)
    if(old)disk(4,'#0b192a','#ffa982',old.dx*scale,-old.dy*scale)
    if(now){
      c.strokeStyle=color(row);c.lineWidth=2
      segment(0,0,now.dx*scale,-now.dy*scale)
      disk(4,color(row),color(row),now.dx*scale,-now.dy*scale)
    }
    disk(1.7,'white','white')
  }
  function grid(row){
    const points=current.rows.filter(r=>r.arrays?.[1]?.length)
    $('#gridPins').hidden=!points.length
    if(!points.length)return
    const matrix=$('#matrix')
    const chosen=row.arrays?.[1]?.length?row:points[0]
    const array=chosen.arrays[1].at(-1)
    const match=r=>r.handles[1].replace(/\[\d+:\d+\](?!.*\[)/,'[]')
    const group=points.filter(r=>match(r)===match(chosen))
    $('#gridSize').textContent='Массив '+array.rows+' × '+array.columns+' · точек '+group.length
    matrix.replaceChildren()
    matrix.style.gridTemplateColumns='repeat('+Math.min(12,array.columns)+',minmax(58px,1fr))'
    group.sort((a,b)=>{
      const x=a.arrays[1].at(-1),y=b.arrays[1].at(-1)
      return x.row-y.row||x.column-y.column
    })
    for(const pin of group){
      const a=pin.arrays[1].at(-1)
      const b=text(matrix,'button',a.row+' · '+a.column)
      if(a.columns<=12&&a.rows<=100){b.style.gridRow=a.rows-a.row+1;b.style.gridColumn=a.column}
      b.title=pin.id+' · '+states[measure(pin).status][0]
      b.setAttribute('aria-pressed',pin===row)
      b.style.setProperty('--tone',color(pin))
      b.onclick=()=>select(pin,true)
    }
    $('#nextGrid').onclick=()=>{
      matrix.hidden=!matrix.hidden
      $('#nextGrid').textContent=matrix.hidden?'Массив ↗':'Свернуть'
      if(!matrix.hidden&&chosen!==row)select(chosen)
    }
  }
  function select(row,focus=false){
    active=row
    grid(row)
    for(const el of document.querySelectorAll('#pinList button,#bars button'))el.setAttribute('aria-pressed',el.dataset.line===String(row.line))
    const reading=measure(row)
    const card=$('#pointCard')
    card.replaceChildren()
    const heading=text(card,'div','')
    heading.className='bar'
    text(heading,'strong',row.id||'Строка '+row.line)
    text(heading,'span',states[reading.status][0]).style.color=color(row)
    if(vertical){
      const v=row.vertical,metric=text(card,'div','')
      metric.className='bar'
      text(metric,'b',v.delta[1]==null?'—':delta(v.delta[1])+' мм').className='measure'
      text(metric,'small','Допуск '+(v.limit==null?'—':'±'+mm(v.limit)))
      const m=n=>n==null?'—':fmt(n/1000,6)+' м'
      text(card,'small','Каталог · '+m(v.target)+' · строка '+row.line)
      text(card,'small','Было '+m(v.z[0])+' · Стало '+m(v.z[1]))
      text(card,'small','ΔH было '+mm(v.delta[0])+' · стало '+mm(v.delta[1]))
    }else if(row.readings){
      const metric=text(card,'div','')
      metric.className='bar'
      text(metric,'b',mm(row.readings[1]?.distance)).className='measure'
      text(metric,'small','Допуск '+mm(row.limit))
      const plot=text(card,'canvas','');plot.id='pinPlot'
      vector(row,plot)
      const now=row.readings[1]
      text(card,'small','Было '+mm(row.readings[0]?.distance)+' · Стало '+mm(now?.distance))
      if(now)text(card,'small','ΔX '+mm(now.dx)+'　ΔY '+mm(now.dy))
      text(card,'small','H '+(row.height==null?'—':fmt(row.height,5)+' '+names[current.unit])+' · Строка '+row.line)
      if(row.anchor)text(card,'small','Опора привязки A/B · зависимая проверка')
    }
    if(row.handles.some(h=>h.includes('/'))){
      for(const a of row.arrays?.[1]||[])text(card,'small','Строка '+a.row+' · столбец '+a.column+' · шаг '+a.row_spacing+' × '+a.column_spacing+' '+names[controls[1].value])
      text(card,'small','Вставки · '+row.handles.join(' → '))
      if(!current.outdated)text(card,'small',indices[1].get(row.handles[1])?.blocks?.join(' / ')||'')
    }
    if(row.reason&&(!vertical||row.status!=='unknown'))text(card,'small',row.reason)
    if(reading.decision){
      const d=reading.decision
      text(card,'p',d.document+' № '+d.number+' · '+d.issued_on+' · '+d.signer)
    }else if(reading.status==='exceeded'&&data.publisher&&!current.outdated&&!(vertical&&current.vertical.outdated)){
      const btn=text(card,'button','Учесть согласование')
      btn.onclick=()=>{
        $('#approvalNote').textContent=row.id+' · '+(vertical?'ΔH '+mm(reading.delta[1]):'XY '+mm(row.readings[1].distance))+' при допуске '+mm(reading.limit)+'. Измерение останется в журнале.'
        approval.querySelector('form').reset()
        approval.querySelector('output').textContent=''
        approval.showModal()
      }
    }
    if(focus&&row.target&&paintSurvey){
      center=[...row.target]
      if(innerWidth<940)$('#stage').scrollIntoView({block:'center'})
    }
    draw()
  }
  function showCatalog(){
    current=data.surveys.find(s=>s.id===+picker.value)
    $('#heightChanges').hidden=!current?.recheck
    vertical=vertical&&!!current?.vertical
    states.missing[0]=vertical?'Нет отметки':'Не найдено'
    $('#axisSwitch').hidden=!current?.vertical
    $('#xyMode').setAttribute('aria-pressed',!vertical)
    $('#hMode').setAttribute('aria-pressed',vertical)
    profile()
    active=null;paintSurvey=null
    catalog.hidden=!current
    $('#surveyCsv').hidden=!current
    note.textContent=''
    if(!current){
      note.textContent=newest()?'Импортируйте CSV в сохранённую привязку.':'Сначала примените и сохраните привязку.'
      draw();return
    }
    const reg=data.registrations.find(r=>r.id===current.registration)
    if(current.outdated||!reg){
      note.textContent='Архив · '+(current.outdated||'Нет привязки')
      note.style.color='var(--yellow)'
      applied=false;check();fit()
    }else{
      reg.sources.forEach((s,i)=>{
        controls[i].value=s.unit
        pairs.forEach((p,j)=>{p[i].value=s.handles[j]||''})
      })
      applied=true;check()
      if(solution){
        paintSurvey=paint
        $('#cut').value=50;mode(true);fit()
      }else{applied=false;check();fit()}
      note.style.color=''
      note.textContent='Привязка № '+reg.id+' · '+current.rows.length+' строк'
    }
    const strip=$('#summaryStrip'),summary=$('#summaryText'),list=$('#pinList')
    const infoMark=$('#markInfo'),v=current.vertical
    infoMark.hidden=!v
    infoMark.replaceChildren()
    if(v){
      const m=v.passport
      text(infoMark,'b',v.benchmark+(m?' · '+fmt(m.height_m,6)+' м · класс '+m.accuracy:' · без паспорта'))
      if(m){
        const day=value=>value.split('-').reverse().join('.')
        text(infoMark,'small','Съёмка '+day(v.measured)+' · паспорт № '+m.id)
        text(infoMark,'small','Срок действия до '+day(m.until))
      }
      if(v.outdated)text(infoMark,'strong','Архив ΔH · '+v.outdated+'. Перепроверьте высоты.').style.color='var(--yellow)'
    }
    strip.replaceChildren();summary.replaceChildren();list.replaceChildren()
    const ordered=[]
    for(const [key,[title,tone]] of Object.entries(states)){
      const count=(vertical?current.vertical:current).counts[key]
      if(!count)continue
      const bar=text(strip,'span','')
      bar.style.flex=count;bar.style.background=tone
      text(summary,'span',title+' · '+count).style.color=tone
      ordered.push(...current.rows.filter(row=>measure(row).status===key))
    }
    for(const row of ordered){
      const button=text(list,'button',row.id||'Строка '+row.line)
      button.dataset.line=row.line
      button.style.setProperty('--tone',color(row))
      const r=measure(row)
      text(button,'b',(r.decision?'✓ ':'')+(vertical?mm(r.delta[1]):row.readings?.[1]?mm(row.readings[1].distance):states[row.status][0]))
      button.onclick=()=>select(row,true)
    }
    const info=$('#catalogInfo')
    info.replaceChildren()
    text(info,'p',current.basis)
    if(v?.passport)text(info,'p','Основание отметки · '+v.passport.basis)
    if(reg)text(info,'p','Система координат · '+reg.sources[0].system+' · Высоты · '+reg.sources[0].heights)
    text(info,'p','Единицы · '+names[current.unit]+' · '+current.axes.toUpperCase()+' · SHA-256 '+current.sha256)
    text(info,'p','Зелёный круг — допуск XY. Контур точки показывает прежнюю редакцию, заливка — новую.'+(current.vertical?' Высоты приведены к реперу '+current.vertical.benchmark+'.':' Высоты без оценки.'))
    select(ordered[0])
  }
  function open(on,id){
    tab.setAttribute('aria-pressed',on)
    tab.textContent=on?'К привязке':'Опоры и допуски'
    $('#surveyPanel').hidden=!on
    $('#alignmentPanel').hidden=on
    if(!on){paintSurvey=null;active=null;$('#profile').hidden=true;check();draw();return}
    picker.replaceChildren()
    for(const s of data.surveys)picker.add(new Option('№ '+s.id+' · '+s.filename,s.id))
    if(id&&data.surveys.some(s=>s.id===+id))picker.value=id
    vertical=!!data.surveys.find(s=>s.id===+picker.value)?.vertical
    $('#import').hidden=!data.editor
    $('#import').disabled=!newest()||!!newest()?.outdated
    showCatalog()
    $('#register').hidden=true
  }
  tab.onclick=()=>open($('#surveyPanel').hidden)
  picker.onchange=()=>{vertical=true;showCatalog()}
  $('#xyMode').onclick=()=>{vertical=false;showCatalog()}
  $('#hMode').onclick=()=>{vertical=true;showCatalog()}
  $('#heightCheck').onchange=e=>{$('#heightFields').hidden=$('#heightFields').disabled=!e.target.checked}
  importer.querySelector('[name=file]').onchange=()=>$('#matches').replaceChildren()
  for(const d of [importer,approval])d.querySelector('[aria-label="Закрыть"]').onclick=()=>d.close()
  $('#import').onclick=()=>{
    importer.querySelector('output').textContent=''
    const s=newest().sources[0]
    const pass=$('#passport'),form=importer.querySelector('form')
    const prior=$('#priorCheck')
    prior.replaceChildren(new Option('Самостоятельная проверка',''))
    for(const survey of data.surveys)if(survey.vertical&&survey.registration===newest().id)
      prior.add(new Option('№ '+survey.id+' · '+survey.filename,survey.id))
    prior.onchange=()=>{
      $('#radiusRow').hidden=$('#reasonRow').hidden=!prior.value
      form.elements.reason.required=!!prior.value
      form.elements.reason.value=''
      form.elements.radius.value=''
    }
    prior.onchange()
    pass.replaceChildren(new Option('Без паспорта · ручная проверка',''))
    for(const m of data.benchmarks||[])if(m.state==='active')pass.add(new Option(m.name+' · '+m.datum+' · '+m.height_m+' м · № '+m.id,m.id))
    pass.onchange=()=>{
      const selected=data.benchmarks.find(m=>m.id===+pass.value)
      $('#measuredOn').hidden=!selected
      form.elements.measured.required=!!selected
      for(const name of ['datum','benchmark']){
        form.elements[name].readOnly=!!selected
        form.elements[name].value=selected?(name==='datum'?selected.datum:selected.name):''
      }
    }
    pass.onchange()
    $('#datums').textContent='Высоты на чертежах · '+newest().sources.map(i=>i.heights).join(' → ')+'. Для отдельного допуска используйте tolerance_h_mm.'
    $('#matches').replaceChildren()
    $('#frame').textContent='· '+s.system+' · '+s.axes+' · Привязка № '+newest().id
    importer.showModal()
  }
  function downloadCsv(name,lines){
    const a=document.createElement('a')
    a.download=name
    a.href=URL.createObjectURL(new Blob(['\ufeff'+lines.join('\r\n')],{type:'text/csv;charset=utf-8'}))
    a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
  }
  $('#surveyCsv').onclick=()=>{
    const frame=data.registrations.find(r=>r.id===current.registration)?.sources[0]
    const cell=v=>{
      if(typeof v==='number')return String(v).replace('.',',')
      let s=String(v??'')
      if(/^\s*[=+@-]/.test(s))s="'"+s
      return '"'+s.replaceAll('"','""')+'"'
    }
    const rows=[['Строка','Точка','Было · Handle','Стало · Handle','X CAD, мм','Y CAD, мм','H, '+names[current.unit],
      'Было, мм','Стало, мм','ΔX, мм','ΔY, мм','Допуск, мм','Результат','Причина','Опора A/B',
      'Документ','Номер','Дата','Согласовал','СК','Система высот','Оси CSV','Основание','Каталог','SHA-256',
      'Привязка','Было · редакция','Стало · редакция','Перепроверить','Репер','H каталога, мм',
      'Z было, мм','Z стало, мм','ΔH было, мм','ΔH стало, мм','Допуск H, мм','Итог H',
      'Документ H','Номер H','Дата H','Согласовал H','Паспорт','Отметка репера, м','Класс точности',
      'Дата измерений','Паспорт до','Перепроверка H','Строка массива','Столбец массива','Шаг ряда','Шаг столбца']]
    for(const r of current.rows){
      const old=r.readings?.[0],now=r.readings?.[1],d=r.decision
      const v=r.vertical,decision=v?.decision
      rows.push([r.line,r.id,...r.handles,r.target?.[0],r.target?.[1],r.height,old?.distance,now?.distance,
        now?.dx,now?.dy,r.limit,r.status==='missing'?'Не найдено':states[r.status][0],r.reason,r.anchor?'Да':'',d?.document,d?.number,
        d?.issued_on,d?.signer,frame?.system,frame?.heights,current.axes,current.basis,current.filename,
        current.sha256,current.registration,current.previous,current.version,current.outdated,current.vertical?.benchmark,
        v?.target,v?.z[0],v?.z[1],v?.delta[0],v?.delta[1],v?.limit,v?(v.status==='missing'?'Нет отметки':states[v.status][0]):'Без проверки',
        decision?.document,decision?.number,decision?.issued_on,decision?.signer,current.vertical?.passport?.id,
        current.vertical?.passport?.height_m,current.vertical?.passport?.accuracy,current.vertical?.measured,
        current.vertical?.passport?.until,current.vertical?.outdated,r.arrays?.[1]?.at(-1)?.row,
        r.arrays?.[1]?.at(-1)?.column,r.arrays?.[1]?.at(-1)?.row_spacing,r.arrays?.[1]?.at(-1)?.column_spacing])
    }
    downloadCsv('Контроль XY '+current.id+'.csv',rows.map(row=>row.map(cell).join(';')))
  }
  $('#sample').onclick=()=>{
    const template=['id;x;y;z;before;after;tolerance_mm;tolerance_h_mm']
    for(const e of layers[0].entities){
      if(e.kind==='POINT'&&/^[a-zA-Z0-9/:\[\]]+$/.test(e.id)&&indices[1].get(e.id)?.kind==='POINT')
        template.push([e.id,'','','',e.id,e.id,'',''].join(';'))
      if(template.length>2000)break
    }
    downloadCsv('points.csv',template)
  }
  async function send(dialog,action,build){
    const btn=dialog.querySelector('[type=submit]')
    if(btn.disabled)return
    btn.disabled=true
    try{
      const fields=await build()
      const config=await fetch('/api/structure/config')
      const token=(await config.json()).write_token
      const response=await fetch('/api/structure/cde?'+new URLSearchParams({project_id:query.get('project_id')}),{
        method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':token},
        body:JSON.stringify({action,source_id:query.get('source_id'),fields})})
      const entry=await response.json()
      if(!response.ok)throw Error(entry.error||'Запись не сохранена')
      if(entry.candidates){
        const group=$('#matches')
        group.replaceChildren()
        text(group,'strong','Выберите конкретные вставки')
        for(const c of entry.candidates){
          const label=text(group,'label',c.id+' · строка '+c.line+' · '+labels[c.side])
          const sel=text(label,'select','')
          sel.dataset.key=c.key;sel.required=true
          sel.add(new Option('Выберите путь и координаты',''))
          for(const o of c.options)sel.add(new Option(o.path+' · '+o.blocks.join(' / ')+' · '+o.xy.map(x=>fmt(x)).join(' × ')+' · Z '+(o.z??'—'),o.path))
        }
        group.querySelector('select').focus()
        return
      }
      if(action==='pair'){
        const survey=data.surveys.find(s=>s.id===fields.survey)
        survey.recheck=entry
        if(current===survey&&deltaView.open)showRecheck()
        return
      }
      dialog.close()
      if(action==='survey'){data.surveys.unshift(entry);open(true,entry.id)}
      else{
        const survey=data.surveys.find(s=>s.id===fields.survey)
        const row=survey.rows.find(r=>r.line===fields.line)
        if(fields.axis==='h')row.vertical.decision=entry
        else row.decision=entry
        survey.pending--
        if(current===survey){showCatalog();select(row)}
      }
    }catch(err){dialog.querySelector('output').textContent=err.message}
    finally{btn.disabled=false}
  }
  importer.querySelector('form').onsubmit=e=>{
    e.preventDefault()
    const values=Object.fromEntries(new FormData(e.target))
    send(importer,'survey',async()=>{
      const {file,datum,benchmark,before,after,limit,meaning,passport,measured,previous,reason,radius,...rest}=values
      const heights=meaning?{datum,benchmark,before,after,limit,confirmed:true,passport:passport?+passport:null,measured,
        previous:previous?+previous:null,radius:previous?radius:null,reason}:null
      const choices=Object.fromEntries(Array.from($('#matches').querySelectorAll('select'),s=>[s.dataset.key,s.value]))
      if(file.size>98304)throw Error('Максимальный размер файла — 96 КиБ')
      const bytes=new Uint8Array(await file.arrayBuffer())
      let binary=''
      for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.slice(i,i+8192))
      return {...rest,heights,choices,registration:newest().id,filename:file.name,content:btoa(binary),confirmed:rest.confirmed==='on'}
    })
  }
  approval.querySelector('form').onsubmit=e=>{
    e.preventDefault()
    const values=Object.fromEntries(new FormData(e.target))
    send(approval,'deviation',()=>({...values,survey:current.id,line:active.line,axis:vertical?'h':'xy'}))
  }
  const deltaView=$('#deltaView'),body=$('#deltaBody')
  $('#deltaClose').onclick=()=>deltaView.close()
  const gridObserver=new ResizeObserver(()=>{
    if(deltaView.open)body.querySelector('canvas')?.redraw()
  })
  deltaView.addEventListener('close',()=>gridObserver.disconnect())
  function start(title){
    gridObserver.disconnect()
    $('#deltaTitle').textContent=title
    body.replaceChildren()
    if(!deltaView.open)deltaView.showModal()
    deltaView.scrollTop=0
  }
  function facts(values){
    const cards=text(body,'div','')
    cards.className='facts'
    for(const [label,value,color] of values){
      const card=text(cards,'div','')
      text(card,'small',label)
      text(card,'b',value).style.color=color||'var(--ink)'
    }
  }
  function table(headers,rows,filename,extra=[],metadata=[]){
    const scroller=text(body,'div','')
    scroller.className='scroll'
    const t=text(scroller,'table','')
    const tr=t.createTHead().insertRow()
    for(const h of headers)text(tr,'th',h)
    const content=t.createTBody()
    for(const item of rows){
      const row=content.insertRow()
      for(const field of item.data)row.insertCell().textContent=field??'—'
      row.cells[1].style.color=item.color||'var(--ink)'
    }
    const cell=value=>{
      if(typeof value==='number')return String(value).replace('.',',')
      let s=String(value??'')
      if(/^\s*[=+@-]/.test(s))s="'"+s
      return '"'+s.replaceAll('"','""')+'"'
    }
    $('#deltaCsv').onclick=()=>downloadCsv(filename,[[...headers,...extra,...metadata.map(x=>x[0])],
      ...rows.map(x=>[...x.data,...x.extra,...metadata.map(m=>m[1])])].map(r=>r.map(cell).join(';')))
  }
  const clockLabel=v=>v==null?'—':fmt(v,4)
  const signed=v=>v==null?'—':(v>0?'+':'')+fmt(v,4)
  function proximity(host,report,p,select){
    const peers=report.proposals.map((pair,index)=>({pair,index})).filter(({pair})=>
      pair.method==='xy'&&(pair.before.line===p.before.line||pair.after.line===p.after.line))
    const strip=text(host,'div','')
    strip.className='candidateStrip'
    const plot=text(strip,'div','')
    plot.className='candidatePlot'
    const svg=(tag,attrs,parent=graph)=>{
      const element=document.createElementNS('http://www.w3.org/2000/svg',tag)
      for(const [key,value] of Object.entries(attrs))element.setAttribute(key,value)
      parent.append(element)
      return element
    }
    const graph=svg('svg',{viewBox:'0 0 220 208',role:'img','aria-label':'Смещения кандидатов по XY в пределах радиуса'},plot)
    const grid='#375064'
    svg('circle',{cx:110,cy:104,r:86,fill:'#143944',stroke:'#469d99','stroke-dasharray':'4 4'})
    svg('circle',{cx:110,cy:104,r:43,fill:'none',stroke:grid})
    svg('path',{d:'M 12 104 H 208 M 110 6 V 202',stroke:grid})
    svg('text',{x:200,y:97,fill:'#aec1d6'}).textContent='X'
    svg('text',{x:118,y:14,fill:'#aec1d6'}).textContent='Y'
    const legend=text(strip,'div','')
    text(legend,'small','Радиус поиска · '+fmt(report.radius,6)+' мм')
    const visible=peers.slice(0,40)
    if(!visible.some(x=>x.pair===p))visible.unshift(peers.find(x=>x.pair===p))
    for(const {pair:x,index} of visible){
      const on=x===p
      const color=on?'#56efd4':'#bfd0e1'
      const button=text(legend,'button',x.before.id+' → '+x.after.id)
      text(button,'strong',fmt(x.distance,4)+' мм')
      button.setAttribute('aria-pressed',String(on))
      button.onclick=()=>select(index)
      const u=110+86*x.dx/report.radius,v=104-86*x.dy/report.radius
      const group=svg('g',{cursor:'pointer'})
      group.onclick=()=>select(index)
      svg('title',{},group).textContent=button.textContent
      svg('line',{x1:110,y1:104,x2:u,y2:v,stroke:color,'stroke-width':on?2:1},group)
      svg('circle',{cx:u,cy:v,r:on?7:4,fill:color,stroke:'#091727','stroke-width':2},group)
      if(on)svg('circle',{cx:u,cy:v,r:11,stroke:color,fill:'none'},group)
    }
    svg('circle',{cx:110,cy:104,r:4,fill:'#ffa982','pointer-events':'none'})
    if(peers.length>visible.length)text(legend,'small','Остальные варианты доступны в списке сверху.')
    text(legend,'small','Векторы от прежнего положения к новому')
    text(legend,'p','ΔX '+signed(p.dx)+' мм　 ΔY '+signed(p.dy)+' мм')
  }
  function pairReview(report){
    if(!report.proposals?.length)return
    const box=text(body,'section','')
    box.className='pinReview'
    const names={accept:'Одна опора',reject:'Разные опоры',open:'Требует решения',blocked:'Уже выбрана другая пара'}
    const pending=report.pair_counts.open||0
    const top=text(box,'div','')
    text(top,'strong','Сопоставление опор')
    const pick=text(top,'select','')
    pick.setAttribute('aria-label','Пара опор')
    report.proposals.forEach((p,i)=>pick.add(new Option(p.before.id+' → '+p.after.id+' · '+(p.distance!=null?fmt(p.distance,4)+' мм · ':'')+(p.conflict?'Есть альтернативы':names[p.state]),i)))
    const ambiguous=report.proposals.findIndex(p=>p.conflict)
    pick.value=ambiguous>=0?ambiguous:Math.max(0,report.proposals.findIndex(p=>p.state==='open'))
    const content=text(box,'div','')
    const update=()=>{
      const p=report.proposals[+pick.value]
      content.replaceChildren()
      const band=text(content,'div','')
      band.className='pinBand'
      for(const [label,mark] of [['Было',p.before],['Стало',p.after]]){
        if(mark===p.after)text(band,'span','→')
        const side=text(band,'div','')
        text(side,'small',label+' · строка '+mark.line)
        text(side,'b',mark.id)
        text(side,'span','H '+clockLabel(mark.target)+' мм · ΔH '+signed(mark.delta)+' мм')
      }
      if(p.method==='xy'){
        proximity(content,report,p,i=>{pick.value=i;update()})
        text(content,'small','Путь CAD · '+p.before.handles[1]+' → '+p.after.handles[1]+' · Координаты после привязки.')
      }else text(content,'small','Путь до точки совпал в обеих редакциях.')
      if(p.conflict)text(content,'p','Есть альтернативы. Сравните все пары по ведомости.').style.color='var(--yellow)'
      if(p.state==='blocked')text(content,'p','Для смены пары отмените принятое решение.').style.color='var(--yellow)'
      text(content,'small',' Осталось проверить вариантов · '+pending)
      if(p.state!=='blocked'&&data.editor&&!current.outdated&&!current.vertical.outdated&&!data.preview){
        const form=text(content,'form','')
        const reason=text(form,'input','')
        reason.placeholder='Основание решения, документ или лист'
        reason.setAttribute('aria-label','Основание сопоставления')
        reason.maxLength=500;reason.required=true
        for(const v of p.state==='open'?['accept','reject']:['open']){
          const button=text(form,'button',v==='open'?'Отменить решение':names[v])
          button.type='submit';button.value=v
        }
        text(form,'output','').setAttribute('role','alert')
        form.onsubmit=e=>{
          e.preventDefault()
          if(!e.submitter)return
          send(form,'pair',()=>({survey:current.id,before:p.before.line,after:p.after.line,decision:e.submitter.value,
            expected:report.history.at(-1)?.id||0,reason:reason.value}))
        }
      }
    }
    pick.onchange=update;update()
    if(report.history.length){
      const log=text(box,'details','')
      text(log,'summary','История решений · '+report.history.length)
      for(const e of [...report.history].reverse()){
        text(log,'p',e.old+' → '+e.new+(e.distance!=null?' · '+fmt(e.distance,4)+' мм':'')+' · '+(e.decision==='open'?'Отмена':names[e.decision])+' · '+e.reason)
        text(log,'small',[e.actor,new Date(e.recorded_at).toLocaleString('ru-RU')].filter(Boolean).join(' · '))
      }
    }
  }
  function showRecheck(){
    const report=current.recheck,c=report.counts
    start('Повторная проверка высот')
    const mark=m=>m?'№ '+m.id+' · '+fmt(m.height_m,6)+' м':'без паспорта'
    text(body,'p',current.vertical.benchmark+'　/　Паспорт '+mark(report.before)+'　→　'+mark(report.after))
    text(body,'small','Каталоги № '+report.previous+' → № '+current.id+' · '+report.reason)
    if(current.outdated||current.vertical.outdated)text(body,'strong','Архив · '+(current.outdated||current.vertical.outdated)).style.color='var(--yellow)'
    const persistent=r=>r.after?.status==='exceeded'&&r.before?.status==='exceeded'
    facts([['Новые превышения',c.new||0,'var(--a)'],['Всё ещё вне допуска',report.rows.filter(persistent).length,'var(--a)'],
      ['Вернулись в допуск',c.resolved||0,'var(--b)'],
      ['Без пары',c.unpaired||0,'var(--yellow)'],['Нет отметок',c.missing||0]])
    const kinds={new:['Превышение','var(--a)'],resolved:['В допуске','var(--b)'],changed:['Изменение'],unpaired:['Без пары','var(--yellow)'],missing:['Нет отметки'],same:['Без изменений','var(--sub)']}
    const status={within:'В допуске',exceeded:'Превышение',unknown:'Нет допуска',invalid:'Ошибка',missing:'Нет отметки'}
    const result=r=>r.state==='new'?['Новое превышение','var(--a)']
      :r.state==='resolved'?['Вернулась в допуск','var(--b)']
      :persistent(r)?['Всё ещё вне допуска','var(--a)']
      :r.after?.status==='exceeded'&&r.state!=='unpaired'?['Превышение','var(--a)']
      :r.after?.status==='unknown'&&r.state!=='unpaired'?['Нет допуска','var(--yellow)']
      :kinds[r.state]
    const rank=r=>r.after?.status==='exceeded'&&r.state!=='new'&&r.state!=='unpaired'?0.5:Object.keys(kinds).indexOf(r.state)
    const rows=[...report.rows].sort((a,b)=>rank(a)-rank(b))
    pairReview(report)
    const graph=text(body,'div','')
    graph.className='repeatPlot'
    const changed=rows.filter(r=>r.change!=null&&r.state!=='same')
    const extent=Math.max(1,...changed.flatMap(r=>[r.before,r.after].flatMap(p=>[Math.abs(p.delta),p.limit||0])))
    for(const row of changed.slice(0,8)){
      const line=text(graph,'div','')
      text(line,'span',row.after.id)
      const scale=text(line,'div','')
      const at=n=>50+46*n/extent
      const x=at(row.before.delta),y=at(row.after.delta)
      if(row.after.limit!=null){
        const band=text(scale,'i','')
        band.style.left=at(-row.after.limit)+'%';band.style.width=at(row.after.limit)-at(-row.after.limit)+'%'
      }
      const link=text(scale,'em','')
      link.style.left=Math.min(x,y)+'%';link.style.width=Math.abs(x-y)+'%'
      text(scale,'span','').style.left=x+'%'
      const end=text(scale,'strong','')
      end.style.left=y+'%';end.style.background=result(row)[1]||'var(--ink)'
      text(line,'small',signed(row.before.delta)+' → '+signed(row.after.delta))
    }
    if(changed.length)text(body,'small','ΔH, мм · контур — было, заливка — стало. Полоса показывает новый допуск. Первые '+Math.min(8,changed.length)+' изменений.')
    table(['Точка','Результат','Было, мм','Стало, мм','Разница, мм','Допуск до','Допуск после','Строки CSV'],
      rows.map(r=>({data:[r.decision?r.before.id+' → '+r.after.id:(r.after||r.before).id,result(r)[0],r.before?.delta,r.after?.delta,r.change,
        r.before?.limit,r.after?.limit,(r.before?.line??'—')+' → '+(r.after?.line??'—')],color:result(r)[1],
        extra:[r.before?.handles.join(' → '),r.after?.handles.join(' → '),r.before?.target,r.after?.target,
          status[r.before?.status],status[r.after?.status],r.before?.measured,r.after?.measured,r.decision?.reason,r.decision?.actor,r.decision?.recorded_at,r.decision?.distance,report.radius]})),
      'Повторная проверка высот.csv',['Пути до','Пути после','H каталога до, мм','H каталога после, мм',
        'Статус до','Статус после','H точки до, мм','H точки после, мм','Основание пары','Решил','Когда','Расстояние XY, мм','Радиус поиска, мм'],
      [['Паспорт до',mark(report.before)],['Паспорт после',mark(report.after)],['Основание',report.reason],
       ['SHA-256 до',report.sha256],['SHA-256 после',current.sha256],['Перепроверить',current.outdated||current.vertical.outdated]])
  }
  $('#heightChanges').onclick=showRecheck
  function showGrids(index=0){
    const reg=newest(),g=reg.grids[index],a=g.before,b=g.after
    start('Изменения массива · XY')
    if(reg.outdated)text(body,'strong','Архив · '+reg.outdated).style.color='var(--yellow)'
    const choice=text(body,'select','')
    choice.setAttribute('aria-label','Путь массива')
    reg.grids.forEach((v,i)=>choice.add(new Option('Массив '+(i+1)+' · '+v.name,i)))
    choice.value=index;choice.onchange=()=>showGrids(+choice.value)
    const size=s=>s?s.rows+' × '+s.columns:'—'
    const pitch=(s,key)=>s?clockLabel(Math.hypot(...s[key])):'—'
    facts([['Ряды × столбцы',size(a)+' → '+size(b)],['Шаг ряда, мм',pitch(a,'row')+' → '+pitch(b,'row')],
      ['Шаг столбца, мм',pitch(a,'column')+' → '+pitch(b,'column')],['Поворот',g.angle==null?'—':signed(g.angle)+'°','var(--b)']])
    const shift=g.shift?'ΔX '+signed(g.shift[0])+' мм　 ΔY '+signed(g.shift[1])+' мм':'Нет общей вставки'
    text(body,'p','Перенос начала сетки · '+shift)
    const chart=text(body,'canvas','')
    chart.redraw=()=>{
      const W=chart.clientWidth||760,H=chart.clientHeight||260
      chart.width=2*W;chart.height=2*H
      const c=chart.getContext('2d')
      c.scale(2,2)
      const pts=g.cells.flatMap(p=>[p.before,p.after]).filter(Boolean)
      const xs=pts.map(p=>p[0]),ys=pts.map(p=>p[1])
      const x0=Math.min(...xs),y0=Math.min(...ys),width=Math.max(...xs)-x0,height=Math.max(...ys)-y0
      const k=Math.min((W-60)/(width||1),(H-64)/(height||1))
      const pixel=p=>[(p[0]-x0-width/2)*k+W/2,H/2-(p[1]-y0-height/2)*k]
      const path=(p,q,color)=>{
        c.strokeStyle=color;c.beginPath();c.moveTo(...pixel(p));c.lineTo(...pixel(q));c.stroke()
      }
      const cells=new Map(g.cells.map(x=>[[x.row,x.column].join(),x]))
      for(const [key,color] of [['before','#ffaa8040'],['after','#44ecd979']]){
        c.setLineDash(key==='before'?[4,4]:[])
        for(const cell of g.cells){
          if(!cell[key])continue
          for(const ref of [[cell.row+1,cell.column],[cell.row,cell.column+1]]){
            const end=cells.get(ref.join())?.[key]
            if(end)path(cell[key],end,color)
          }
        }
      }
      c.setLineDash([])
      c.font=W<450?'10px Segoe UI':'12px Segoe UI';c.textAlign='center'
      for(const cell of g.cells){
        if(cell.before&&cell.after)path(cell.before,cell.after,'#cfdeec99')
        for(const key of ['before','after']){
          if(!cell[key])continue
          const [x,y]=pixel(cell[key])
          c.beginPath();c.arc(x,y,g.cells.length>200?2:key==='before'?6:4,0,Math.PI*2)
          c.strokeStyle='#ffae87';c.fillStyle=cell.state==='added'?'#ffda7d':'#4fe6d0'
          if(key==='before')c.stroke();else c.fill()
          if(g.cells.length<=24&&(key==='after'||!cell.after)){
            c.fillStyle='#d5e6f4';c.fillText(cell.row+' · '+cell.column,x,y+(W<450&&cell.row===1?18:-14))
          }
        }
      }
    }
    chart.redraw()
    gridObserver.observe(chart)
    text(body,'small','Контур — было, бирюзовый — стало, жёлтый — добавлено. Локальный сдвиг рассчитан относительно ячейки после учёта шага, переноса и поворота.')
    const kinds={added:['Добавлена','var(--yellow)'],removed:['Удалена','var(--a)'],moved:['Сдвиг в ячейке','var(--a)'],same:['Без местного сдвига','var(--b)']}
    const delta=(v,i)=>v.before&&v.after?v.after[i]-v.before[i]:null
    const round=n=>n==null?null:+n.toFixed(5)
    table(['Ячейка','Точка','ΔX, мм','ΔY, мм','Лок. X, мм','Лок. Y, мм'],
      g.cells.map(v=>({data:[v.row+' · '+v.column,kinds[v.state][0],round(delta(v,0)),round(delta(v,1)),
        round(v.residual?.[0]),round(v.residual?.[1])],color:kinds[v.state][1],extra:[v.before?.[0],v.before?.[1],v.after?.[0],v.after?.[1]]})),
      'Изменения сетки.csv',['X до','Y до','X после','Y после'],[['Путь',g.name],['Перенос X',g.shift?.[0]],['Перенос Y',g.shift?.[1]],
        ['Поворот, °',g.angle],['Ряд до, мм',a&&Math.hypot(...a.row)],['Ряд после, мм',b&&Math.hypot(...b.row)],
        ['Столбец до, мм',a&&Math.hypot(...a.column)],['Столбец после, мм',b&&Math.hypot(...b.column)],
        ['ΔX ряда до',a?.row[0]],['ΔY ряда до',a?.row[1]],['ΔX ряда после',b?.row[0]],['ΔY ряда после',b?.row[1]],
        ['ΔX столбца до',a?.column[0]],['ΔY столбца до',a?.column[1]],['ΔX столбца после',b?.column[0]],['ΔY столбца после',b?.column[1]],
        ['Привязка',reg.id],['Было',reg.previous],['Стало',reg.version],['Архив',reg.outdated]])
  }
  $('#arrayChanges').onclick=()=>showGrids()
  $('#arrayChanges').hidden=data.preview||!newest()?.grids?.length
  if(!data.preview&&(query.has('survey')||(!data.editor&&data.surveys.length)))open(true,query.get('survey'))
  if(!data.preview&&query.has('grids')&&newest()?.grids?.length)showGrids()
  else if(query.has('recheck')&&current?.recheck)showRecheck()
}
surveyControls()
