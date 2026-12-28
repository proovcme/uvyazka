'use strict'
const $=s=>document.querySelector(s),data=JSON.parse($('#data').textContent),points=data.points
const canvas=$('canvas'),ctx=canvas.getContext('2d')
if(location.protocol==='http:'||location.protocol==='https:'){
  const url=new URL(location.href)
  url.searchParams.set('download','html')
  $('#download').href=url
  $('#download').hidden=false
}
const nested=points.filter(p=>p.path.length)
const additions=points.filter(p=>p.added)
let selected=additions[0]||points[0],subset='whole',shown=[],W,H,cx,cy,k,drag
const fmt=n=>n==null?'—':n.toLocaleString('ru-RU',{maximumFractionDigits:6})
const el=(node,tag,s)=>{const a=document.createElement(tag);a.textContent=s;node.append(a);return a}
$('#file').textContent=data.path+'　·　Единицы по чертежу — '+data.unit
$('#whole').textContent='Все точки · '+points.length
$('#blocks').textContent='Во вставках · '+nested.length
$('#blocks').disabled=!nested.length
$('#note').textContent='Координаты CAD. Система высот и назначение точек требуют проверки. Внешние ссылки не раскрыты. Пропущено записей и вставок · '+data.skipped+'.'
$('#hash').textContent=data.path+' · Снимок СОД № '+data.version+' · SHA-256 '+data.sha
if(data.earlier){
  const old=data.earlier
  $('#added').hidden=false
  $('#added').textContent='Новые пути · '+additions.length
  $('#added').disabled=!additions.length
  $('#comparison').hidden=false
  $('#comparison').textContent='Общих путей '+data.common+' · только в прежнем снимке '+data.removed+' · только в новом '+additions.length+
    '. Сравнены пути POINT. Новый путь может означать перенумерацию. Пропуски в прежнем снимке · '+old.skipped+'.'
  $('#hash').textContent+=' / Ранее · '+old.path+' · Снимок № '+old.version+' · SHA-256 '+old.sha
  el($('footer'),'b','◎ Новый путь').style.color='#ff967c'
}
const project=p=>[W/2+(p.xy[0]-cx)*k,H/2-(p.xy[1]-cy)*k]
function draw(){
  ctx.fillStyle='#0a1a2c';ctx.fillRect(0,0,W,H)
  ctx.strokeStyle='#193149';ctx.lineWidth=1
  const factor=10**Math.floor(Math.log10(95/k))
  const step=[1,2,5,10].find(v=>v*factor*k>=75)*factor
  const pitch=step*k
  ctx.beginPath()
  for(let i=(W/2-cx*k)%pitch;i<W;i+=pitch){ctx.moveTo(i,0);ctx.lineTo(i,H)}
  for(let i=(H/2+cy*k)%pitch;i<H;i+=pitch){ctx.moveTo(0,i);ctx.lineTo(W,i)}
  ctx.stroke()
  ctx.font='12px Segoe UI';ctx.fillStyle='#9bb2cb'
  ctx.fillText('Y ↑    X →',18,24);ctx.fillText('Шаг сетки · '+fmt(step),18,H-16)
  for(const p of shown){
    const [x,y]=project(p)
    if(x<0||y<0||x>W||y>H)continue
    ctx.fillStyle='#54dfc9aa'
    if(p.path.length)continue
    ctx.beginPath();ctx.arc(x,y,3,0,Math.PI*2);ctx.fill()
  }
  for(const p of shown){
    if(!p.path.length)continue
    const [x,y]=project(p)
    ctx.save();ctx.translate(x,y);ctx.rotate(Math.PI/4);ctx.fillStyle='#ffcb71';ctx.fillRect(-4,-4,8,8);ctx.restore()
    if(nested.length<20&&p!==selected&&p.z!=null){
      ctx.fillStyle='#ffdb96';ctx.fillText('Z '+fmt(p.z),x+11,y+4)
    }
  }
  if(data.earlier){
    ctx.strokeStyle='#ff967c';ctx.lineWidth=2
    for(const p of shown)if(p.added){
      const [x,y]=project(p)
      ctx.beginPath();ctx.arc(x,y,7,0,Math.PI*2);ctx.stroke()
    }
  }
  if(!selected)return
  const [x,y]=project(selected)
  ctx.strokeStyle='#fff';ctx.lineWidth=1.6
  ctx.beginPath();ctx.arc(x,y,11,0,Math.PI*2);ctx.stroke()
  const label=(selected.added?selected.id+' · ':'')+'Z '+fmt(selected.z),width=ctx.measureText(label).width+18
  const left=Math.max(2,Math.min(x-width/2,W-width-2)),top=y>45?y-42:y+18
  ctx.fillStyle='#ffcf80';ctx.fillRect(left,top,width,24);ctx.fillStyle='#11233b';ctx.fillText(label,left+9,top+16)
}
function fit(){
  W=canvas.clientWidth;H=canvas.clientHeight
  const d=Math.min(devicePixelRatio||1,2)
  canvas.width=W*d;canvas.height=H*d;ctx.setTransform(d,0,0,d,0,0)
  const list=shown.length?shown:points,x=list.map(p=>p.xy[0]),y=list.map(p=>p.xy[1])
  cx=(Math.min(...x)+Math.max(...x))/2;cy=(Math.min(...y)+Math.max(...y))/2
  k=Math.max(1e-12,Math.min((W-114)/(Math.max(...x)-Math.min(...x)||1),(H-96)/(Math.max(...y)-Math.min(...y)||1)))
  draw()
}
function choose(p,focus=false){
  selected=p
  $('#source').textContent=p?p.path.join(' / ')||'Пространство модели':''
  $('#name').textContent=p?p.id:'Нет совпадений'
  $('#coords').replaceChildren()
  if(p){
    for(const [i,n] of [...p.xy,p.z].entries()){
      const line=el($('#coords'),'div','')
      el(line,'span','XYZ'[i]);el(line,'b',fmt(n))
    }
    if(focus){cx=p.xy[0];cy=p.xy[1]}
  }
  const list=$('#list')
  list.replaceChildren()
  const batch=shown.slice(0,100)
  if(p&&!batch.includes(p))batch.unshift(p)
  for(const item of batch){
    const b=el(list,'button',(item.added?'◎ ':item.path.length?'◇ ':'')+item.id)
    b.setAttribute('aria-pressed',String(item===p))
    el(b,'small',(item.path.at(-1)||'Модель')+' · Z '+fmt(item.z))
    b.onclick=()=>{choose(item,true);list.querySelector('[aria-pressed=true]').focus({preventScroll:true})}
  }
  $('#count').textContent='В списке '+batch.length+' из '+shown.length+' · на плане '+shown.length
  draw()
}
function filter(){
  const q=$('#search').value.toLowerCase().trim()
  shown=({whole:points,blocks:nested,added:additions})[subset].filter(p=>(p.id+' '+p.path.join(' ')).toLowerCase().includes(q))
  for(const name of ['whole','blocks','added'])$('#'+name).setAttribute('aria-pressed',String(subset===name))
  fit();choose(shown.includes(selected)?selected:shown[0])
}
$('#search').oninput=filter
for(const name of ['whole','blocks','added'])$('#'+name).onclick=()=>{subset=name;$('#search').value='';filter()}
$('#fit').onclick=fit
canvas.onwheel=e=>{
  e.preventDefault()
  const next=Math.max(1e-12,Math.min(1e10,k*Math.exp(-e.deltaY*.0015)))
  cx+=(e.offsetX-W/2)*(1/k-1/next);cy-=(e.offsetY-H/2)*(1/k-1/next)
  k=next;draw()
}
canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);drag=[e.offsetX,e.offsetY,cx,cy]}
canvas.onpointermove=e=>{if(drag){cx=drag[2]-(e.offsetX-drag[0])/k;cy=drag[3]+(e.offsetY-drag[1])/k;draw()}}
canvas.onpointercancel=()=>{drag=null}
canvas.onpointerup=e=>{
  if(!drag)return
  if(Math.hypot(e.offsetX-drag[0],e.offsetY-drag[1])<4){
    let best=null,dist=16
    for(const p of shown){
      const [x,y]=project(p),v=Math.hypot(x-e.offsetX,y-e.offsetY)
      if(v<dist){best=p;dist=v}
    }
    if(best)choose(best)
  }
  drag=null
}
filter();new ResizeObserver(fit).observe(canvas)
