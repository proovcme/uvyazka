const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const norm = s=>String(s||'').trim().toLowerCase().replaceAll('ё','е');
const link = (url,title)=>`<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(title)} ↗</a>`;
const ids = p=>[p.object_id,...String(p.members||'').split(',').map(s=>s.trim()).filter(Boolean)];
const byId = rows=>new Map(rows.map(r=>[r.id,r]));
const group = (rows,key)=> {
  const groups = new Map();
  for(const item of rows){const name=key(item); if(!groups.has(name))groups.set(name,[]); groups.get(name).push(item)}
  return groups;
};

function companies(d) {
  const overlays=new Map(d['project-roles'].map(r=>[r.organization_id,r]));
  const firms=d.organizations.map(r=>{
    const v=overlays.get(r.id);
    return {...r,label:v?.name||r.name,brief:v?.role||r.area,group:v?.group||r.area||'Прочие',
      names:new Set([r.name,v?.name,...(v?.aliases||'').split('|')].filter(Boolean).map(norm)),persons:[]};
  });
  const unassigned={id:'',group:'Другие контакты',label:'Без привязки к организации',persons:[],names:new Set()};
  for(const [register,people] of [['contacts',d.contacts],['team',d.team],['participants',d.participants]]){
    for(const p of people){
      const f=firms.find(r=>r.names.has(norm(p.organization)))||unassigned;
      const words=norm(p.name).split(/\s+/);
      const old=f.persons.find(k=>words.length>=2&&words.slice(0,2).every(w=>norm(k.name).split(/\s+/).includes(w))
        && (!p.email||!k.email||norm(k.email)===norm(p.email)));
      const refs=p.id?[{register,id:p.id}]:[];
      if(old){
        if(p.role&&!old.roles.includes(p.role))old.roles.push(p.role);
        old.refs.push(...refs);old.email ||= p.email;old.phone ||= p.phone;old.function ||= p.function;
        continue;
      }
      f.persons.push({...p,register,refs,roles:[p.role].filter(Boolean)});
    }
  }
  if(unassigned.persons.length)firms.push(unassigned);
  return firms;
}

function drawing(host, pins, pdf, choose) {
  const first=pins[0];
  const [x,y,w,h]=String(first?.crop).split(',').map(Number);
  const [pw,ph]=String(first?.paper).split(',').map(Number);
  if(!first?.doc_id||![x,y,w,h,pw,ph].every(Number.isFinite)||w<=0||h<=0||x<0||y<0||x+w>pw||y+h>ph){
    host.innerHTML='<p class="dg-note">Нет проверенного листа. Выберите объект из списка и сверьте источник плана.</p>';
    return {};
  }
  host.innerHTML=`<div class="dg-canvas" tabindex="0" aria-label="Генплан. Для перемещения используйте стрелки, для масштаба плюс и минус">
    <div class="dg-paper" hidden><img alt="Генеральный план" draggable="false"></div>
    <p class="dg-note" role="status">Открываем чертёж…</p>
    <div class="dg-control"><button data-zoom="1.45" aria-label="Увеличить">+</button><button data-zoom="0.69" aria-label="Уменьшить">−</button><button data-zoom="0">Весь лист</button></div>
    <div class="dg-source">${link(pdf(first),first.sheet)}</div></div>`;
  const canvas=host.firstChild, paper=canvas.querySelector('.dg-paper'),img=paper.firstChild,notice=canvas.querySelector('.dg-note');
  img.style.cssText=`left:${-100*x/w}%;top:${-100*y/h}%;width:${100*pw/w}%;height:${100*ph/h}%`;
  img.onload=()=>{notice.remove();paper.hidden=false;paint()};
  img.onerror=()=>{notice.textContent='Не удалось открыть эту версию чертежа. Проверьте PDF и привязки.'};
  img.src=pdf(first,true);
  let zoom=1,tx=0,ty=0,drag=null,active='',show=new Set(pins);
  const markers=pins.map(pin=>{
    const button=document.createElement('button');
    button.type='button';button.className='dg-pin'; button.title=pin.position+' · '+pin.name;
    button.setAttribute('aria-label',button.title);
    button.style.left=pin.x+'%';button.style.top=pin.y+'%';button.textContent=pin.position;
    button.onclick=()=>choose(ids(pin).find(id=>id===active)||pin.object_id,true);
    paper.append(button);
    return {pin,button};
  });
  function paint(){
    const cw=canvas.clientWidth,ch=canvas.clientHeight;
    const scale=Math.min((cw-18)/w,(ch-24)/h)*zoom;
    const bw=w*scale,bh=h*scale;
    const clamp=(v,b)=>Math.max(-b,Math.min(v,b));
    tx=clamp(tx,Math.max(0,(bw-cw)/2+18));ty=clamp(ty,Math.max(0,(bh-ch)/2+18));
    Object.assign(paper.style,{width:bw+'px',height:bh+'px',left:((cw-bw)/2+tx)+'px',top:((ch-bh)/2+ty)+'px'});
    const placed=[];
    for(const {pin,button:b} of markers.slice().sort((a,b)=>Number(ids(b.pin).includes(active))-Number(ids(a.pin).includes(active)))){
      b.hidden=!show.has(pin);
      if(b.hidden)continue;
      const x=bw*pin.x/100,y=bh*pin.y/100;
      const half=Math.max(12,6+b.textContent.length*3.4);
      const near=placed.some(pt=>Math.abs(pt.x-x)<half+pt.half+2&&Math.abs(pt.y-y)<24);
      const selected=ids(pin).includes(active);
      b.classList.toggle('compact',near&&!selected);
      b.setAttribute('aria-pressed',String(selected));
      b.style.setProperty('--pin',pin.tone||(pin.stage==='Уточнить'||String(pin.stage).includes('ранее')?'#945113':'#124d66'));
      placed.push({x,y,half:near?4:half});
    }
  }
  function scaleBy(m,px=0,py=0){
    const old=zoom;zoom=m?Math.max(1,Math.min(10,zoom*m)):1;
    tx=zoom===1?0:px+(tx-px)*zoom/old;ty=zoom===1?0:py+(ty-py)*zoom/old;paint();
  }
  canvas.onwheel=e=>{e.preventDefault();const r=canvas.getBoundingClientRect();scaleBy(e.deltaY<0?1.18:1/1.18,e.clientX-r.left-r.width/2,e.clientY-r.top-r.height/2)};
  canvas.querySelectorAll('[data-zoom]').forEach(b=>b.onclick=()=>scaleBy(+b.dataset.zoom));
  canvas.onpointerdown=e=>{if(e.target.closest('button,a')||e.button)return;canvas.setPointerCapture(e.pointerId);drag=[e.clientX-tx,e.clientY-ty]};
  canvas.onpointermove=e=>{if(drag){tx=e.clientX-drag[0];ty=e.clientY-drag[1];paint()}};
  canvas.onlostpointercapture=canvas.onpointerup=canvas.onpointercancel=()=>{drag=null};
  canvas.onkeydown=e=>{
    if(['+','=','-','0'].includes(e.key))scaleBy(e.key==='0'?0:e.key==='-'?0.7:1.4);
    else if(e.key.startsWith('Arrow')){tx+=({'ArrowLeft':45,'ArrowRight':-45}[e.key]||0);ty+=({'ArrowUp':45,'ArrowDown':-45}[e.key]||0);paint()}
    else return;e.preventDefault();
  };
  const observer=new ResizeObserver(()=>{if(!canvas.isConnected)observer.disconnect();else paint()});
  observer.observe(canvas);
  return {update(rows,selected,focus){
    for(const {pin,button} of markers)if(pin.badge!=null){
      button.textContent=pin.badge;
      button.title=pin.name+' · моделей '+pin.badge;
      button.setAttribute('aria-label',button.title);
    }
    show=new Set(rows);active=selected;
    const p=rows.find(p=>ids(p).includes(selected));
    if(focus&&p){
      zoom=Math.max(2.4,zoom);
      const z=zoom*Math.min((canvas.clientWidth-18)/w,(canvas.clientHeight-24)/h);
      tx=(.5-p.x/100)*w*z;ty=(.5-p.y/100)*h*z;
    }
    paint()
  }};
}


const registry = async (project,action,args={})=>{
  const res=await fetch('/api/project-registers/'+action+'?'+new URLSearchParams({project_id:project,...args}));
  if(!res.ok)throw Error('Не удалось прочитать реестр.');
  return res.json();
};
const readCard=(project,register_id,row_id)=>registry(project,'record',{register_id,row_id});
const recordFields=(register,row)=>Object.fromEntries(register.fields.map((f,i)=>[f.id,row.cells[i]]));
const href=(project,view,args)=>'/?'+esc(new URLSearchParams({project,...args}))+'#'+view;
const cardLink=(p,register,record)=>href(p,'registers',{register,record});
const projectLink=(p,reg,id)=>reg==='objects'?href(p,'site-plan',{pick:id}):
  ['organizations','contacts','team'].includes(reg)?href(p,'participants',{pick:id}):cardLink(p,reg,id);
const day=s=>String(s||'').slice(0,10).replace(/^(\d{4})-(\d\d)-(\d\d)$/,'$3.$2.$1');
async function supportRows(project,id,check=true){
  if(check){
    const list=await registry(project,'list');
    if(!list.registers.some(r=>r.id===id))return new Map();
  }
  const rows=[];
  let offset=0;
  do{
    const res=await registry(project,'rows',{register_id:id,limit:100,offset});
    rows.push(...res.rows.map(r=>({...r,...recordFields(res.register,r)})));
    offset=res.next_offset;
  }while(offset);
  return byId(rows);
}
async function copiesFor(project){
  try{
    const list=await registry(project,'list');
    if(!list.registers.some(r=>r.id==='document-copies'))return new Map();
    const rows=await supportRows(project,'document-copies',false);
    return new Map([...rows].filter(([key,r])=>key===r.document_id&&r.doc_id&&r.extension==='.pdf'&&
      r.sha256&&!r.source_changed&&r.sources.some(s=>s.sha256===r.sha256&&s.path===r.source_path)));
  }catch{return new Map()}
}
const copyUrl=(project,r)=>'/api/pdf?'+new URLSearchParams({project_id:project,doc_id:r.doc_id,sha256:r.sha256});
const icons={
  mail:'M3 5h18v14H3z M3 6l9 7 9-7',
  task:'M5 4h14v16H5z M8 12l3 3 5-6',
  comment:'M4 4h16v13H9l-5 4z M8 9h8 M8 13h5',
  refresh:'M20 6v5h-5 M20 11a8 8 0 1 0-2 7',
  building:'M3 21h18M5 21V4h10v17m0-12h5v12M8 8h4m-4 4h4m-4 4h4',
  people:'M15 20v-1a6 6 0 0 0-12 0v1M9 10a4 4 0 1 0 0-8 4 4 0 1 0 0 8m7-7a4 4 0 0 1 0 7m2 3a6 6 0 0 1 3 6',
  file:'M6 3h8l5 5v13H5V3h1m8 0v6h5M9 13h6m-6 4h5',
  search:'M18 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 5 6',
  map:'M2 5l7-2 6 2 7-2v16l-7 2-6-2-7 2V5m7-2v16m6 2V5'
};
const icon=k=>`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${icons[k]}"/></svg>`;
const family=r=>r.schedule?'schedule':({
  'meeting-log':'meetings',protocols:'minutes','minutes-items':'points','cor-meeting-actions-pilot':'points',
  'project-comments':'comments','issue-history':'issues','object-origins':'origins',team:'people',contacts:'people','meeting-actions':'tasks',correspondence:'mail',objects:'sites',
  documents:'files',organizations:'firms','design-responsibilities':'design','design-materials':'design','sharepoint-sources':'sharepoint',
  'budget-execution':'money',budget:'money','bim-models':'models','coordination-review':'review',
  'documentation-coordination':'review','rd-cim-approval':'review','sarex-scope-review':'review',
  'project-roles':'skip','site-plan':'skip','document-copies':'skip'
})[r.register_id]||'other';
const sectionNames={people:'Люди',meetings:'Совещания',minutes:'Протоколы',points:'Пункты протоколов',files:'Документы',mail:'Переписка',tasks:'Поручения',comments:'Замечания',issues:'Выдача и проверка',sites:'Объекты',firms:'Организации',
  design:'Дизайн',models:'Модели',review:'Сверка',schedule:'Сроки',money:'Договоры и бюджет',origins:'Основания',sharepoint:'SharePoint',other:'Прочее'};
