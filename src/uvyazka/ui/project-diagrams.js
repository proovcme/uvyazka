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
      if(old){if(p.role&&!old.roles.includes(p.role))old.roles.push(p.role);continue;}
      f.persons.push({...p,register,roles:[p.role].filter(Boolean)});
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
      const half=Math.max(12,6+String(pin.position).length*3.4);
      const near=placed.some(pt=>Math.abs(pt.x-x)<half+pt.half+2&&Math.abs(pt.y-y)<24);
      const selected=ids(pin).includes(active);
      b.classList.toggle('compact',near&&!selected);
      b.setAttribute('aria-pressed',String(selected));
      b.style.setProperty('--pin',pin.stage==='Уточнить'||String(pin.stage).includes('ранее')?'#945113':'#124d66');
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

export async function mount(host,project,view){
  const plan=view==='site-plan', url=new URL(location.href);
  host.innerHTML='<p role="status">Читаем карточки проекта…</p>';
  const response=await fetch('/api/project-diagrams?'+new URLSearchParams({project_id:project}));
  if(!response.ok)throw Error('Не удалось прочитать данные проекта.');
  const d=await response.json();if(!host.isConnected)return;
  const firms=companies(d), pins=d['site-plan'].filter(p=>[p.x,p.y].every(n=>Number.isFinite(n)&&n>=0&&n<=100));
  const objects=byId(d.objects), zones=byId(d['design-responsibilities']), all=plan?d.objects:firms;
  const teams=byId(firms);
  const record=(reg,id,title)=>`<a href="/?${esc(new URLSearchParams({project,register:reg,record:id}))}#registers">${esc(title)} ↗</a>`;
  const pdf=(r,image=false)=>(image?'/api/page-image?':'/api/pdf?')+new URLSearchParams({project_id:project,doc_id:r.doc_id,sha256:r.sha256,page:r.page,detail:'plan'})+(image?'':'#page='+r.page);
  const related=(zone,k)=>d.links.filter(([z,t])=>z===zone&&k===t).map(l=>l[2]);
  const zoneList=(id,key)=>[...zones.values()].filter(z=>related(z.id,key).includes(id));
  const pinFor=id=>pins.find(p=>ids(p).includes(id));
  const groupOf=r=>plan?r.stage||'Без этапа':r.group;
  const label=r=>plan?r.object:r.label;
  const groups=[...new Set(all.map(groupOf))];
  const route=(v,k)=>'/?'+esc(new URLSearchParams({project,pick:k}))+'#'+v;
  const options=groups.map(s=>`<option value="${esc(s)}">${esc(plan?'Этап '+s:s)}</option>`).join('');
  host.innerHTML=`<section class="dg">
    <div class="dg-tools"><input type="search" aria-label="Поиск по схеме" placeholder="${plan?'Номер, здание или вопрос':'Фамилия, организация или работа'}">
    <select aria-label="Фильтр"><option value="">${plan?'Все этапы':'Все направления'}</option>${options}${plan?'<option value="_">Без позиции</option>':''}</select>
    <button data-clear>Сбросить</button><a href="#${plan?'participants':'site-plan'}">${plan?'Участники':'Генплан'} ↗</a></div>
    <div class="dg-grid"><div class="dg-main"></div><aside class="dg-side" aria-label="Сведения о выбранной позиции"></aside></div>
    <div class="dg-foot"></div></section>`;
  const get=sel=>host.querySelector(sel),main=get('.dg-main'),side=get('.dg-side'),q=get('input'),filter=get('select');
  let active=all.find(r=>r.id&&r.id===url.searchParams.get('pick')), matches=all;
  const chart=plan?drawing(main,pins,pdf,choose):null;
  const person=p=>{
    const mail=String(p.email||'').trim();
    return `<div class="dg-person"><strong>${p.id?record(p.register,p.id,p.name):esc(p.name)}</strong>
      <small>${esc((p.roles||[p.role]).join(' · '))}</small>
      ${/^[\w.+-]+@[\w.-]+$/.test(mail)?`<a href="mailto:${esc(mail)}">${esc(mail)}</a>`:''}</div>`;
  };
  function details(r){
    const pin=plan&&pinFor(r.id);
    const topics=zoneList(r.id,plan?'objects':'organizations');
    const jobs=(d.assignments||[]).filter(pair=>pair[plan?0:1]===r.id).map(([obj,org,text])=>{
      const peer=plan?teams.get(org):objects.get(obj);
      if(!peer)return '';
      return `<div class="dg-person"><a href="${route(plan?'participants':'site-plan',peer.id)}">${esc(plan?peer.label:peer.object)} ↗</a><small>${esc(text)}</small></div>`;
    }).join('');
    const contacts=new Set(topics.flatMap(z=>related(z.id,'contacts')));
    const members=pin?ids(pin).map(id=>objects.get(id)).filter(b=>b&&b!==r):[];
    const heading=plan?(pin?'Поз. '+pin.position+' · ':'')+'Этап '+groupOf(r):r.group;
    return `<button data-back>← Все результаты (${matches.length})</button>
      <small>${esc(heading)}</small><h2>${esc(label(r))}</h2>
      ${r.id?record(plan?'objects':'organizations',r.id,'Открыть карточку'):''}
      ${members.length?`<details class="dg-members"><summary>В составе позиции · ${members.length+1}</summary>${members.map(b=>`<button data-choose="${esc(b.id)}">${esc(b.object)}</button>`).join('')}</details>`:''}
      ${plan?'<section class="dg-library" aria-label="Документация объекта"></section>':''}
      ${plan&&!pin?'<p class="dg-warning">Позиция на этом листе не подтверждена.</p>':''}
      <p>${esc(plan?r.package:r.function)}</p>
      ${plan?`<small>${esc(r.status)}</small>`:`<small>${esc(r.contract)}</small>`}
      ${jobs?`<details class="dg-jobs" ${plan?'open':''}><summary>${plan?'Участники по объекту':'Объекты на генплане'}</summary>${jobs}</details>`:''}
      ${topics.length?`<h3>Дизайн · ${topics.length}</h3>${topics.map(z=>{
        const docs=related(z.id,'design-materials'),orgs=related(z.id,'organizations'),buildings=related(z.id,'objects');
        const references=d['design-materials'].filter(m=>docs.includes(m.id)).map(m=>m.doc_id?link(pdf(m),m.name):/^https:\/\/[^\s]+$/i.test(m.url)?link(m.url,m.name):record('design-materials',m.id,m.name));
        return `<details><summary>${esc(z.zone)}</summary><p>${esc(z.sketch)}</p><p>${esc(z.work)}</p><p><strong>${esc(z.action)}</strong></p>
          ${(plan?firms:d.objects).filter(k=>(plan?orgs:buildings).includes(k.id)).map(k=>`<a href="${route(plan?'participants':'site-plan',k.id)}">${esc(plan?k.label:k.object)}</a>`).join('')}
          ${references.join('')}${record('design-responsibilities',z.id,'Все основания')}</details>`;
      }).join('')}`:''}
      ${plan?(contacts.size?'<h3>Контакты по АИ</h3>'+d.contacts.filter(c=>contacts.has(c.id)).map(c=>person({...c,register:'contacts'})).join(''):''):
        `<h3>Специалисты · ${r.persons.length}</h3>${r.persons.slice().sort((a,b)=>Number(found(b))-Number(found(a))).map(person).join('')||'<small>В контакт-листе нет подтверждённой привязки.</small>'}`}`;
  }
  function found(p){return norm([p.name,p.email,p.roles?.join(' '),p.function,p.organization].join(' ')).includes(norm(q.value))}
  function selectList(){
    if(!plan&&!active){
      const staff=matches.flatMap(f=>f.persons.filter(p=>!norm(q.value)||found(p)||!f.persons.some(found))
        .map(p=>({p,f}))).sort((a,b)=>a.p.name.localeCompare(b.p.name,'ru'));
      side.innerHTML=`<h3>Контакты · ${staff.length}</h3>`+(staff.map(({p,f})=>
        `<button class="dg-item" data-choose="${esc(f.id)}" data-staff="${esc(p.name)}"><span>${esc(p.name)}
        <small>${esc(f.label)} · ${esc(p.roles[0])}</small></span></button>`).join('')||'<p>Контакты не найдены.</p>');
      side.scrollTop=0;return;
    }
    const frag=matches.map(r=>`<button class="dg-item" data-choose="${esc(r.id)}">
      <b>${esc(plan?pinFor(r.id)?.position||'·':r.persons.length)}</b><span>${esc(label(r))}<small>${esc(plan?(pinFor(r.id)?'Этап '+r.stage:'Без привязки'):r.brief)}</small></span></button>`).join('');
    side.innerHTML=active?details(active):`<h3>${plan?'Объекты':'Организации'} · ${matches.length}</h3>${frag||'<p>Совпадений нет. Измените поиск или фильтр.</p>'}`;
    if(plan&&active){
      mountLibrary(side.querySelector('.dg-library'),project,active,d.object_library);
    }
    side.scrollTop=0;
  }
  function draw(focus=false){
    const query=norm(q.value);
    matches=all.filter(r=>(!filter.value||(filter.value==='_'?!pinFor(r.id):groupOf(r)===filter.value))&&(
      !query||norm([label(r),r.position,plan?pinFor(r.id)?.position:'',r.name,r.function,r.brief,r.group,r.aliases,
        (d.assignments||[]).filter(job=>job[plan?0:1]===r.id).map(([o,f])=>plan?teams.get(f)?.label:objects.get(o)?.object).join(' '),
        zoneList(r.id,plan?'objects':'organizations').map(z=>z.zone).join(' ')].join(' ')).includes(query)
        ||(!plan&&(r.persons.some(found)||[...r.names].some(n=>n.includes(query))))));
    if(active&&!matches.includes(active))active=null;
    if(plan){
      const visible=pins.filter(p=>ids(p).some(id=>matches.includes(objects.get(id))));
      chart.update?.(visible,active?.id,focus);
      get('.dg-foot').textContent=`Позиций на плане: ${visible.length}   ·   Карточек без привязки: ${matches.filter(r=>!pinFor(r.id)).length}.   Охра обозначает прежнюю или уточняемую позицию. Точки раскрываются при увеличении.`;
    }else{
      const bundles=group(matches,r=>r.group);
      const peers=active?(d.partners||[]).filter(([a,b])=>a===active.id||b===active.id).map(([a,b,basis])=>{
        const other=teams.get(a===active.id?b:a);
        return other?`<button data-choose="${esc(other.id)}"><strong>${esc(other.label)}</strong><small>${esc(basis)}</small></button>`:'';
      }).join(''):'';
      main.innerHTML=`<div class="dg-branches">
      ${peers?`<div class="dg-focus"><div class="dg-root">${esc(active.label)} · Рабочие связи</div><div class="dg-tree"><section><h3>С кем взаимодействует</h3>${peers}</section></div></div>`:''}
      <div class="dg-root">${esc(document.querySelector('#project-name').textContent)} · Организаций ${matches.filter(f=>f.id).length}</div><div class="dg-tree">
      ${[...bundles].map(([name,items])=>`<section><h3>${esc(name)}</h3>${items.map(f=>`<button data-choose="${esc(f.id)}" aria-pressed="${f===active}">
        <strong>${esc(f.label)}</strong><small>${esc(f.brief)}</small></button>`).join('')}</section>`).join('')}</div></div>`;
      get('.dg-foot').textContent='Группировка по направлениям работы. Договорные отношения указаны в карточках организаций.';
    }
    selectList();
  }
  function choose(id,focus){
    active=all.find(r=>r.id===id);
    if(active&&!matches.includes(active)){q.value='';filter.value=''}
    const loc=new URL(location.href);
    loc.searchParams.delete('docs');
    if(active?.id)loc.searchParams.set('pick',active.id);else loc.searchParams.delete('pick');
    history.replaceState(history.state,'',loc);
    const y=main.scrollTop;
    draw(focus);
    if(!plan)main.scrollTop=active?0:y;
    if(active&&matchMedia('(max-width:760px)').matches)side.scrollIntoView({block:'nearest'});
  }
  host.onclick=e=>{
    const b=e.target.closest('button');
    if(!b)return;
    if(b.hasAttribute('data-choose')){
      choose(b.dataset.choose,true);
      if(b.dataset.staff){
        const node=[...side.querySelectorAll('.dg-person')].find(el=>el.querySelector('strong')?.textContent.startsWith(b.dataset.staff));
        if(node){node.classList.add('dg-current');side.scrollTop=node.offsetTop-15}
      }
    }
    if(b.hasAttribute('data-back'))choose(null,false);
    if(b.hasAttribute('data-clear')){filter.value=q.value='';choose(null,false);main.querySelector('[data-zoom="0"]')?.click()}
  };
  q.oninput=filter.onchange=()=>{choose(null,false);main.scrollTop=0};
  draw(Boolean(active));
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