function regroup(rows){
  const sections=group(rows,family);
  sections.delete('skip');
  const files=sections.get('files');
  if(files)files.sort((a,b)=>roleOrder(a)-roleOrder(b)||a.name.localeCompare(b.name,'ru',{numeric:true}));
  return sections;
}
const roleTests=[/Выпустил\./,/Генпроектировщик\./,null,/Направил\./,/Адресат\./];
const roleOrder=r=>{
  const index=roleTests.findIndex(test=>test?.test(r.basis));
  return index===-1?2:index;
};
function entries(project,d,copies,tasks){
  const objects=byId(d.objects),firms=byId(d['project-roles'].map(f=>({...f,id:f.organization_id})));
  return (r)=>{
    const reg=r.register_id,id=r.row_id,kind=family(r),copy=reg==='documents'&&copies.get(id);
    const task=reg==='meeting-actions'&&tasks.get(id);
    const org=reg==='organizations'&&firms.get(id);
    const title=org?.name||(reg==='objects'&&objects.get(id)?.object)||r.name||r.register_title;
    const dates=r.schedule,info=dates?[day(dates.start),day(dates.finish),r.register_title].filter(Boolean).join(' · '):
      task?[task.owner||'Нет исполнителя',task.due?day(task.due):'Нет срока',task.status].join(' · '):kind==='files'&&roleOrder(r)===0?'Выпустил · '+r.basis.split('Выпустил. ').at(-1).split('.. ')[0]:r.basis;
    const target=reg==='object-origins'?cardLink(project,'documents',id):projectLink(project,reg,id);
    return `<article class="pc-entry"><div><a href="${target}">${esc(title)}</a>
      <small>${esc(info)}</small>${task?.next_action?`<details><summary>Следующее действие</summary><span>${esc(task.next_action)}</span></details>`:''}</div>
      ${copy?link(copyUrl(project,copy),'PDF'):kind==='tasks'?`<a href="${href(project,'work',{task:id})}">В работу ↗</a>`:''}</article>`;
  };
}
function linkedTabs(el,sections,render,overview,first='summary'){
  const keys=Object.keys(sectionNames).filter(k=>sections.get(k)?.length);
  let tab=first,limit=35;
  el.innerHTML=`<div class="pc-tabs"><button data-pane="summary">Обзор</button>${keys.map(k=>
    `<button data-pane="${k}">${sectionNames[k]} <b>${sections.get(k).length}</b></button>`).join('')}</div>
    <div class="pc-filter" hidden><label>${icon('search')}<input type="search" aria-label="Найти среди связей" placeholder="Поиск по названию и основанию"></label>
    <select aria-label="Роль организации"><option value="">Все роли</option><option value="0">Выпустила</option><option value="1">Генпроектировщик</option><option value="3">Отправитель</option><option value="4">Адресат</option><option value="2">Другие основания</option></select></div>
    <div class="pc-result"></div>`;
  const box=el.querySelector('.pc-result'),tools=el.querySelector('.pc-filter'),q=tools.querySelector('input'),role=tools.querySelector('select');
  const more=k=>`<button class="pc-more" data-pane="${k}">Все · ${sections.get(k)?.length||0} →</button>`;
  function paint(){
    tools.hidden=tab==='summary'||tab==='people'&&sections.get('people').length<8;
    role.hidden=tab!=='files'||!(sections.get(tab)||[]).some(r=>roleOrder(r)!==2);
    el.querySelectorAll('.pc-tabs button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.pane===tab)));
    if(tab==='summary'){box.innerHTML=overview(more);return}
    const result=(sections.get(tab)||[]).filter(r=>(role.hidden||!role.value||(role.value==='2'?roleOrder(r)===2:roleTests[Number(role.value)]?.test(r.basis)))&&
      norm([r.name,r.basis,r.register_title,r.search].join(' ')).includes(norm(q.value)));
    box.innerHTML=result.slice(0,limit).map(render).join('')||'<p class="pc-empty">Совпадений нет.</p>';
    if(result.length>limit)box.insertAdjacentHTML('beforeend',`<button class="pc-more" data-next>Ещё · ${result.length-limit}</button>`);
  }
  el.onclick=e=>{
    const b=e.target.closest('button');
    if(b?.dataset.pane){
      tab=b.dataset.pane;q.value=role.value='';limit=35;paint();box.scrollTop=0;
      if(el.closest('.pc-dialog')){
        const u=new URL(location.href);
        u.searchParams.set('connections',tab);history.replaceState(history.state,'',u);
        el.scrollTop=0;
      }
    }
    if(b?.hasAttribute('data-next')){limit+=35;paint()}
  };
  q.oninput=role.onchange=()=>{limit=35;paint()};
  paint();
}


function mountDirectory(host,project,d,firms){
  const pool=byId(firms),list=firms.flatMap(f=>f.persons.map((p,i)=>{
    const row={...p,key:p.id||f.id+'~'+i,firm:f};
    row.search=[p.name,p.email,p.phone,p.function,p.roles.join(' '),p.organization,f.label].filter(Boolean).join(' ');
    return row;
  }));
  const individuals=new Map(list.flatMap(p=>[p.key,...p.refs.map(r=>r.id)].map(k=>[k,p])));
  const relations=f=>(d.partners||[]).filter(([a,b])=>a===f.id||b===f.id)
    .map(([a,b,why])=>[pool.get(a===f.id?b:a),why]).filter(([o])=>o);
  const peers=f=>[...group(relations(f),([o])=>o.id).values()].map(rows=>{
    const reasons=[...new Set(rows.map(([,text])=>text))].sort((a,b)=>b.length-a.length);
    return [rows[0][0],reasons.filter((t,i)=>!reasons.slice(0,i).some(s=>s.includes(t))).join(' · ')];
  });
  const management=firms.filter(f=>f.id).sort((a,b)=>peers(b).length-peers(a).length);
  const root=management.find(f=>/^застройщик$/i.test(f.brief))||management.find(f=>f.group===firms[0]?.group)||management[0]||firms[0];
  if(!root){host.innerHTML='<p>В проекте ещё нет участников.</p>';return}
  const picked=new URL(location.href).searchParams.get('pick');
  let person=individuals.get(picked),firm=person?.firm||(picked===null?null:pool.get(picked))||root,mode='firms',seq=0;
  const taskData=supportRows(project,'meeting-actions').catch(()=>new Map()),copies=copiesFor(project);
  const staff=f=>list.filter(p=>p.firm===f);
  const avatar=p=>`<span class="pc-avatar">${esc(p.name.trim().split(/\s+/).slice(0,2).map(s=>s[0]).join(''))}</span>`;
  const short=p=>p?.roles.filter(Boolean)[0]||p?.function||'';
  const contact=p=>{
    const mail=String(p.email||'').trim();
    return `<article class="pc-person"><button data-person="${esc(p.key)}">${avatar(p)}<span><strong>${esc(p.name)}</strong>
      <small>${esc(p.roles.join(' · ')||p.function)}</small></span></button>
      ${p.phone?`<span>${esc(p.phone)}</span>`:''}${/^[\w.+-]+@[\w.-]+$/.test(mail)?`<a href="mailto:${esc(mail)}">${esc(mail)}</a>`:''}</article>`;
  };
  host.innerHTML=`<section class="pc"><aside class="pc-index"><div class="pc-switch">
    <button data-mode="firms">${icon('building')} Организации <b>${firms.filter(f=>f.id).length}</b></button>
    <button data-mode="people">${icon('people')} Люди <b>${list.length}</b></button></div>
    <label>${icon('search')}<input type="search" aria-label="Поиск по схеме" placeholder="Фамилия, компания, работа"></label>
    <button class="pc-all" data-management>${icon("building")} Схема управления</button><div class="pc-tree"></div></aside><div class="pc-main"></div></section>`;
  const tree=host.querySelector('.pc-tree'),main=host.querySelector('.pc-main'),q=host.querySelector('input');
  function index(){
    const query=norm(q.value);
    host.querySelectorAll('[data-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.mode===mode)));
    const people=list.filter(p=>norm(p.search).includes(query)).sort((a,b)=>a.name.localeCompare(b.name,'ru'));
    const roster=firms.filter(f=>!query||norm([f.label,f.name,f.function,f.group,f.brief,...f.names].join(' ')).includes(query)||people.some(p=>p.firm===f));
    const groups=group(roster,f=>f.group);
    const personRow=p=>`<button data-person="${esc(p.key)}" aria-pressed="${p===person}">${avatar(p)}<span>${esc(p.name)}<small>${esc(p.firm.label)} · ${esc(short(p))}</small></span></button>`;
    tree.innerHTML=((mode==='people'?people.map(personRow).join(''):
      (query&&people.length&&people.length<=10?`<h3>Люди</h3>${people.map(personRow).join('')}`:'')+
      [...groups].map(([key,rows])=>`<h3>${esc(key)} <b>${rows.length}</b></h3>${rows.map(f=>
        `<button data-firm="${esc(f.id)}" aria-pressed="${f===firm}"><span>${esc(f.label)}</span><b>${f.persons.length||''}</b></button>`).join('')}`).join('')))||
      '<p class="pc-empty">Совпадений нет.</p>';
  }

  function leadership(f){
    const rank=p=>/помощь на старте|бывший/i.test(short(p))?3:/руководитель проекта|директор проекта/i.test(short(p))?0:
      /генеральный директор|директор по строительству|гип|руководитель/i.test(short(p))?1:2;
    return staff(f).sort((a,b)=>rank(a)-rank(b));
  }
  async function managementView(){
    const current=++seq;
    const selected=management.filter(f=>f.group===root.group||/генподряд/i.test(f.brief));
    const score=f=>/технический заказчик/i.test(f.brief)?0:/генподряд/i.test(f.brief)?1:2;
    const ordered=[root,...selected.filter(f=>f!==root).sort((a,b)=>score(a)-score(b))];
    const mainLinks=peers(root).filter(([f])=>score(f)<2).sort(([a],[b])=>score(a)-score(b));
    const treeNode=f=>`<button data-firm="${esc(f.id)}"><small>${esc(f.brief)}</small><strong>${esc(f.label)}</strong></button>`;
    const chain=mainLinks.length===2?`<nav class="pc-chain" aria-label="Основные связи">
      ${treeNode(mainLinks[0][0])}<i title="${esc(mainLinks[0][1])}"></i>${treeNode(root)}<i title="${esc(mainLinks[1][1])}"></i>${treeNode(mainLinks[1][0])}
    </nav>`:'';
    main.innerHTML=`<header class="pc-head"><div><small>Участники</small><h2>Управление проектом</h2></div>
      <a href="${href(project,'site-plan',{})}">${icon('map')} Генплан ↗</a></header>${chain}
      <div class="pc-management" role="status">Загружаем документы участников…</div>`;
    main.scrollTop=0;
    const data=await Promise.allSettled(ordered.map(f=>readCard(project,'organizations',f.id)));
    if(seq!==current||!main.isConnected)return;
    main.querySelector('.pc-management').innerHTML=ordered.map((f,i)=>{
      const people=leadership(f),links=data[i].value?.related||[],docs=links.filter(r=>r.register_id==='documents');
      const proof=docs.find(r=>r.basis?.includes('Состав команды'))||docs.find(r=>r.basis?.includes('Основание карточки'))||docs.find(r=>roleOrder(r)===0)||docs[0];
      const related=peers(f).filter(([o])=>ordered.includes(o));
      return `<section class="pc-party"><div><button data-firm="${esc(f.id)}"><small>${esc(f.brief)}</small><strong>${esc(f.label)} →</strong></button>
        ${related.map(([o,why])=>`<button class="pc-peer" data-firm="${esc(o.id)}" title="${esc(why)}">↔ ${esc(o.label)}</button>`).join('')}</div>
        <div>${people.slice(0,2).map(p=>`<button data-person="${esc(p.key)}">${avatar(p)}<span>${esc(p.name)}<small>${esc(short(p))}</small></span></button>`).join('')||'<small>Контакт не указан</small>'}
        ${people.length>2?`<button class="pc-more" data-firm="${esc(f.id)}" data-show="people">Все контакты · ${people.length} →</button>`:''}</div>
        <div>${proof?`<a href="${cardLink(project,'documents',proof.row_id)}">${icon('file')} ${esc(proof.name)}</a>`:'<small>Нет связанных файлов</small>'}
        ${docs.length?`<button class="pc-more" data-firm="${esc(f.id)}" data-show="files">Документы · ${docs.length} →</button>`:''}
        ${data[i].status==='rejected'?'<small>Не удалось получить сведения</small>':''}</div></section>`;
    }).join('');
  }

  function diagram(){
    const priority=([o])=>/технический заказчик|генподряд|застройщик/i.test(o.brief)?0:o.group===root.group?1:2;
    const nodes=peers(firm).sort((a,b)=>priority(a)-priority(b));
    if(!nodes.length)return '';
    const node=([f,why])=>{
      const member=leadership(f)[0];
      return `<button data-firm="${esc(f.id)}" title="${esc(why)}"><strong>${esc(f.label)}</strong>
        <small>${esc(why)}</small>${member?`<span>${esc(member.name)}</span>`:''}</button>`;
    };
    return `<section class="pc-diagram"><h3>С кем работает ${esc(firm.label)}</h3>
      <div class="pc-branches">${nodes.slice(0,4).map(node).join('')}</div>
      ${nodes.length>4?`<details><summary>Ещё связей · ${nodes.length-4}</summary><div class="pc-branches">${nodes.slice(4).map(node).join('')}</div></details>`:''}</section>`;
  }
  async function show(first='summary'){
    const current=++seq, f=firm,p=person;
    const refs=p?p.refs:f.id?[{register:'organizations',id:f.id}]:[];
    main.innerHTML=`<header class="pc-head"><div><small>${esc(p?f.label:f.group)}</small>
      <h2>${esc(p?.name||f.label)}</h2><p>${esc(p?p.roles.join(' · '):f.brief)}</p></div>
      <div>${p?`<button data-firm="${esc(f.id)}">← ${esc(f.label)}</button>`:''}
      ${refs.map(ref=>`<a href="${cardLink(project,ref.register,ref.id)}">${ref.register==='contacts'?'Контакт':ref.register==='team'?'Команда':'Реестр'} ↗</a>`).join('')}</div></header>
      ${p?`<div class="pc-address">${contact(p)}<p>${esc(p.function||'')}</p></div>`:
        `<details class="pc-contract"><summary>Функции и договорные отношения</summary><strong>${esc(f.name)}</strong><p>${esc(f.function)}</p><p>${esc(f.contract)}</p><small>${esc(f.basis)}</small></details>`}
      <div class="pc-body"><p role="status">Загружаем связанные записи…</p></div>`;
    main.scrollTop=0;
    const results=await Promise.allSettled(refs.map(ref=>readCard(project,ref.register,ref.id)));
    if(current!==seq||!main.isConnected)return;
    const links=results.flatMap(r=>r.value?.related||[]);
    const rows=[...new Map(links.map(r=>[r.register_id+'|'+r.row_id,r])).values()];
    const sections=regroup(rows),roster=leadership(f);
    if(!p)sections.set('people',roster);else sections.delete('people');
    const [available,actions]=await Promise.all([copies,taskData]);
    if(current!==seq||!main.isConnected)return;
    const entry=entries(project,d,available,actions);
    const render=r=>r.firm?contact(r):entry(r);
    const preview=(key,n,more)=>{
      const arr=sections.get(key)||[];
      if(!arr.length)return '';
      return `<section><h3>${sectionNames[key]} · ${arr.length} ${arr.length>n?more(key):''}</h3>${arr.slice(0,n).map(render).join('')}</section>`;
    };
    const error=results.some(r=>r.status==='rejected');
    const overview=more=>`${error?'<p role="alert">Часть связей не загрузилась. Откройте карточку повторно.</p>':''}
      ${p?'':diagram()}<div class="pc-pair"><div>
      ${p?preview('tasks',4,more)||preview('firms',3,more):preview('people',4,more)||'<p class="pc-empty">Нет подтверждённых контактов.</p>'}
      ${preview('meetings',3,more)}${preview('sites',3,more)}${preview('design',2,more)}</div><div>
      ${preview('minutes',3,more)}${preview('points',2,more)}
      ${preview('files',3,more)||'<p class="pc-empty">Нет прямой связи с документами.</p>'}
      ${preview('sharepoint',3,more)}${preview('mail',3,more)}${p?'':preview('tasks',2,more)}${preview('comments',2,more)}${preview('money',2,more)}</div></div>`;
    linkedTabs(main.querySelector('.pc-body'),sections,render,overview,sections.get(first)?.length?first:'summary');
  }
  function choose(f,p,first){
    if(!f)return;
    person=p;firm=f;
    const url=new URL(location.href);
    url.searchParams.set('pick',p?.key||f.id);
    history.replaceState(history.state,'',url);
    host.querySelector('[data-management]').setAttribute('aria-pressed','false');
    index();show(first);
    if(matchMedia('(max-width:760px)').matches)main.scrollIntoView({block:'start'});
  }
  host.onclick=e=>{
    const b=e.target.closest('button');
    if(!b)return;
    if(b.dataset.mode){mode=b.dataset.mode;index();tree.scrollTop=0}
    if(b.hasAttribute('data-firm'))choose(pool.get(b.dataset.firm),null,b.dataset.show);
    if(b.hasAttribute('data-management')){
      const u=new URL(location.href);u.searchParams.set('pick','management');history.replaceState(history.state,'',u);
      resetDiagram();
      if(matchMedia('(max-width:760px)').matches)main.scrollIntoView({block:'start'});
    }
    if(b.dataset.person){const p=individuals.get(b.dataset.person);choose(p?.firm,p)}
  };
  q.oninput=()=>{index();tree.scrollTop=0};
  function resetDiagram(){
    person=undefined;firm=null;mode='firms';q.value='';
    host.querySelector('[data-management]').setAttribute('aria-pressed','true');
    index();tree.scrollTop=0;managementView();
  }
  if((!picked||picked==='management')&&firms.some(f=>f.group==='Управление')){
    resetDiagram();return;
  }
  index();show();
  const active=tree.querySelector('[aria-pressed=true]');
  if(active)tree.scrollTop=Math.max(0,active.offsetTop-90);
}


async function objectHub(parent,project,d,object){
  const node=parent.querySelector('.pc-hub');
  node.innerHTML='<button data-hub>Связи объекта →</button><dialog class="pc pc-dialog" aria-label="Связи объекта"></dialog>';
  const dialog=node.querySelector('dialog'),btn=node.querySelector('button');
  dialog.innerHTML=`<header class="pc-head"><div><small>Позиция ${esc(object.position||'уточняется')}</small><h2>${esc(object.object)}</h2></div>
    <button data-close>К генплану</button></header><div class="pc-body" role="status">Загружаем связи…</div>`;
  const body=dialog.querySelector('.pc-body');
  btn.onclick=()=>{
    const u=new URL(location.href);
    u.searchParams.set('connections','summary');history.replaceState(history.state,'',u);
    dialog.showModal();
  };
  dialog.querySelector('[data-close]').onclick=()=>dialog.close();
  node.onclick=e=>e.stopPropagation();
  try{
    const [data,copies,tasks]=await Promise.all([readCard(project,'objects',object.id),copiesFor(project),
      supportRows(project,'meeting-actions').catch(()=>new Map())]);
    if(!node.isConnected)return;
    const sections=regroup(data.related);
    const people=sections.get('people')||[];
    const unique=new Map(people.map(r=>[norm(r.name).split(' ').slice(0,2).sort().join(' '),r]));
    sections.set('people',[...unique.values()]);
    const total=k=>sections.get(k)?.length||0;
    btn.innerHTML=`<strong>Связи объекта →</strong><small>Поручения · ${total('tasks')}　Письма · ${total('mail')}　Люди · ${total('people')}</small>`;
    const render=entries(project,d,copies,tasks);
    const overview=more=>{
      const preview=k=>total(k)?`<section><h3>${sectionNames[k]} · ${total(k)} ${total(k)>4?more(k):''}</h3>
        ${sections.get(k).slice(0,4).map(render).join('')}</section>`:'';
      const library=parent.querySelector('.dg-library');
      const matrix=library.inventory;
      const sets=group((matrix||[]).filter(r=>r.section&&['ПД','РД','ИД'].includes(r.stage)),r=>r.section);
      const review=sets.size?`<details class="pc-balance"><summary>Комплектность по разделам · ${sets.size}</summary>
        <table><thead><tr><th>Раздел</th><th>ПД</th><th>РД</th><th>ИД</th></tr></thead>
        <tbody>${[...sets].sort(([a],[b])=>a.localeCompare(b,'ru')).map(([name,files])=>
          `<tr><th>${esc(name)}</th>${['ПД','РД','ИД'].map(stage=>`<td>${files.filter(r=>r.stage===stage).length||'·'}</td>`).join('')}</tr>`).join('')}</tbody></table>
        <small>Здесь учтены только файлы со стадией и разделом в реестре. Точка означает отсутствие привязки.</small></details>`:'';
      return `<p><a href="${href(project,'events',{event_object:object.id})}">Лента событий объекта →</a></p>
      <div class="pc-counts">${['pd','rd','id','models'].map(k=>{
        const item=categories.find(c=>c[0]===k);
        const count=matrix?.filter(item[2]).length;
        return `<button data-docgroup="${k}" ${count?'':'disabled'}>${item[1]} <b>${count??'…'}</b></button>`;
      }).join('')}</div>
      <small>Число привязанных файлов. Ноль означает, что связь пока не установлена.</small>${review}
      <div class="pc-pair"><div>${preview('tasks')}${preview('comments')}${preview('mail')}${preview('review')}${preview('money')}${preview('origins')}</div>
        <div>${preview('firms')}${preview('issues')}${preview('people')}${preview('design')}${preview('sharepoint')}${preview('schedule')}</div></div>`;
    };
    const initial=new URL(location.href).searchParams.get('connections');
    const update=(tab='summary')=>linkedTabs(body,sections,render,overview,tab);
    if(initial&&['summary',...sections.keys()].includes(initial)&&!dialog.open&&!new URL(location.href).searchParams.has('docs'))dialog.showModal();
    dialog.onclose=()=>{
      const u=new URL(location.href);
      u.searchParams.delete('connections');history.replaceState(history.state,'',u);
    };
    update(sections.get(initial)?.length?initial:'summary');
    parent.querySelector('.dg-library').addEventListener('inventory',()=>{
      if(body.querySelector('.pc-counts'))update();
    },{once:true});
    dialog.addEventListener('click',e=>{
      const key=e.target.closest('[data-docgroup]')?.dataset.docgroup;
      if(key){dialog.close();parent.querySelector(`.dg-library [data-kind="${key}"]`)?.click()}
    });
  }catch{body.innerHTML=`<p>Связи не загрузились. <a href="${cardLink(project,'objects',object.id)}">Карточка объекта ↗</a></p>`}
}

const partyKeys=[['issuer','Выпустил'],['general_designer','Генпроектировщик'],['sent_by','Направил'],['addressed_to','Получатель'],['work_release','В производство работ']];
function partyLine(project,row){
  const items=partyKeys.filter(([k])=>row[k]).map(([k,label])=>{
    const id=row[k+'_id'],name=esc(row[k]);
    return label+' '+(id?`<a class="pc-organization" href="${projectLink(project,'organizations',id)}">${name}</a>`:name);
  });
  return items.length?items.join(' · '):'Выпускающая организация не установлена';
}
// Compatibility for dashboards that predate the object library endpoint.
async function fillParties(project,list,items){
  const pending=items.filter(r=>r.register_id==='documents'&&!r.parties);
  async function load(){
    while(pending.length&&list.isConnected){
      const item=pending.shift();
      try{
        const data=await readCard(project,item.register_id,item.row_id);
        item.parties=recordFields(data.register,data.row);
        const el=list.querySelector('[data-parties="'+CSS.escape(item.row_id)+'"]');
        if(el)el.innerHTML=partyLine(project,item.parties);
      }catch{ /* The register link remains available. */ }
    }
  }
  await Promise.all([load(),load(),load()]);
}

function planSwitch(project,models,pick,combined=false){
  const scope=pick?{pick}:{};
  return `<nav class="mp-switch" aria-label="Режим генплана">
    <a data-objects href="${href(project,'site-plan',scope)}" ${!models?'aria-current="page"':''}>${icon('map')} Объекты</a>
    <a data-models href="${href(project,'site-plan',{...scope,mode:'models'})}" ${models&&!combined?'aria-current="page"':''}>
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M12 2 3 7v10l9 5 9-5V7zM3 7l9 5 9-5m-9 5v10"/></svg>3D-модели</a>
    ${window.uvTeam?'':`<a data-combined href="${href(project,'site-plan',{mode:'models',display:'combined'})}" ${combined?'aria-current="page"':''}>Сводный 3D</a>`}
  </nav>`;
}

export async function mount(host,project,view){
  if(view==='events')return mountEvents(host,project);
  const plan=view==='site-plan', url=new URL(location.href);
  host.innerHTML='<p role="status">Читаем карточки проекта…</p>';
  const models=plan&&url.searchParams.get('mode')==='models';
  const response=await fetch('/api/project-diagrams?'+new URLSearchParams({project_id:project,...(models?{section:'models'}:{})}));
  if(!response.ok)throw Error('Не удалось прочитать данные проекта.');
  const d=await response.json();if(!host.isConnected)return;
  const firms=companies(d), pins=d['site-plan'].filter(p=>[p.x,p.y].every(n=>Number.isFinite(n)&&n>=0&&n<=100));
  if(!plan)return mountDirectory(host,project,d,firms);
  const objects=byId(d.objects), zones=byId(d['design-responsibilities']), all=d.objects;
  const teams=byId(firms);
  const record=(reg,id,title)=>`<a href="/?${esc(new URLSearchParams({project,register:reg,record:id}))}#registers">${esc(title)} ↗</a>`;
  const pdf=(r,image=false)=>(image?'/api/page-image?':'/api/pdf?')+new URLSearchParams({project_id:project,doc_id:r.doc_id,sha256:r.sha256,page:r.page,detail:'plan'})+(image?'':'#page='+r.page);
  if(models)return mountPlanModels(host,project,d,pins,pdf,url);
  const related=(zone,k)=>d.links.filter(([z,t])=>z===zone&&k===t).map(l=>l[2]);
  const zoneList=(id,key)=>[...zones.values()].filter(z=>related(z.id,key).includes(id));
  const pinFor=id=>pins.find(p=>ids(p).includes(id));
  const groupOf=r=>r.stage||'Без этапа';
  const label=r=>r.object;
  const groups=[...new Set(all.map(groupOf))];
  const route=(v,k)=>'/?'+esc(new URLSearchParams({project,pick:k}))+'#'+v;
  const options=groups.map(s=>`<option value="${esc(s)}">${esc('Этап '+s)}</option>`).join('');
  host.innerHTML=`<section class="dg">
    ${planSwitch(project,false,url.searchParams.get('pick'))}
    <div class="dg-tools"><input type="search" aria-label="Поиск по схеме" placeholder="Номер, здание или вопрос">
    <select aria-label="Фильтр"><option value="">Все этапы</option>${options}<option value="_">Без позиции</option></select>
    <select data-gaps aria-label="Проверка прямых связей" title="Проверка прямых связей с карточкой объекта">
      <option value="">Все связи</option><option value="documents">Без документов</option>
      <option value="organizations">Без организаций</option><option value="people">Без контактов</option>
    </select><small data-gap-status role="status"></small>
    <button data-clear>Сбросить</button><a href="${href(project,'participants',{})}">Участники ↗</a></div>
    <div class="dg-grid"><div class="dg-main"></div><aside class="dg-side" aria-label="Сведения о выбранной позиции"></aside></div>
    <div class="dg-foot"></div></section>`;
  const get=sel=>host.querySelector(sel),main=get('.dg-main'),side=get('.dg-side'),q=get('input'),filter=get('select');

  const gaps=get('[data-gaps]'),status=get('[data-gap-status]');
  const checkKeys={documents:['documents'],organizations:['organizations'],people:['contacts','team']};
  let checking=false;
  const missing=(item,key)=>{
    if(!key||!d.object_links)return true;
    const refs=d.object_links[item.id]||[];
    return !checkKeys[key].some(kind=>refs.includes(kind));
  };
  function updateTotals(){
    if(!d.object_links)return;
    for(const option of [...gaps.options].slice(1)){
      const n=all.filter(o=>missing(o,option.value)).length;
      option.textContent=option.textContent.split(' · ')[0]+' · '+n;
    }
  }
  async function applyGap(){
    if(checking)return;
    if(gaps.value&&!d.object_links){
      // A server started before this UI was updated has no summary. Read only on request.
      checking=true;
      const snapshot=Object.create(null),queue=[...all];
      async function worker(){
        while(queue.length&&host.isConnected){
          const item=queue.shift(),data=await readCard(project,'objects',item.id);
          snapshot[item.id]=[...new Set(data.related.map(r=>r.register_id))];
          status.textContent=`Проверено ${Object.keys(snapshot).length} из ${all.length}`;
        }
      }
      const result=await Promise.allSettled([worker(),worker(),worker()]);
      checking=false;
      if(!host.isConnected)return;
      if(result.some(r=>r.status==='rejected')){
        status.textContent='Не удалось проверить все связи. Повторите выбор.';
        gaps.value='';
      }else{
        d.object_links=snapshot;
        status.textContent='';updateTotals();
      }
    }
    choose(null,false);
  }
  updateTotals();
  gaps.onchange=applyGap;

  let active=all.find(r=>r.id&&r.id===url.searchParams.get('pick')), matches=all;
  const chart=drawing(main,pins,pdf,choose);
  const person=p=>{
    const mail=String(p.email||'').trim();
    return `<div class="dg-person"><strong>${p.id?`<a href="${route('participants',p.id)}">${esc(p.name)} ↗</a>`:esc(p.name)}</strong>
      <small>${esc((p.roles||[p.role]).join(' · '))}</small>
      ${/^[\w.+-]+@[\w.-]+$/.test(mail)?`<a href="mailto:${esc(mail)}">${esc(mail)}</a>`:''}</div>`;
  };
  function details(r){
    const pin=pinFor(r.id);
    const topics=zoneList(r.id,'objects');
    const jobs=(d.assignments||[]).filter(pair=>pair[0]===r.id).map(([obj,org,text])=>{
      const peer=teams.get(org);
      if(!peer)return '';
      return `<div class="dg-person"><a href="${route('participants',peer.id)}">${esc(peer.label)} ↗</a><small>${esc(text)}</small></div>`;
    }).join('');
    const contacts=new Set(topics.flatMap(z=>related(z.id,'contacts')));
    const members=pin?ids(pin).map(id=>objects.get(id)).filter(b=>b&&b!==r):[];
    const heading=(pin?'Поз. '+pin.position+' · ':'')+'Этап '+groupOf(r);
    return `<button data-back>← Все результаты (${matches.length})</button>
      <small>${esc(heading)}</small><h2>${esc(label(r))}</h2>
      ${r.id?record('objects',r.id,'Открыть карточку'):''}
      ${members.length?`<details class="dg-members"><summary>В составе позиции · ${members.length+1}</summary>${members.map(b=>`<button data-choose="${esc(b.id)}">${esc(b.object)}</button>`).join('')}</details>`:''}
      <div class="pc-hub"></div><section class="dg-library" aria-label="Документация объекта"></section>
      ${!pin?'<p class="dg-warning">Позиция на этом листе не подтверждена.</p>':''}
      <p>${esc(r.package)}</p>
      <small>${esc(r.status)}</small>
      ${jobs?`<details class="dg-jobs" open><summary>Участники по объекту</summary>${jobs}</details>`:''}
      ${topics.length?`<h3>Дизайн · ${topics.length}</h3>${topics.map(z=>{
        const docs=related(z.id,'design-materials'),orgs=related(z.id,'organizations');
        const references=d['design-materials'].filter(m=>docs.includes(m.id)).map(m=>m.doc_id?link(pdf(m),m.name):/^https:\/\/[^\s]+$/i.test(m.url)?link(m.url,m.name):record('design-materials',m.id,m.name));
        return `<details><summary>${esc(z.zone)}</summary><p>${esc(z.sketch)}</p><p>${esc(z.work)}</p><p><strong>${esc(z.action)}</strong></p>
          ${firms.filter(k=>orgs.includes(k.id)).map(k=>`<a href="${route('participants',k.id)}">${esc(k.label)}</a>`).join('')}
          ${references.join('')}${record('design-responsibilities',z.id,'Все основания')}</details>`;
      }).join('')}`:''}
      ${contacts.size?'<h3>Контакты по АИ</h3>'+d.contacts.filter(c=>contacts.has(c.id)).map(c=>person({...c,register:'contacts'})).join(''):''}`;
  }
  function selectList(){
    const frag=matches.map(r=>`<button class="dg-item" data-choose="${esc(r.id)}">
      <b>${esc(pinFor(r.id)?.position||'·')}</b><span>${esc(label(r))}<small>${esc(pinFor(r.id)?'Этап '+r.stage:'Без привязки')}</small></span></button>`).join('');
    side.innerHTML=active?details(active):`<h3>Объекты · ${matches.length}</h3>${frag||'<p>Совпадений нет. Измените поиск или фильтр.</p>'}`;
    if(active){
      objectHub(side,project,d,active);
      mountLibrary(side.querySelector('.dg-library'),project,active,d.object_library);
    }
    side.scrollTop=0;
  }
  function draw(focus=false){
    const query=norm(q.value);
    matches=all.filter(r=>missing(r,gaps.value)&&(!filter.value||(filter.value==='_'?!pinFor(r.id):groupOf(r)===filter.value))&&(
      !query||norm([label(r),r.position,pinFor(r.id)?.position,r.name,r.function,r.brief,r.group,r.aliases,
        (d.assignments||[]).filter(job=>job[0]===r.id).map(([o,f])=>teams.get(f)?.label).join(' '),
        zoneList(r.id,'objects').map(z=>z.zone).join(' ')].join(' ')).includes(query)));
    if(active&&!matches.includes(active))active=null;
    {
      const visible=pins.filter(p=>ids(p).some(id=>matches.includes(objects.get(id))));
      chart.update?.(visible,active?.id,focus);
      get('.dg-foot').textContent=`Позиций на плане: ${visible.length}   ·   Карточек без привязки: ${matches.filter(r=>!pinFor(r.id)).length}.   Охра обозначает прежнюю или уточняемую позицию. Точки раскрываются при увеличении.`;
    }
    selectList();
  }
  function choose(id,focus){
    active=all.find(r=>r.id===id);
    get('.mp-switch a[data-models]').href='/?'+new URLSearchParams({project,mode:'models',...(active?{pick:active.id}:{})})+'#site-plan';
    if(active&&!matches.includes(active)){q.value='';filter.value='';gaps.value=''}
    const loc=new URL(location.href);
    loc.searchParams.delete('docs');loc.searchParams.delete('connections');
    if(gaps.value)loc.searchParams.set('gap',gaps.value);else loc.searchParams.delete('gap');
    if(active?.id)loc.searchParams.set('pick',active.id);else loc.searchParams.delete('pick');
    history.replaceState(history.state,'',loc);
    draw(focus);
    if(active&&matchMedia('(max-width:760px)').matches)side.scrollIntoView({block:'nearest'});
  }
  host.onclick=e=>{
    const b=e.target.closest('button');
    if(!b)return;
    if(b.hasAttribute('data-choose')){
      choose(b.dataset.choose,true);

    }
    if(b.hasAttribute('data-back'))choose(null,false);
    if(b.hasAttribute('data-clear')){status.textContent='';gaps.value=filter.value=q.value='';choose(null,false);main.querySelector('[data-zoom="0"]')?.click()}
  };
  q.oninput=filter.onchange=()=>{choose(null,false);main.scrollTop=0};
  const initialGap=url.searchParams.get('gap');
  if(Object.hasOwn(checkKeys,initialGap))gaps.value=initialGap;
  if(gaps.value&&!d.object_links){
    const target=active;
    await applyGap();
    if(target&&host.isConnected&&matches.includes(target))choose(target.id,true);
  }else draw(Boolean(active));
}

// In a dashboard already running during a package update, read the existing paged API.
async function pagedLibrary(host,scope,objectId){
  const read=async(path,args)=>{
    const response=await fetch('/api/project-registers/'+path+'?'+params({...scope,...args}));
    if(!response.ok)throw Error();
    return response.json();
  };
  const page=offset=>read('object-documents',{object_id:objectId,offset});
  const [first,object]=await Promise.all([page(0),read('record',{register_id:'objects',row_id:objectId})]);
  const models=new Set(object.related.filter(r=>r.register_id==='bim-models').map(r=>r.row_id));
  const items=first.items;
  const states=new Map();
  function checkPdf(r){
    if(!states.has(r.doc_id)){
      const request=fetch('/api/source?'+params({...scope,doc_id:r.doc_id,sha256:r.sha256,page:r.review_pages?.[0]||1}))
        .then(response=>response.ok?response.json():null).then(data=>data?.freshness?.status).catch(()=>null);
      states.set(r.doc_id,request);
    }
    return states.get(r.doc_id);
  }
  if(first.total>100&&first.counts.text_indexed&&host.isConnected){
    const preview=await read('object-documents',{object_id:objectId,status:'text_indexed'});
    const ready=preview.items.filter(r=>r.extension==='.pdf'&&r.doc_id&&r.sha256).slice(0,6);
    const urls=await Promise.all(ready.map(async r=>(await checkPdf(r))==='snapshot_metadata_matches'?
      link('/api/pdf?'+params({...scope,doc_id:r.doc_id,sha256:r.sha256}),r.name):''));
    if(host.isConnected&&urls.some(Boolean))host.insertAdjacentHTML('beforeend',
      '<div class="lib-quick"><small>Быстрый доступ · PDF</small>'+urls.filter(Boolean).slice(0,3).join('')+'</div>');
  }
  if(first.next_offset){
    for(let i=first.next_offset;i<first.total;i+=first.next_offset*3){
      if(!host.isConnected)return [];
      host.querySelector('[role=status]').textContent='Загружено '+i+' из '+first.total;
      const pages=await Promise.all([0,1,2].map(n=>i+n*first.next_offset).filter(o=>o<first.total).map(page));
      for(const rows of pages)items.push(...rows.items);
    }
  }
  for(const item of items){
    item.format=(item.name.match(/\.([^./]+)$/)?.[1]||'').toUpperCase();
    if(models.has(item.row_id))item.model_id=item.row_id;
  }
  const pdfs=items.filter(r=>r.extension==='.pdf'&&r.doc_id&&r.sha256&&r.index_status==='text_indexed');
  for(let i=0;i<pdfs.length&&host.isConnected;i+=4){
    await Promise.all(pdfs.slice(i,i+4).map(async r=>{
      const state=await checkPdf(r);
      if(state==='snapshot_metadata_matches')r.pdf='original';
      else if(state)r.textOnly=true;
    }));
  }
  return items;
}

// Files are fetched for one object. Keep the drawing and selection mounted behind the list.
const clean = value => String(value||'').toLocaleLowerCase('ru').replaceAll('ё','е');
const kind = file => {
  if(file.stage)return file.stage;
  // A literal stage in a filename is a navigation hint only.
  return file.name.match(/(?:^|[\s_])(ПД|РД|ИД)(?=[\s_.]|$)/u)?.[1]||'';
};
const categories = [
  ['all','Все',()=>true],
  ['pd','ПД',r=>kind(r)==='ПД'],
  ['rd','РД',r=>kind(r)==='РД'],
  ['id','ИД',r=>kind(r)==='ИД'],
  ['models','Модели',r=>Boolean(r.model_id)],
  ['review','Из сверок',r=>Boolean(r.linked_by_review||r.review_pages)],
  ['pdf','Открыть PDF',r=>Boolean(r.pdf)],
  ['other','Без стадии',r=>!kind(r)]
];
const params = args => new URLSearchParams(args).toString();

async function mountLibrary(host,project,object,current){
  const scope={project_id:project}, objectId=object.id;
  const path='/api/project-registers/object-library?'+params({...scope,object_id:objectId});
  const archive=window.uvTeam?'/?'+params({project,register:'documents'})+'#registers'
    :'/?'+params({project,search_query:object.object})+'#search';
  const fallback=`<a href="${esc(archive)}">${window.uvTeam?'Архив документов':'Искать в архиве'} ↗</a>`;
  host.innerHTML='<h3>Документация</h3><small role="status">Ищем связанные файлы…</small>';
  let items;
  try {
    if(current){
      const response=await fetch(path);
      if(!response.ok)throw Error();
      items=(await response.json()).items;
    }else items=await pagedLibrary(host,scope,objectId);
  }catch{
    if(!host.isConnected)return;
    host.innerHTML='<p role="alert">Не удалось загрузить документы.</p><button>Повторить</button>';
    host.querySelector('button').onclick=()=>mountLibrary(host,project,object,current);
    return;
  }
  if(!host.isConnected)return;
  const copies=await copiesFor(project);
  if(!host.isConnected)return;
  for(const item of items){
    const copy=item.register_id==='documents'&&copies.get(item.row_id);
    if(copy&&!item.pdf&&item.index_status!=='source_changed')Object.assign(item,{
      pdf:'mirror',doc_id:copy.doc_id,sha256:copy.sha256,source_page:1,textOnly:false
    });
  }
  host.inventory=items;host.dispatchEvent(new Event('inventory'));
  if(!items.length){
    host.innerHTML=`<h3>Документация</h3><p>К объекту пока не привязали документы.</p>${fallback}`;
    return;
  }

  const rank = r=> (r.pdf?0:10)+(r.review_pages||r.linked_by_review?0:1)+
    ({'ПД':0,'РД':2,'ИД':4}[kind(r)]??6);
  items.sort((a,b)=>rank(a)-rank(b)||a.name.localeCompare(b.name,'ru',{numeric:true}));
  const groups=categories.map(([id,text,test])=>({id,text,test,count:items.filter(test).length})).filter(c=>c.count);
  const pdfUrl=(r,page=r.source_page)=>{
    const base=r.doc_id?'/api/pdf?'+params({...scope,doc_id:r.doc_id,sha256:r.sha256}):
      '/api/project-registers/pinned-pdf?'+params({...scope,register_id:r.register_id,row_id:r.row_id,sha256:r.pinned_sha256});
    return base+(Number.isInteger(page)&&page>0?'#page='+page:'');
  };
  const entry=(reg,id)=>'/?'+params({project,register:reg,record:id})+'#registers';
  const link=(href,text,title='')=>`<a target="_blank" rel="noopener noreferrer" href="${esc(href)}" title="${esc(title||text)}">${esc(text)} ↗</a>`;
  const tab=c=>`<button type="button" data-kind="${c.id}">${c.text} <b>${c.count}</b></button>`;
  const quick=items.filter(r=>r.pdf).slice(0,3);
  host.innerHTML=`<button type="button" data-kind="all" class="lib-open">Документация · ${items.length} <span>→</span></button>
    <div class="lib-tabs">${groups.filter(c=>!['all','other'].includes(c.id)).map(tab).join('')}</div>
    ${quick.length?`<div class="lib-quick"><small>Быстрый доступ · PDF</small>${quick.map(r=>link(pdfUrl(r),r.name,r.relative_path)).join('')}</div>`:
      '<small>Для просмотра доступны карточки и пути к источникам.</small>'}
    <dialog class="lib-dialog" aria-labelledby="lib-title">
      <header><div><small>Документация объекта</small><h2 id="lib-title">${esc(object.object)}</h2></div>
        <button type="button" data-close>К генплану</button></header>
      <div class="lib-tabs" role="group" aria-label="Группа документов">${groups.map(tab).join('')}</div>
      <div class="lib-fields">
        <input type="search" aria-label="Поиск по документам" placeholder="Название, шифр или папка">
        <select aria-label="Раздел"></select><select aria-label="Формат"></select>
        <button type="button" data-reset>Сбросить</button>
      </div>
      <div class="lib-status"><span role="status"></span>${fallback}</div>
      <div class="lib-list" tabindex="0" aria-label="Список документов"></div>
      <footer>Группы могут пересекаться. Версию PDF сверяем при открытии. Утверждение проверяйте по карточке.</footer>
    </dialog>`;

  const dialog=host.querySelector('dialog'), get=sel=>dialog.querySelector(sel);
  const search=get('input'),[section,format]=dialog.querySelectorAll('select'),list=get('.lib-list');
  const fill=(el,name,values)=>{
    const old=el.value;
    el.replaceChildren(new Option(name,''));
    for(const val of [...new Set(values.filter(Boolean))].sort((a,b)=>a.localeCompare(b,'ru',{numeric:true})))el.add(new Option(val,val));
    if(old&&values.includes(old))el.value=old;
  };
  const pageSize=30;
  let group=groups[0], matches=[], shown=0;
  function row(r){
    const folder=r.relative_path?.split('/').slice(0,-1).slice(-3).join(' / ');
    const name=r.name;
    const record=r.register_id?entry(r.register_id,r.row_id):'';
    const title=r.pdf?link(pdfUrl(r),name,r.relative_path):record?link(record,name,r.relative_path):esc(name);
    const meta=[r.stage||(kind(r)?kind(r)+' по имени файла':''),r.section,r.format,
      r.designation&&!name.includes(r.designation)?r.designation:'',
      r.pdf==='mirror'?'Копия':null,r.linked_by_review||r.review_pages?'Из сверки':null];
    const warning=r.scope_status&&r.scope_status!=='Привязано'?r.scope_status:'';
    const version=r.index_status==='source_changed'?'Версия изменилась':r.format==='PDF'&&!r.pdf?
      r.sha256||r.pinned_sha256?'Файл недоступен':'Версия PDF не сверена':'';
    const pages=r.textOnly&&r.review_pages?.length?`<div class="lib-pages">Текст сверки · стр. ${r.review_pages.map(n=>`<button data-text-page="${n}" data-doc="${esc(r.doc_id)}" data-hash="${esc(r.sha256)}">${n}</button>`).join(' ')}</div>`:r.pdf&&r.review_pages?.length?`<div class="lib-pages">Стр. ${r.review_pages.map(n=>link(pdfUrl(r,n),n,'Страница '+n)).join(' ')}</div>`:'';
    return `<article><div><small>${esc(meta.filter(Boolean).join(' · '))}</small><div class="lib-name">${title}</div>
      ${r.register_id==='documents'?`<small data-parties="${esc(r.row_id)}">${r.parties?partyLine(project,r.parties):'Организации в карточке документа'}</small>`:''}
      ${folder?`<small title="${esc(r.relative_path)}">${esc(folder)}</small>`:''}
      ${warning||version?`<small class="lib-alert">${esc([warning,version].filter(Boolean).join(' · '))}</small>`:''}
      ${pages}</div><div class="lib-links">
      ${r.pdf?link(pdfUrl(r),'PDF'):''}
      ${r.model_id?link(entry('bim-models',r.model_id),'Модель'):''}
      ${record&&r.register_id!=='bim-models'?link(record,'Карточка'):''}
      ${r.relative_path?`<button type="button" data-path="${esc(r.relative_path)}">Путь</button>`:''}
      </div></article>`;
  }
  function more(){
    list.querySelector('[data-more]')?.remove();
    const next=matches.slice(shown,shown+pageSize);
    shown+=next.length;
    list.insertAdjacentHTML('beforeend',next.map(row).join('')+(shown<matches.length?
      `<button type="button" data-more>Показать ещё · осталось ${matches.length-shown}</button>`:''));
    if(!current)fillParties(project,list,next);
  }
  function filter(){
    const terms=clean(search.value).trim().split(/\s+/);
    const source=items.filter(group.test);
    fill(section,'Все разделы',source.map(r=>r.section));
    fill(format,'Все форматы',source.filter(r=>!section.value||r.section===section.value).map(r=>r.format));
    matches=source.filter(r=>(!section.value||section.value===r.section)&&(!format.value||format.value===r.format)
      &&terms.every(t=>clean([r.name,r.designation,r.relative_path,r.section,r.format,kind(r)].join(' ')).includes(t)));
    get('[role=status]').textContent=`Найдено ${matches.length} из ${items.length}`;
    list.innerHTML=matches.length?'':'<p>Совпадений нет. Измените поиск или сбросьте фильтры.</p>';
    shown=0;more();list.scrollTop=0;
  }
  function open(id){
    group=groups.find(c=>c.id===id)||groups[0];
    const url=new URL(location.href);
    url.searchParams.set('docs',group.id);history.replaceState(history.state,'',url);
    dialog.querySelectorAll('[data-kind]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.kind===group.id)));
    section.value=format.value='';
    filter();
    if(!dialog.open)dialog.showModal();
  }
  dialog.onclose=()=>{
    if(!host.isConnected)return;
    const url=new URL(location.href);
    url.searchParams.delete('docs');history.replaceState(history.state,'',url);
    search.value='';
  };
  host.onclick=e=>{
    const button=e.target.closest('button');
    if(!button)return;
    e.stopPropagation();
    if(button.dataset.kind)open(button.dataset.kind);
    if(button.hasAttribute('data-close'))dialog.close();
    if(button.hasAttribute('data-reset')){search.value='';open('all')}
    if(button.hasAttribute('data-more'))more();
    if(button.dataset.textPage){
      const article=button.closest('article');
      let text=article.querySelector('pre');
      if(text?.dataset.page===button.dataset.textPage){text.remove();return}
      text?.remove();text=document.createElement('pre');article.append(text);
      text.dataset.page=button.dataset.textPage;text.textContent='Читаем страницу…';
      const url='/api/source?'+params({...scope,doc_id:button.dataset.doc,sha256:button.dataset.hash,page:button.dataset.textPage});
      fetch(url).then(r=>r.ok?r.json():Promise.reject()).then(data=>{
        text.textContent='Сохранённый текст · стр. '+data.page_number+'\n'+(data.text||'Текст не извлечён.')+(data.next_offset?'\nПоказано начало страницы.':'');
      }).catch(()=>text.textContent='Не удалось прочитать страницу.');
    }
    if(button.hasAttribute('data-path')){
      const article=button.closest('article');
      let path=article.querySelector('code');
      if(!path){
        path=document.createElement('code');path.textContent=button.dataset.path;article.append(path);
      }else path.hidden=!path.hidden;
      button.setAttribute('aria-expanded',String(!path.hidden));
    }
  };
  search.oninput=section.onchange=format.onchange=filter;
  const start=new URL(location.href).searchParams.get('docs');
  if(start)open(start);
}

const eventTypes={
  all:'Все события',tasks:'Поручения',mail:'Письма',files:'Документы',comments:'Замечания',notes:'Обсуждение'
};
const eventStatus={open:'В работе',waiting:'Ждём ответ',review:'На проверке',paused:'На паузе',agreed:'Согласовано',done:'Выполнено'};
const eventZone=new Intl.DateTimeFormat('sv-SE',{
  timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'
});
const eventDay=new Intl.DateTimeFormat('ru-RU',{timeZone:'UTC',day:'numeric',month:'long',year:'numeric',weekday:'long'});
function eventStamp(value){
  const at=new Date(value);
  return Number.isNaN(at.getTime())?'':eventZone.format(at);
}
function eventDate(value){
  const raw=String(value||'').trim().replace(/^(\d\d)\.(\d\d)\.(\d{4})$/,'$3-$2-$1');
  return /^\d{4}-\d\d-\d\d$/.test(raw)&&!isNaN(Date.parse(raw))&&new Date(raw).toISOString().startsWith(raw)?raw:'';
}
function eventChange({before={},after,decided_by}){
  const changes=[],created=!before?.name;
  if(!created){
    for(const [key,label,format] of [
      ['status','Статус',v=>eventStatus[v]||v],['due','Срок',day],['owner','Ответственный',v=>v],
      ['agenda','В повестке',v=>v?'да':'нет'],['name','Название',v=>v],['topic','Тема',v=>v]
    ]){
      if((before[key]??'')!==(after[key]??''))changes.push(`${label} · ${format(before[key])||'не указан'} → ${format(after[key])||'не указан'}`);
    }
    if(before.next_action!==after.next_action)changes.push(after.next_action||'Следующий шаг снят');
  }
  const who=[decided_by,after.owner&&`Отв. ${after.owner}`,after.due&&`до ${day(after.due)}`].filter(Boolean).join(' · ');
  return {label:created?'Новое поручение':'Изменено поручение',title:after.name||'Поручение',who,
    detail:changes.join(' · ')||after.next_action||after.topic||'',status:eventStatus[after.status]};
}
function combineEvents(data){
  const events=[],today=eventStamp(Date.now()).slice(0,10),objects=byId(data.timeline.objects||[]);
  function put(reg,id,stamp,info,refs=[]){
    const date=stamp.slice(0,10);
    if(!date||date>today)return;
    const type=reg==='notes'?'notes':family({register_id:reg});
    const sites=[...new Set(refs)].map(key=>objects.get(key)).filter(Boolean);
    const search=norm([info.title,info.label,info.detail,info.who,info.status,info.number,...sites.map(s=>s.object)].join(' '));
    events.push({reg,id,stamp,date,type,sites,search,...info});
  }
  for(const item of data.tasks){
    if(item.after)put('meeting-actions',item.task_id,eventStamp(item.decided_at),eventChange(item),item.objects);
  }
  for(const item of data.notes){
    put('notes',item.id,eventStamp(item.stamp*1000),{label:'Обсуждение',title:item.actor||'Сообщение',detail:item.body});
  }
  for(const reg of ['correspondence','documents','project-comments']){
    for(const r of data.timeline[reg]||[]){
      const date=eventDate(r.date);
      if(!date)continue;
      const clock=/^([01]\d|2[0-3]):[0-5]\d:[0-5]\d$/.test(r.clock)?r.clock:'';
      const join=(...items)=>items.filter(Boolean).join(' · ');
      const info=reg==='correspondence'?
        {label:r.direction||'Письмо',who:[r.sender,r.recipient].filter(Boolean).join(' → ')||r.counterparty,
          title:r.subject||r.number||'Письмо',number:r.number,detail:r.summary}:
        reg==='documents'?{label:clock?'Вложение письма':'Дата документа',who:r.issuer||r.sent_by,
          title:r.file||r.designation||'Документ',firm:r.issuer&&r.issuer_id,detail:join(r.designation,r.document_kind)}:
        {label:'Замечание',title:r.name||r.scope||'Замечание',detail:join(r.review,r.action),who:r.result};
      put(reg,r.id,date+(clock?' '+clock:''),info,[r.object_id,...(r.objects||[])]);
    }
  }
  return events.sort((a,b)=>a.stamp<b.stamp?1:a.stamp>b.stamp?-1:0);
}

// Older dashboards serve updated static assets before the next process restart.
async function readEvents(project,host){
  const get=async (route,args={})=>{
    const response=await fetch('/api/'+route+'?'+new URLSearchParams({project_id:project,...args}),{cache:'no-store'});
    if(!response.ok)throw Error('Не удалось получить события проекта.');
    return response.json();
  };
  const data=await get('project-diagrams',{section:'events'});
  if(data.timeline)return data;
  const [catalog,work,sharing]=await Promise.all([registry(project,'list'),get('meetings/work'),get('sharing')]);
  const result={timeline:{objects:data.objects},tasks:[],notes:sharing.notes,offsets:new Map()};
  const queue=work.tasks.slice();
  const worker=async()=>{
    while(queue.length&&host.isConnected){
      const task=queue.shift(),history=await get('meetings/history',{task_id:task.id});
      result.tasks.push(...history.items);
    }
  };
  const registers=['correspondence','documents','project-comments'].filter(k=>catalog.registers.some(r=>r.id===k));
  for(const key of registers)result.offsets.set(key,0);
  await Promise.all([worker(),worker(),worker(),olderEvents(project,result)]);
  return result;
}
async function olderEvents(project,result){
  const additions=await Promise.all([...result.offsets].map(async ([register_id,offset])=>{
    const page=await registry(project,'rows',{register_id,offset,limit:100,sort_by:'date',descending:1,group_by:'[]'});
    const rows=page.rows.map(row=>{
      const r=recordFields(page.register,row);
      const note=row.sources?.find(x=>/outlook/i.test(x.note))?.note||'';
      const source=note.match(/\b(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d)\b/);
      const clock=source&&source[1]===r.date?source[2]:String(r.notes||'').match(/^(\d\d:\d\d:\d\d)\s+мск/i)?.[1];
      return {...r,id:row.id,clock};
    });
    return {key:register_id,rows,next:page.next_offset};
  }));
  for(const {key,rows,next} of additions){
    result.timeline[key]=[...byId([...(result.timeline[key]||[]),...rows]).values()];
    if(next&&rows.some(r=>r.date))result.offsets.set(key,next);
    else result.offsets.delete(key);
  }
}
async function objectEvents(project,data,id){
  if(!id||!data.offsets)return;
  const {related}=await readCard(project,'objects',id);
  const ids=new Set(related.map(r=>r.register_id+'/'+r.row_id));
  for(const [key,rows] of Object.entries({...data.timeline,'meeting-actions':data.tasks})){
    for(const row of rows){
      if(ids.has(key+'/'+(row.task_id||row.id)))row.objects=[...new Set([...(row.objects||[]),id])];
    }
  }
}
function eventTarget(project,reg,id){
  if(reg==='notes')return href(project,'sharing',{note:id});
  if(reg==='meeting-actions')return href(project,'work',{task:id});
  return projectLink(project,reg,id);
}
async function eventRelations(box,project,event){
  if(!box.open||box.dataset.ready)return;
  const body=box.querySelector('div');
  box.dataset.ready='1';
  body.textContent='Читаем связи…';
  try{
    const {related}=await readCard(project,event.reg,event.id);
    const rows=related.filter(r=>family(r)!=='skip');
    body.innerHTML=rows.map(r=>`<a href="${eventTarget(project,r.register_id,r.row_id)}"><span>${esc(sectionNames[family(r)]==='Прочее'?r.register_title:sectionNames[family(r)])}</span> ${esc(r.name||r.register_title)}</a>`).join('')||'Связей пока нет.';
  }catch{
    delete box.dataset.ready;
    body.textContent='Не удалось загрузить связи. Раскройте ещё раз.';
  }
}

function eventRow(project,r,i){
  const symbol={tasks:'task',mail:'mail',files:'file',comments:'comment',notes:'comment'}[r.type];
  const who=r.firm?`<a href="${projectLink(project,'organizations',r.firm)}">${esc(r.who)}</a>`:esc(r.who);
  return `<article class="ev-item ev-${r.type}">
    <time datetime="${esc(r.stamp.replace(' ','T')+(r.stamp.length>10?'+03:00':''))}">${esc(r.stamp.slice(11,16))}</time>
    <div class="ev-icon">${icon(symbol)}</div>
    <div class="ev-content">
      <div class="ev-meta"><strong>${esc(r.label)}</strong>${r.status?`<span class="ev-state">${esc(r.status)}</span>`:''}<span>${who}</span></div>
      <a class="ev-title" href="${eventTarget(project,r.reg,r.id)}">${esc(r.title)}</a>
      ${r.detail?`<p>${esc(r.detail)}</p>`:''}
      ${r.sites.length?`<div class="ev-sites">${r.sites.map(s=>`<a href="${projectLink(project,'objects',s.id)}">${icon('map')}${esc(s.object)}</a>`).join('')}</div>`:''}
      ${r.type==='notes'?'':`<details data-event="${i}"><summary>Связи</summary><div></div></details>`}
    </div>
  </article>`;
}
async function mountEvents(host,project){
  host.className='ev-feed';
  host.innerHTML=`<div class="ev-tools">
      <label>${icon('search')}<input type="search" placeholder="Поиск по событиям и участникам" aria-label="Поиск по событиям"></label>
      <select aria-label="Объект"><option value="">Все объекты</option></select>
      <select aria-label="Период"><option value="">За всё время</option><option value="1">Сегодня</option><option value="7">За 7 дней</option><option value="30">За 30 дней</option></select>
      <button class="ev-refresh">${icon('refresh')}Обновить</button>
    </div>
    <div class="ev-tabs" role="group" aria-label="Вид события">${Object.entries(eventTypes).map(([id,title])=>
      `<button data-kind="${id}" aria-pressed="${id==='all'}">${title} <span></span></button>`).join('')}</div>
    <div class="ev-info"><div class="ev-summary" role="status">Читаем историю проекта…</div>
    <button class="ev-older" hidden>Загрузить предыдущие записи</button></div>
    <div class="ev-stream"></div>
    <button class="ev-more" hidden>Показать ещё</button>`;
  const find=s=>host.querySelector(s),search=find('input'),[site,period]=host.querySelectorAll('select');
  const more=find('.ev-more'),refresh=find('.ev-refresh'),stream=find('.ev-stream'),summary=find('.ev-summary');
  const tabs=host.querySelectorAll('[data-kind]');
  const older=find('.ev-older'),url=new URL(location.href);
  let events=[],type='all',limit=30,data,ready=false;
  function show(reset=true){
    if(!ready)return;
    if(reset)limit=30;
    const words=norm(search.value).split(/\s+/),now=Date.now(),today=eventStamp(now).slice(0,10);
    const ago=n=>eventStamp(now-n*86400000).slice(0,10);
    const since=period.value?ago(Number(period.value)-1):'';
    const filtered=events.filter(r=>r.date>=since&&(!site.value||r.sites.some(s=>s.id===site.value))&&words.every(w=>r.search.includes(w)));
    const counts=group(filtered,r=>r.type);
    for(const tab of tabs){
      const key=tab.dataset.kind;
      tab.setAttribute('aria-pressed',String(key===type));
      tab.querySelector('span').textContent=(key==='all'?filtered.length:counts.get(key)?.length||0).toLocaleString('ru');
    }
    const selected=type==='all'?filtered:counts.get(type)||[];
    const rows=selected.slice(0,limit);
    const yesterday=ago(1);
    let date='';
    stream.innerHTML=rows.map((r,i)=>{
      const start=date!==r.date;
      date=r.date;
      const label=date===today?'Сегодня':date===yesterday?'Вчера':'';
      return (start?`<h2>${label?label+' · ':''}${eventDay.format(new Date(date))}</h2>`:'')+eventRow(project,r,i);
    }).join('')||`<div class="ev-blank">${events.length?'По этим условиям событий нет. <button>Сбросить фильтры</button>':'Пока нет событий с датой.'}</div>`;
    const clear=find('.ev-blank button');
    if(clear)clear.onclick=()=>{type='all';site.value=search.value=period.value='';show()};
    for(const box of stream.querySelectorAll('details')){
      box.ontoggle=()=>eventRelations(box,project,rows[box.dataset.event]);
    }
    more.hidden=selected.length<=limit;
    summary.textContent=`Показано ${rows.length} из ${selected.length.toLocaleString('ru')} · Время московское`+
      (data.offsets?.size?' · Поиск по загруженной части архива':'');
    older.hidden=!data.offsets?.size;
  }
  async function load(mode){
    refresh.disabled=older.disabled=site.disabled=true;
    summary.textContent='Читаем историю проекта…';
    try{
      const chosen=ready?site.value:url.searchParams.get('event_object');
      if(mode==='older')await olderEvents(project,data);
      else if(mode!=='site')data=await readEvents(project,host);
      await objectEvents(project,data,chosen);
      if(!host.isConnected)return;
      events=combineEvents(data);
      const objects=byId(data.timeline.objects||[]);
      const options=[...objects.values()].sort((a,b)=>String(a.object).localeCompare(b.object,'ru'));
      site.innerHTML='<option value="">Все объекты</option>'+options.map(s=>`<option value="${esc(s.id)}">${esc([s.position,s.object].filter(Boolean).join(' · '))}</option>`).join('');
      site.hidden=!options.length;
      if(objects.has(chosen))site.value=chosen;
      ready=true;
      show(mode==='site');
    }catch{
      summary.textContent='Не удалось обновить ленту. Попробуйте ещё раз.';
    }finally{refresh.disabled=older.disabled=site.disabled=false}
  }
  search.oninput=period.onchange=()=>show();
  site.onchange=()=>load('site');
  for(const tab of tabs)tab.onclick=()=>{type=tab.dataset.kind;show()};
  more.onclick=()=>{limit+=30;show(false)};
  older.onclick=()=>load('older');
  refresh.onclick=()=>load();
  await load();
}

async function modelCatalog(project,d){
  const models=[...(await supportRows(project,'bim-models')).values()];
  const refs=d.model_links||Object.create(null);
  if(!d.model_links){
    // Multi-object rows on older servers have no single object_id.
    const queue=models.filter(m=>!m.object_id);
    async function worker(){
      while(queue.length){
        const id=queue.shift().id;
        const {related}=await readCard(project,'bim-models',id);
        refs[id]=related.filter(r=>r.register_id==='objects').map(r=>r.row_id);
      }
    }
    await Promise.all([worker(),worker(),worker()]);
  }
  const sites=byId(d.objects);
  for(const m of models){
    m.sites=[...new Set([m.object_id,...(refs[m.id]||[])])].map(id=>sites.get(id)).filter(Boolean);
    const original=m.sources?.find(x=>x.path===m.source_path);
    m.size=original?.size;
    m.format=String(m.extension||m.format||'').replace(/^\./,'').toUpperCase();
    m.file=m.file||m.name||m.source_path?.split('/').pop()||'Модель без названия';
    const words=m.sites.map(s=>s.object+' '+s.position);
    m.text=norm([m.file,m.object,m.designation,m.section,m.format,m.stage,m.review,m.source_folder,...words].join(' '));
    const alias=m.source_path?.split('/')[0];
    const maxMiB=['NWD','NWC'].includes(m.format)?512:2048;
    if(!['IFC','RVT','NWD','NWC'].includes(m.format))m.warning='Формат не поддержан в 3D-вьювере';
    else if(m.source_changed)m.warning='Изменилась редакция исходника';
    else if(!m.doc_id)m.warning='Нет зарегистрированного исходника';
    else if(m.size>maxMiB*1048576)m.warning=`Больше лимита вьювера (${maxMiB} МиБ)`;
    else if(d.offline_roots?.includes(alias))m.warning='Папка исходника не подключена';
    else if(!window.uvTeam){
      const params={project,source_model:m.doc_id,model_record:m.id};
      if(m.sha256)params.source_sha256=m.sha256;
      m.viewer='/simulation/?'+new URLSearchParams(params);
    }
  }
  return models;
}

async function savedModels(project){
  if(window.uvTeam)return [];
  const all=[];
  let offset=0;
  do{
    const response=await fetch('/api/construction/models?'+new URLSearchParams({project_id:project,offset,limit:100}));
    if(!response.ok)throw Error('Не удалось получить список 3D-сцен.');
    const page=await response.json();
    all.push(...page.items);offset=page.next_offset;
  }while(offset);
  return all.filter(m=>m.statistics?.meshes>0);
}

function modelRow(project,m,active){
  const size=m.size==null?'':m.size<1048576?Math.ceil(m.size/1024)+' КБ':
    (m.size/1048576).toLocaleString('ru',{maximumFractionDigits:1})+' МБ';
  const meta=[m.section,m.design_stage,m.stage&&'Этап '+m.stage,
    size].filter(Boolean);
  const scope=active==='_'?{unplaced:'1'}:active?{pick:active}:{};
  const saved=m.scenes.map(s=>{
    const url=href(project,'site-plan',{mode:'models',display:'scenes',scene:s.model_id,...scope});
    const label=m.sha256?'Сохранённая 3D-сцена':s.source_size_bytes!=null?'3D по имени и размеру':'3D с тем же именем';
    return `<a class="mp-saved" href="${url}">${label}</a>`;
  }).join('');
  return `<article class="mp-row"><div><b>${esc(m.format)}</b><small>${esc(meta.join(' · '))}</small></div>
    <a class="mp-file" href="${cardLink(project,'bim-models',m.id)}">${esc(m.file)}</a>
    ${m.review&&m.review!=='Привязано'?`<small class="mp-warn">${esc(m.review)}</small>`:''}
    ${!active||active==='_'?`<small>${esc(m.object||m.sites.map(o=>o.object).join(', ')||'Объект не установлен')}</small>`:''}
    <div>${saved}${m.viewer?link(m.viewer,'3D из исходника'):''}
      ${m.file_id?`<a href="${cardLink(project,'documents',m.file_id)}">Документ</a>`:''}
      ${m.warning?`<small>${esc(m.warning)}</small>`:''}</div>
    ${m.source_folder?`<details><summary>Источник</summary><small>${esc(m.source_folder)}</small></details>`:''}
  </article>`;
}

function modelGallery(host,project,scenes,models,selected){
  const controllers=new Map();
  let active=selected,sequence=0;
  const draw=()=>{
    sequence++;
    for(const c of controllers.values())c.abort();
    controllers.clear();
    const entries=active?scenes.filter(s=>s.model_id===active):scenes;
    host.innerHTML=`<div class="mp-scene-head"><strong>Сохранённые сцены · ${scenes.length}</strong>
      ${active?'<button data-all>← Все сцены</button>':''}
      <small>У каждой сцены свой масштаб. Вращение мышью, масштаб колесом, перемещение с Shift.</small></div>
      <div class="mp-gallery ${active?'mp-solo':''}">${entries.map(s=>{
        const url='/simulation/?'+new URLSearchParams({project,model:s.model_id});
        const stats=s.statistics;
        return `<article class="mp-card">
          <div class="mp-viewport">
            <canvas tabindex="0" aria-label="3D · ${esc(s.name)}"></canvas>
            <div class="mp-progress" role="status">Загружаем геометрию…</div>
            <div class="mp-controls"><button data-orbit="1.25" aria-label="Увеличить">+</button>
              <button data-orbit="0.8" aria-label="Уменьшить">−</button><button data-orbit="top">Сверху</button>
              <button data-orbit="fit">Сбросить</button></div>
          </div>
          <div class="mp-caption"><strong>${esc(s.name)}</strong>
            <small>Элементов с геометрией · ${esc(stats.meshes.toLocaleString('ru'))}${esc(({navis_geometry_subset:' · Частичная модель Navisworks',revit_geometry_subset:' · Частичная модель Revit',approximate_boxes:' · Условные габариты',federated_geometry:' · Сводная модель'})[s.geometry_kind])}${stats.geometry_errors?' · Ошибок геометрии '+esc(stats.geometry_errors):''}</small>
            <div class="mp-related"></div>
            <div class="mp-actions">${active?'':`<button data-scene="${esc(s.model_id)}">Развернуть</button>`}
              ${link(url,'В 3D-вьювер')}</div>
          </div></article>`;
      }).join('')}</div>`;
    const change=id=>{
      active=id;
      const u=new URL(location.href);
      if(id)u.searchParams.set('scene',id);else u.searchParams.delete('scene');
      history.replaceState(history.state,'',u);draw();
    };
    const back=host.querySelector('[data-all]');
    if(back)back.onclick=()=>change('');
    for(const btn of host.querySelectorAll('[data-scene]'))btn.onclick=()=>change(btn.dataset.scene);
    const version=sequence;
    const cards=[...host.querySelectorAll('.mp-card')];
    const lazy=new IntersectionObserver(changes=>{
      for(const row of changes){
        const card=row.target,viewport=card.querySelector('.mp-viewport');
        if(!row.isIntersecting){
          if(controllers.has(card)){
            controllers.get(card).abort();controllers.delete(card);
            viewport.replaceWith(viewport.cloneNode(true));
          }
          continue;
        }
        if(controllers.has(card)||!card.isConnected||version!==sequence)continue;
        const ctl=new AbortController(),scene=entries[cards.indexOf(card)];
        controllers.set(card,ctl);
        const status=viewport.querySelector('[role=status]');
        status.hidden=false;status.textContent='Загружаем геометрию…';
        import('/simulation/site-geometry.js').then(module=>{
          if(!ctl.signal.aborted)return module.preview(viewport,project,scene,ctl.signal);
        }).then(source=>{
          if(!source||ctl.signal.aborted)return;
          const matches=models.filter(m=>m.sha256?m.sha256===source.sha256:
            m.file===source.filename&&m.size!=null&&m.size===source.size_bytes);
          const related=card.querySelector('.mp-related');
          const links=matches.map(m=>{
            const scope=m.pins.length?{pick:m.pins[0].object_id}:{unplaced:'1'};
            return `<a href="${cardLink(project,'bim-models',m.id)}">${esc(m.object||m.file)}</a>
              · <a href="${href(project,'site-plan',{mode:'models',...scope})}">${m.pins.length?'На плане':'Без позиции'}</a>`;
          });
          related.innerHTML=links.length?`<small>${matches.every(m=>m.sha256)?'Совпала редакция':'По имени и размеру файла'}</small>${links.join(' · ')}`:'';
        }).catch(e=>{
          if(!ctl.signal.aborted)status.textContent=e.message?.startsWith('Для просмотра')?e.message:'Предпросмотр недоступен. Откройте сцену в 3D-вьювере.';
        });
      }
    },{rootMargin:'250px'});
    for(const card of cards)lazy.observe(card);
    const cleanup=new MutationObserver(()=>{
      if(host.isConnected&&version===sequence)return;
      cleanup.disconnect();lazy.disconnect();
      if(version===sequence){for(const c of controllers.values())c.abort();controllers.clear()}
    });
    cleanup.observe(document.body,{subtree:true,childList:true});
  };
  draw();
}

async function mountPlanModels(host,project,d,pins,pdf,url){
  const pick=url.searchParams.get('pick')||'';
  const combined=url.searchParams.get('display')==='combined'&&!window.uvTeam;
  const base={mode:'models',...(pick?{pick}:url.searchParams.get('unplaced')?{unplaced:'1'}:{})};
  host.innerHTML=`<section class="dg mp">
    <div class="mp-head">${planSwitch(project,true,pick,combined)}
      <nav class="mp-views" aria-label="Вид моделей"></nav></div>
    <div class="mp-body"><p class="dg-note" role="status">Читаем все модели проекта…</p></div></section>`;
  const body=host.querySelector('.mp-body'),nav=host.querySelector('.mp-views');
  const [catalog,saved]=await Promise.allSettled([modelCatalog(project,d),savedModels(project)]);
  if(!host.isConnected)return;
  const models=catalog.value||[],scenes=(saved.value||[]).filter(scene=>scene.schema!=='UvyazkaSiteLayerBundle');
  const owner=byId(d.objects),bySite=new Map();
  for(const p of pins)for(const id of ids(p))bySite.set(id,p);
  for(const m of models)m.pins=[...new Set(m.sites.map(s=>bySite.get(s.id)).filter(Boolean))];
  const view=url.searchParams.get('display')==='scenes'&&!window.uvTeam;
  nav.innerHTML=`<a href="${href(project,'site-plan',base)}" ${view||combined?'':'aria-current="page"'}>Каталог · ${catalog.value?models.length:'?'}</a>
    ${window.uvTeam?'':`<a href="${href(project,'site-plan',{...base,display:'scenes'})}" ${view?'aria-current="page"':''}>3D-сцены · ${saved.value?scenes.length:'?'}</a>`}
    <a href="${href(project,'registers',{register:'bim-models'})}">Реестр ↗</a>`;
  if(combined)return combinedPlan(body,project,pins,pdf,models,saved,catalog);
  if(view){
    if(!scenes.length){
      body.innerHTML=`<p class="dg-note">${saved.value?'Сохранённых сцен пока нет. Откройте модель из списка и сохраните её в проекте.':'Список сцен не загрузился. Обновите страницу.'}</p>`;
      return;
    }
    const selected=scenes.find(s=>s.model_id===url.searchParams.get('scene'));
    modelGallery(body,project,scenes,models,selected?.model_id);
    return;
  }
  if(!models.length){
    body.innerHTML=`<p class="dg-note">${catalog.value?'В реестре ещё нет моделей.':'Не удалось прочитать все страницы реестра моделей. Обновите страницу.'}</p>`;
    return;
  }
  for(const model of models){
    model.scenes=scenes.filter(s=>model.sha256?s.source_sha256===model.sha256:
      s.name===model.file&&(s.source_size_bytes==null||s.source_size_bytes===model.size));
  }
  const options=key=>[...new Set(models.map(r=>r[key]).filter(Boolean))].sort((a,b)=>String(a).localeCompare(b,'ru',{numeric:true}))
    .map(v=>`<option value="${esc(v)}">${esc(v)}</option>`).join('');
  body.innerHTML=`<div class="dg-tools">
      <input type="search" aria-label="Поиск модели" placeholder="Объект, позиция или имя файла">
      <select aria-label="Этап"><option value="">Все этапы</option>${options('stage')}</select>
      <select aria-label="Раздел"><option value="">Все разделы</option>${options('section')}<option value="_">Без раздела</option></select>
      <select aria-label="Формат"><option value="">Все форматы</option>${options('format')}</select>
      <button data-reset>Сбросить</button>
    </div>
    <div class="dg-grid"><div class="dg-main"></div><aside class="dg-side" aria-label="Модели на генплане"></aside></div>
    <div class="mp-legend"><span>Цифра на плане показывает количество моделей</span>
      <span class="mp-coverage" role="status"></span></div>`;
  const get=s=>body.querySelector(s),side=get('.dg-side'),search=get('input');
  const [stage,section,format]=body.querySelectorAll('select');
  const chart=drawing(get('.dg-main'),pins,pdf,(id,focus)=>select(id,focus));
  let active=owner.has(pick)?pick:url.searchParams.get('unplaced')?'_':'';
  let limit=30;
  function select(id,focus){
    active=id;limit=30;
    render(focus);
    if(id&&matchMedia('(max-width:760px)').matches)side.scrollIntoView({block:'nearest'});
  }
  function render(focus=false,append=false){
    const words=norm(search.value).split(/\s+/);
    const list=models.filter(m=>(!format.value||m.format===format.value)&&(!stage.value||m.stage===stage.value)
      &&(!section.value||(section.value==='_'?!m.section:m.section===section.value))&&words.every(w=>m.text.includes(w)));
    const unplaced=list.filter(m=>!m.pins.length);
    const point=bySite.get(active),site=owner.get(active);
    const selected=!active?list:active==='_'?unplaced:list.filter(m=>point?.object_id===active?
      m.pins.includes(point):m.sites.some(s=>s.id===active));
    const visible=[];
    for(const p of pins){
      p.badge=list.filter(r=>r.pins.includes(p)).length;
      p.tone=p.badge>=20?'#095670':'#087b72';
      if(p.badge)visible.push(p);
    }
    chart.update?.(visible,active,focus);
    get('.mp-coverage').textContent=`На плане · ${list.length-unplaced.length}   /   Позиций · ${visible.length}   /   Без позиции · ${unplaced.length}`;
    const loc=new URL(location.href);
    loc.searchParams.delete('pick');loc.searchParams.delete('unplaced');
    if(site)loc.searchParams.set('pick',site.id);
    if(active==='_')loc.searchParams.set('unplaced','1');
    history.replaceState(history.state,'',loc);
    const obj=site?{pick:site.id}:{};
    host.querySelector('[data-objects]').href='/?'+new URLSearchParams({project,...obj})+'#site-plan';
    nav.querySelector('a').href=loc;
    if(!window.uvTeam){
      const gallery=new URL(loc);gallery.searchParams.set('display','scenes');
      nav.querySelectorAll('a')[1].href=gallery;
    }
    const title=site?site.object:active==='_'?'Без позиции':'Все модели';
    const links=site?`<a href="${projectLink(project,'objects',site.id)}">Объект и документация ↗</a>`:'';
    const byPin=visible.map(pin=>`<button data-pin="${esc(pin.object_id)}"><b>${esc(pin.position)}</b><span>${esc(pin.name)}</span><strong>${pin.badge}</strong></button>`).join('');
    const caption=active?'← Все модели · '+list.length:'По объектам · '+visible.length;
    const position=site&&point?'Поз. '+point.position+' · ':'';
    side.innerHTML=`<div class="mp-summary">
        ${active?`<button data-pin="">${esc(caption)}</button>`:''}
        <h2>${esc(position+title)} <span>${selected.length}</span></h2>${links}
        ${!active?`<div class="mp-index"><details><summary>${esc(caption)}</summary>${byPin}</details>
          ${unplaced.length?`<button data-pin="_">Без позиции · ${unplaced.length}</button>`:''}</div>`:''}
        ${point?.members?`<div class="mp-blocks">${ids(point).map(id=>`<button data-pin="${esc(id)}" aria-pressed="${active===id}">${esc(id===point.object_id?'Все блоки':owner.get(id)?.object)}</button>`).join('')}</div>`:''}
        <small>${window.uvTeam?'Названия открывают карточки реестра.':'Для открытия исходника нужна подключённая папка. Сохранённые модели доступны в разделе «3D-сцены».'}</small>
      </div>
      <div class="mp-rows">${selected.slice(0,limit).map(m=>modelRow(project,m,active)).join('')||
        '<p>Здесь нет моделей по выбранным условиям.</p>'}</div>
      ${limit<selected.length?`<button data-load>Показать ещё · ${selected.length-limit}</button>`:''}`;
    if(!append)side.scrollTop=0;
  }
  side.onclick=e=>{
    const b=e.target.closest('button');
    if(!b)return;
    if(b.hasAttribute('data-pin'))select(b.dataset.pin,true);
    if(b.hasAttribute('data-load')){const top=side.scrollTop;limit+=40;render(false,true);side.scrollTop=top}
  };
  search.oninput=stage.onchange=section.onchange=format.onchange=()=>{limit=30;render()};
  get('[data-reset]').onclick=()=>{
    search.value=stage.value=section.value=format.value='';select('',false);get('[data-zoom="0"]')?.click();
  };
  render(Boolean(pick));
}

async function combinedPlan(body,project,pins,pdf,models,saved,catalog){
  const heading=document.querySelector('.heading p');
  if(heading)heading.textContent='Общая сцена зданий и наружных сетей. Нажмите на подпись, чтобы приблизить модель.';
  const first=pins[0];
  const [placement,engine,review]=await Promise.all([
    supportRows(project,'site-placement'),import('/simulation/site-overview.js'),
    registry(project,'list').then(list=>list.registers.some(r=>r.id==='site-model-review')).catch(()=>false)
  ]);
  if(!body.isConnected)return;
  const base=placement.get('base');
  let frame;
  try{frame=engine.makeFrame(base,first)}
  catch(e){body.innerHTML=`<p class="dg-note">${esc(e.message)}</p>`;return}
  const colors=['#0674bb','#008479','#8147b5','#b65607','#336489'];
  const placements=new Map([...placement.values()].filter(r=>r.model_id).map(r=>[r.model_id,r]));
  const pack=placement.get('bundle');
  const layers=(saved.value||[]).filter(scene=>placements.has(scene.model_id)&&scene.schema!=='UvyazkaSiteLayerBundle').map((scene,i)=>{
    const rule=placements.get(scene.model_id);
    const kind=rule?.kind||'model',name=rule?.name||scene.name;
    const networkColors=['#cb2850','#2b67ca','#05715e','#a93b92','#b45b00','#7051b2','#8c4840','#00768a','#9d3e2d'];
    const networkIndex=kind==='network'?Array.from(placements.values()).filter(p=>p.kind==='network').findIndex(p=>p.model_id===scene.model_id):0;
    const hex=kind==='network'?networkColors[Math.max(0,networkIndex)%networkColors.length]:kind==='terrain'?'#477648':colors[i%colors.length];
    const color=hex.slice(1).match(/../g).map(s=>parseInt(s,16)/255);
    const factor=rule?.factor??1;
    const visible=kind==='model'||kind==='network';
    return {scene,rule,kind,name,hex,color,factor,visible};
  }).sort((a,b)=>Number(a.kind==='network')-Number(b.kind==='network')||a.name.localeCompare(b.name,'ru',{numeric:true}));
  const many=layers.length>10;
  const layerItem=(l,i)=>{
    const href3=href(project,'site-plan',{mode:'models',display:'scenes',scene:l.scene.model_id});
    const card=l.rule?.model_record;
    const detail=l.rule?.basis||'Совмещение по общим координатам. Привязка требует проверки.';
    return `<article class="sv-layer" style="--sv-tone:${l.hex}">
        <label><input type="checkbox" ${l.visible?'checked':''} data-show="${i}"><strong>${esc(l.name)}</strong></label>
        <button data-focus="${i}" disabled title="Приблизить слой" aria-label="Приблизить ${esc(l.name)}">⌖</button>
        <small data-state>${l.visible?'Чтение геометрии…':'Слой выключен'}</small>
        <label class="sv-earth" hidden><input type="checkbox"><span>Земляные работы</span></label>
        ${!l.rule||l.factor!==1||l.rule?.status==='Масштаб предварительный'?`<small class="sv-caution">${esc(l.rule?.status||'Проверить привязку')}</small>`:''}
        <details><summary>Источник</summary>
          <a href="${href3}">${esc(l.scene.name)}</a><small>${esc(detail)}</small>
          ${card?`<a href="${cardLink(project,'bim-models',card)}">Карточка модели ↗</a>`:''}
        </details></article>`;
  };
  const labels=layers.map((l,i)=>`<button class="sv-tag" hidden style="--sv-tone:${l.hex}" data-focus="${i}">${esc(l.name)}${l.factor!==1||l.rule?.status==='Масштаб предварительный'?' *':''}</button>`).join('');
  const points=pins.map(pin=>{
    const refs=ids(pin);
    const count=models.filter(m=>m.sites.some(s=>refs.includes(s.id))).length;
    return `<a class="sv-point" hidden data-xy="${frame.width*pin.x/100},${frame.height*(1-pin.y/100)},0"
      href="${href(project,'site-plan',{pick:pin.object_id,...(count?{mode:'models'}:{})})}"
      title="${esc(pin.name)} · моделей ${count}">${esc(pin.position)}</a>`;
  }).join('');
  const types=[['model','Объекты'],['network','Наружные сети'],['terrain','Подложки'],['reference','Сравнение версий']].filter(([kind])=>layers.some(l=>l.kind===kind));
  const n=layers.filter(l=>l.kind==='network').length;
  body.innerHTML=`<div class="sv-layout">
    <div class="sv-map">
      <div class="sv-paper"><img alt="" draggable="false"></div>
      <canvas tabindex="0" aria-label="Сводная модель. Стрелки поворачивают план, плюс и минус меняют масштаб."></canvas>
      <div class="sv-flags">${points}${labels}</div>
      <div class="sv-controls">
        <button data-view="reset">Весь план</button><button data-view="top">Сверху</button>
        <button data-view="tilt">Под углом</button>
        <button data-view="left" aria-label="Повернуть влево">↶</button>
        <button data-view="right" aria-label="Повернуть вправо">↷</button>
      </div>
      <div class="sv-zooms"><button data-view="in" aria-label="Приблизить">+</button><button data-view="out" aria-label="Отдалить">−</button></div>
      <div class="sv-compass" title="Ось Y проекта">Y ↑</div>
      <div class="sv-scale"></div><div class="sv-info" role="status">Открываем чертёж…</div>
    </div>
    <aside class="sv-panel">
      <header><h2>Слои</h2><button data-layers>Основные</button><button data-expand>Развернуть</button></header>
      ${many&&n?'<div class="sv-quick"><button data-only="model">Только объекты</button><button data-only="network">Только сети</button></div>':''}
      <div class="sv-settings">
        <label><input type="checkbox" ${many?'':'checked'} data-labels>Подписи моделей</label>
        <label><input type="checkbox" data-pins>Позиции генплана</label>
        <label>Чертёж <input type="range" min="0" max="100" value="80" data-alpha></label>
      </div>
      ${types.map(([kind,title])=>{
        const count=layers.filter(l=>l.kind===kind).length;
        return `<h3>${title} · ${count}${count?`<button data-only="${kind}">Только их</button>`:''}</h3>
          ${layers.map((l,i)=>l.kind===kind?layerItem(l,i):'').join('')}`;
      }).join('')}
      ${!n?'<small>Нет сохранённых сетей с привязкой к листу.</small>':''}
      ${catalog.status==='rejected'?'<small>Каталог загружен не полностью.</small>':''}
      ${layers.filter(l=>l.kind==='network'&&l.rule?.object_id).map(l=>
        `<a href="${href(project,'site-plan',{mode:'models',pick:l.rule.object_id})}">Модели сетей и генплана ↗</a>`).filter((link,i,all)=>all.indexOf(link)===i).join('')}
      <details class="sv-basis"><summary>Как совмещены модели</summary>
        <small>${esc(base.basis)}</small>
        <a href="${cardLink(project,'site-placement','base')}">Привязка и исходные данные</a>
        ${link(pdf(first),first.sheet)}
      </details>
      ${review?`<a href="${href(project,'registers',{register:'site-model-review'})}">Сверка моделей с генпланом ↗</a>`:''}
      <small>Лист плоский. Геометрия частичная. Для навигации по проекту.</small>
    </aside>
    <small class="sv-help">Потяните план для перемещения. Shift и мышь для поворота. Колесо для масштаба.</small>
    </div>`;
  const get=sel=>body.querySelector(sel);
  const root=get('.sv-map'),notice=get('.sv-info'),img=get('.sv-paper img');
  const panel=get('.sv-layout'),expand=get('[data-expand]');
  function resize(wide){
    panel.classList.toggle('sv-wide',wide);
    expand.textContent=wide?'Свернуть':'Развернуть';
    expand.setAttribute('aria-pressed',String(wide));
    if(wide)root.querySelector('canvas').focus({preventScroll:true});
    else expand.focus({preventScroll:true});
  }
  expand.onclick=()=>resize(!panel.classList.contains('sv-wide'));
  panel.onkeydown=e=>{if(e.key==='Escape')resize(false)};
  const rows=new Map([...body.querySelectorAll('.sv-layer')].map(r=>[Number(r.querySelector('[data-show]').dataset.show),r]));
  let sheet='Открываем чертёж…';
  layers.forEach((l,i)=>{l.marker=get(`.sv-tag[data-focus="${i}"]`)});
  function update(){
    const count=layers.filter(l=>l.visible&&l.mesh).length;
    const pending=layers.filter(l=>l.visible&&!l.mesh&&!l.error).length;
    notice.textContent=sheet||(saved.status==='rejected'?'Не удалось получить список сцен.':
      !layers.length?'Нет зарегистрированных сцен.':
      pending?`На плане · ${count} · Загружаем ${pending}`:`На плане · ${count} из ${layers.length}`);
    layers.forEach((l,i)=>{
      const row=rows.get(i);
      row.querySelector('input').checked=l.visible;
      row.querySelector('button').disabled=!l.mesh;
      if(l.earth){
        const earth=row.querySelector('.sv-earth'),check=earth.querySelector('input');
        earth.hidden=false;
        earth.querySelector('span').textContent=`Траншеи и земля · ${l.earth.count}`;
        check.disabled=!l.visible;check.checked=l.earth.visible;
        check.onchange=()=>{l.earth.visible=check.checked;map.draw()};
      }
      row.querySelector('[data-state]').textContent=l.error||(l.mesh?
        `Геометрия · ${l.scene.statistics.meshes.toLocaleString('ru')} эл.${l.scene.statistics.geometry_errors?' · ошибок '+l.scene.statistics.geometry_errors:''}`:
        l.visible?'Чтение геометрии…':'Слой выключен');
    });
  }
  img.onload=()=>{sheet='';update()};
  img.onerror=()=>{sheet='Не удалось загрузить лист этой редакции.';update()};
  img.src=pdf(first,true);
  const ctl=new AbortController();
  const observer=new MutationObserver(()=>{if(!root.isConnected){ctl.abort();observer.disconnect()}});
  observer.observe(document.body,{subtree:true,childList:true});
  let map;
  try{map=engine.overview(root,frame,project,layers,ctl.signal,update)}
  catch(e){notice.textContent=e.message;return}
  if(many)map.labels(false);
  const actions={reset:map.reset,top:map.top,tilt:map.tilt,left:()=>map.turn(-1),right:()=>map.turn(1),in:()=>map.zoom(1.35),out:()=>map.zoom(.74)};
  body.onclick=e=>{
    const btn=e.target.closest('button');
    if(!btn)return;
    const {view,focus,only}=btn.dataset;
    if(view)actions[view]();
    if(focus!=null)map.focus(layers[focus]);
    if(only||btn.hasAttribute('data-layers')){
      for(const l of layers)l.visible=only?l.kind===only:l.kind==='network'||l.kind==='model';
      update();map.reset();loadVisible();
      const chosen=layers.filter(l=>l.visible&&l.mesh);
      if(only&&chosen.length===1)map.focus(chosen[0]);
    }
  };
  for(const input of body.querySelectorAll('[data-show]'))input.onchange=()=>{
    layers[input.dataset.show].visible=input.checked;update();map.draw();loadVisible();
  };
  get('[data-labels]').onchange=e=>map.labels(e.target.checked);
  get('[data-pins]').onchange=e=>map.pins(e.target.checked);
  get('[data-alpha]').oninput=e=>get('.sv-paper').style.opacity=e.target.value/100;
  let inflight=0,loadingPack=Boolean(pack);
  function loadVisible(){
    if(ctl.signal.aborted||!root.isConnected||loadingPack)return;
    const queue=layers.filter(l=>l.visible&&!l.mesh&&!l.error&&!l.loading)
      .sort((a,b)=>a.scene.statistics.binary_bytes-b.scene.statistics.binary_bytes);
    for(const layer of queue.slice(0,Math.max(0,2-inflight))){
      layer.loading=true;inflight++;
      map.load(layer).catch(e=>{layer.error=e.name==='Error'?e.message:'Не удалось загрузить геометрию.'})
        .finally(()=>{inflight--;layer.loading=false;if(!ctl.signal.aborted){update();loadVisible()}});
    }
  }
  update();
  if(loadingPack){
    try{await map.loadPack(pack)}catch{/* Read the pinned member sources separately. */}
    loadingPack=false;
    if(!ctl.signal.aborted)update();
  }
  loadVisible();
}
