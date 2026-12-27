import {packages} from '/cde-packages.js'
// Remote credentials stay in this mounted screen. Only explicit clicks contact a server.
if(!document.querySelector('link[href="/cde.css"]')){
  const sheet=document.createElement('link')
  sheet.href='/cde.css'
  sheet.rel='stylesheet'
  document.head.append(sheet)
}
const icons={
  folder:'M2 6a2 2 0 0 1 2-2h6l2 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2z M2 10h20',
  file:'M5 3h9l5 5v13H5z M14 3v6h5 M9 13h6 M9 17h4', cloud:'M6 18a5 5 0 1 1 0-10 7 7 0 0 1 13 3 4 4 0 0 1 0 7z',
  server:'M3 4h18v6H3z M3 14h18v6H3z M7 7h1 M7 17h1',
  pull:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  history:'M3 5v5h5 M3 10a9 9 0 1 1 2 8 M12 7v5l3 2'
}
const icon=name=>`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${icons[name]}"/></svg>`
const size=n=>n==null?'—':n<1024?n+' Б':n<1048576?Math.ceil(n/1024)+' КБ':(n/1048576).toFixed(1)+' МБ'
const states={new:'На сервере',folder:'Папка',changed:'Есть изменения',cached:'Есть копия',missing:'Нет в папке',local:'В проекте'}
const date=s=>new Date(s).toLocaleDateString('ru-RU',{day:'numeric',month:'short',year:'numeric'})
const roles={owner:'Владелец',publisher:'Издатель',editor:'Редактор',reader:'Читатель',blocked:'Нет доступа',legacy:'Только чтение'}
const phases={draft:'Рабочая',shared:'На выдачу',sending:'Идёт запись',conflict:'Конфликт',uncertain:'Проверить запись',published:'Опубликовано',withdrawn:'Отозвано',review:'Ответ по описи',notice:'Уведомление',recall:'Отзыв копии'}
const buttons={share:'Передать на выдачу',publish:'Опубликовать',verify:'Проверить запись',withdraw:'Отозвать'}
const modelLink=(project,snapshot)=>'/?'+new URLSearchParams({project,snapshot:snapshot.dataset_id})+'#models'
export async function mount(host,project,esc,invalidate){
  const $=s=>host.querySelector(s)
  const base='/api/structure/cde?'+new URLSearchParams({project_id:project})
  async function get(url,options){
    const res=await fetch(url,options),data=await res.json()
    if(!res.ok)throw Error(data.error||'Не удалось получить данные')
    return data
  }
  async function post(data){
    const {write_token}=await get('/api/structure/config')
    if(!host.isConnected)throw Error('Раздел закрыт')
    return get(base,{method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':write_token},body:JSON.stringify(data)})
  }
  const params=new URL(location.href).searchParams
  let state=await get(base),sources=state.sources,source=sources.find(s=>s.id===params.get('store'))||sources[0]
  let packs,items=[],versions=[],folder='',auth={},live=false,busy=false,pane=params.has('benchmarks')?'benchmarks':params.get('package')?'packages':params.get('issue')?'issues':'files'
  const editor=()=>['owner','publisher','editor'].includes(source.role)
  const publisher=()=>['owner','publisher'].includes(source.role)
  const chosen=new Set()
  host.className='cde'
  host.innerHTML=`<div class="cde-layout"><aside><div class="cde-title"><h2>Хранилища</h2></div>
    <div data-sources></div><button data-connect>＋ Подключить</button>
    <p>Файлы попадают в проект по выбору. Новые редакции публикуются отдельно от исходников.</p></aside>
    <section><div data-header></div><div data-tabs></div><div class="cde-status" role="status" hidden></div>
    <div data-tools></div><div data-files></div><div data-foot></div></section></div><dialog class="cde-dialog"></dialog>`
  const dialog=$('dialog')
  const status=(msg,err=false)=>{
    const node=$('[role=status]')
    node.hidden=!msg
    node.textContent=msg
    node.classList.toggle('bad',err)
  }
  function sides(){
    $('[data-sources]').innerHTML=sources.map((s,i)=>`<button data-index="${i}" aria-pressed="${source?.id===s.id}">${icon(s.kind==='smb'?'server':'cloud')}<span>${esc(s.name)}<small>${s.kind==='smb'?'SMB / Samba':'WebDAV'}</small></span></button>`).join('')
  }
  function panel(){
    sides()
    chosen.clear()
    if(!source){
      $('[data-header]').innerHTML=`<div class="cde-welcome"><h2>Добавьте папку проекта</h2>
      <p>Выберите, где команда хранит чертежи, модели и переписку.</p>
      <div>${['webdav','smb'].map((k,i)=>`<button data-connect="${k}">${icon(i?'server':'cloud')}<strong>${i?'SMB / Samba':'WebDAV'}</strong>
      <small>${i?'Сетевая папка Windows':'Адрес папки по HTTPS'}</small></button>`).join('')}</div></div>`
      return
    }
    const parts=folder?folder.split('/'):[]
    $('[data-header]').innerHTML=`<div class="cde-title"><div><small>${live?'Сервер':'Локальные копии'} · ${roles[source.role]}</small>
      <h2>${esc(source.name)}</h2></div><button class="cde-primary" data-open>${live?'Обновить список':'Открыть сервер →'}</button></div>
      ${live&&pane==='files'?`<div class="cde-crumbs"><button data-local>Копии проекта</button><button data-path="">Корень</button>
        ${parts.map((p,i)=>`<span>/</span><button data-path="${esc(parts.slice(0,i+1).join('/'))}">${esc(p)}</button>`).join('')}</div>`:
        `<div class="cde-address">${esc(source.address)}</div>`}`
    const active=state.issues.filter(i=>!['withdrawn','published'].includes(i.state)).length
    $('[data-tabs]').innerHTML=[['files','Файлы'],['packages','Комплекты'],['issues','Выдача'+(active?' · '+active:'')],['benchmarks','Реперы'],['access','Доступ']].map(([key,title])=>
      `<button data-pane="${key}" aria-pressed="${key===pane}">${title}</button>`).join('')
    if(pane!=='files'){
      $('[data-tools]').innerHTML=''
      $('[data-foot]').textContent=''
      packs=packages({state,source,versions,project,esc,folder,form,post,editor:editor(),publisher:publisher(),live,dialog,advance,focus:Number(params.get('package'))})
      $('[data-files]').innerHTML=pane==='packages'?packs.html():pane==='issues'?issues():pane==='benchmarks'?benchmarks():permissions()
      if($('[data-map]'))packs.mount($('[data-map]'),get)
      return
    }
    $('[data-tools]').innerHTML=`<input type="search" aria-label="Поиск по именам" placeholder="Найти по имени…">
      ${live&&editor()?'<div><button data-create>＋ Новый файл</button> <button data-pull class="cde-primary" disabled></button></div>':'<a href="#documents">Все документы ↗</a>'}`
    $('input[type=search]').oninput=files
    files()
  }
  function benchmarks(){
    const marks=state.benchmarks||[]
    const title={active:'Действует',expired:'Срок истёк',replaced:'Заменён'}
    const cards=marks.filter(m=>m.state!=='replaced').map(m=>{
      const history=marks.filter(r=>r.name.toLowerCase()===m.name.toLowerCase())
      const related=state.surveys.filter(s=>s.vertical?.benchmark.toLowerCase()===m.name.toLowerCase())
      return `<article class="pack-card">
        <div class="pack-top"><div><small>Паспорт № ${m.id} · ${esc(m.datum)}</small>
          <h3>${esc(m.name)} · ${m.height_m.toLocaleString('ru-RU',{minimumFractionDigits:3,maximumFractionDigits:8})} м</h3></div>
          <b class="${m.state==='expired'?'bad':''}">${title[m.state]}</b></div>
        <p>Класс точности · ${esc(m.accuracy)}　 Действует с ${m.since} по ${m.until}</p>
        <div class="pack-origin">${esc(m.basis)}</div>
        ${related.map(s=>`<p><a target="_blank" rel="noopener" href="/api/structure/cde/alignment?${esc(new URLSearchParams({project_id:project,source_id:source.id,previous:s.previous,version:s.version,survey:s.id}).toString())}">${esc(s.filename)} ↗</a> · ${esc(s.outdated||s.vertical.outdated||'Привязан')}</p>`).join('')}
        <details><summary>История · ${history.length}</summary>${history.map(r=>`<p>№ ${r.id} · ${r.height_m} м · ${esc(r.datum)} · ${esc(r.accuracy)} · ${r.since} — ${r.until} · ${esc(r.basis)} · ${esc(r.actor)}</p>`).join('')}</details>
        ${publisher()?`<button data-mark="${m.id}">Новая редакция</button>`:''}</article>`
    })
    return `<div class="pack-header"><b>Паспорта реперов · ${cards.length}</b>${publisher()?'<button class="cde-primary" data-mark="0">＋ Новый паспорт</button>':''}</div>
      ${cards.join('')||'<p>Добавьте исходный репер из геодезической документации для проверки отметок.</p>'}`
  }
  function editMark(id){
    const m=state.benchmarks.find(x=>x.id===id)||{}
    form(id?'Редакция паспорта':'Паспорт репера',`
      <div class="pack-fields"><label>Репер<input name="name" required maxlength="160" ${id?'readonly':''} value="${esc(m.name||'')}"></label>
      <label>Система высот<input name="datum" required maxlength="180" value="${esc(m.datum||'')}"></label>
      <label>Отметка, м<input inputmode="decimal" name="height_m" required value="${m.height_m??''}"></label>
      <label>Класс точности<input name="accuracy" required maxlength="100" value="${esc(m.accuracy||'')}"></label>
      <label>Действует с<input type="date" name="since" required></label>
      <label>По включительно<input type="date" name="until" required></label></div>
      <label>Основание отметки<input name="basis" required maxlength="500" placeholder="Акт, дата, номер и лист"></label>
      <p>После сохранения перепроверьте привязанные высоты. История измерений сохранится.</p>`,
      'Сохранить паспорт',fields=>post({action:'benchmark',source_id:source.id,fields:{...fields,expected:id}}))
  }
  function files(){
    const search=$('input[type=search]').value.toLocaleLowerCase('ru')
    const visible=items.map((r,i)=>({...r,i})).filter(r=>r.path.toLocaleLowerCase('ru').includes(search))
    const button=$('[data-pull]')
    if(button){
      button.disabled=!chosen.size
      button.innerHTML=icon('pull')+(chosen.size?'Получить · '+chosen.size:'Получить файлы')
    }
    $('[data-files]').innerHTML=visible.length?`<div class="cde-row cde-head"><span>Имя</span><span>Размер</span><span>Состояние</span><span></span></div>`+
      visible.map(r=>{
        const local=r.local,leaf=live?r.path.split('/').at(-1):r.path
        const title=`${icon(r.folder?'folder':'file')}<span>${esc(leaf)}</span>`
        const select=live&&editor()&&!r.folder&&r.status!=='missing'
        const preview=local?.index_status==='text_indexed'
        const model=local?.format
        return `<div class="cde-row ${chosen.has(r.path)?'picked':''}"><div>
          ${select?`<input type="checkbox" aria-label="${esc(leaf)}" data-pick="${r.i}" ${chosen.has(r.path)?'checked':''}>`:''}
          ${r.folder?`<button class="dir" data-path="${esc(r.path)}">${title}</button>`:
            model?`<button data-model="${local.version}" title="Данные модели">${title}</button>`:
            preview?`<button data-source="${esc(JSON.stringify({doc_id:local.doc_id,sha256:local.sha256,page_number:1}))}" title="Открыть локальную копию">${title}</button>`:
            select?`<button data-select="${r.i}">${title}</button>`:`<span>${title}</span>`}</div>
          <small>${size(r.size)}</small><span class="cde-tag" data-state="${r.status}">${model&&['local','cached'].includes(r.status)?model+(local.snapshot?' · Снимок':' · Прочитать'):local&&!preview&&r.status==='local'?'Без текста':states[r.status]}</span>
          ${local?`<button class="cde-history" data-history="${r.i}" aria-label="История ${esc(leaf)}" title="История редакций">${icon('history')}</button>`:'<span></span>'}</div>`
      }).join(''):`<div class="cde-welcome">${search?'Совпадений нет':live?'Папка пуста':'Откройте сервер и выберите файлы для проекта.'}</div>`
    $('[data-foot]').textContent=`Показано ${visible.length} из ${items.length}${live?' · Для проверки содержимого получите файл повторно.':' · Изменения на сервере не проверялись.'}`
  }
  async function inventory(){
    const result=await get(base+'&source_id='+encodeURIComponent(source.id))
    state=result
    versions=result.versions
    sources=result.sources
    source=sources.find(s=>s.id===source.id)
  }
  async function local(){
    auth={};folder='';live=false;status('')
    if(source){
      await inventory()
      items=[...new Set(versions.map(v=>v.path))].map(path=>{
        const v=versions.find(x=>x.path===path)
        return {path,status:'local',size:v.size,local:v}
      })
    }
    panel()
  }
  async function run(task){
    if(busy)return
    busy=true
    host.setAttribute('aria-busy','true')
    host.querySelector('.cde-layout').inert=true
    status('Загрузка…')
    const submit=dialog.querySelector('[type=submit]')
    if(submit)submit.disabled=true
    try{await task()}catch(e){
      status(e.message,true)
      if(dialog.open&&dialog.querySelector('output'))dialog.querySelector('output').textContent=e.message
    }finally{
      if(submit)submit.disabled=false
      busy=false
      host.removeAttribute('aria-busy')
      host.querySelector('.cde-layout').inert=false
    }
  }
  async function read(action,path='',params={}){
    const result=await post({action,source_id:source?.id,folder:path,...(action==='connect'?{}:auth),...params})
    if(action==='connect')auth={user:params.user,password:params.password}
    source=result.source;items=result.items;folder=path;live=true
    if(dialog.open)dialog.close()
    await inventory()
    panel()
    status('')
    if(action==='pull'){
      invalidate()
      const failed=result.results.filter(x=>x.error)
      const ok=result.results.filter(x=>!x.error)
      status(`Получено ${ok.length} · Новых редакций ${ok.filter(x=>x.changed).length} · С текстом ${ok.filter(x=>x.index_status==='text_indexed').length}${failed.length?' · Ошибок '+failed.length+' · '+failed[0].path+' — '+failed[0].error:''}`,!!failed.length)
    }
  }
  function issues(){
    const focus=Number(params.get('issue'))
    const queue=[...state.issues].sort((a,b)=>Number(b.id===focus)-Number(a.id===focus))
    return (!live&&queue.some(i=>['shared','sending','uncertain'].includes(i.state))?
      '<p class="cde-tip">Для публикации и сверки нажмите «Открыть сервер».</p>':'')+
    (queue.map(i=>{
      const link='/api/structure/cde/file?'+new URLSearchParams({project_id:project,source_id:source.id,issue:i.id})
      const actions=[]
      if(i.state==='draft'&&editor())actions.push('share')
      if(publisher()){
        if(live&&i.state==='shared')actions.push('publish')
        if(live&&['uncertain','sending'].includes(i.state))actions.push('verify')
        if(['draft','shared','conflict'].includes(i.state))actions.push('withdraw')
      }
      return `<article class="cde-issue" data-phase="${i.state}">
        <div><small>№ ${i.id} · ${date(i.created_at)} · ${esc(i.author)}</small>
          <strong>${esc(i.destination)}</strong>${i.base_version?`<small>Из файла ${esc(i.path)}</small>`:''}
          ${i.recipient?`<small>Получатель · ${esc(i.recipient)}</small>`:''}</div>
        <b>${i.superseded?'Есть новая редакция':phases[i.state]}</b>
        ${i.message?`<small>${esc(i.message)}</small>`:''}
        <div class="cde-actions">${actions.map(a=>`<button data-act="${a}" data-issue="${i.id}" class="${a==='withdraw'?'':'cde-primary'}">${buttons[a]}</button>`).join('')}
        <a href="${esc(link)}" download>Скачать · ${size(i.size)}</a></div>
        <details><summary>История выдачи</summary>${state.events.filter(e=>e.issue===i.id).map(e=>
          `<p>${new Date(e.recorded_at).toLocaleString('ru-RU')} · ${esc(e.actor)} · ${e.state==='received'?'Получено':phases[e.state]}<br>${esc(e.reason)}</p>`).join('')}
          <small>SHA-256 · ${esc(i.sha256)}</small></details></article>`
    }).join('')||'<div class="cde-welcome">Выдач пока нет. Откройте сервер и нажмите «Новый файл» или выберите «Новая редакция» в истории документа.</div>')
  }
  function permissions(){
    return `<p class="cde-tip">${esc(state.account)} · ${roles[source.role]}. Права относятся к операциям СОД в Увязке. Сетевой сервер проверяет доступ отдельно.</p>
      ${source.role==='legacy'?`<details><summary>Как назначить владельца старого подключения</summary><p>Администратор проекта выполняет команду в локальной консоли под учётной записью владельца.</p><code>uvyazka cde-init-owner ${esc(project)} ${esc(source.id)}</code></details>`:''}
      ${source.role==='owner'?`<button data-manage class="cde-primary">＋ Назначить роль</button>
      ${state.members.map(m=>`<div class="cde-member"><strong>${esc(m.account)}</strong>${roles[m.role]}${m.role==='owner'?'':`<button data-manage="${esc(m.account)}">Изменить</button>`}</div>`).join('')}`:''}
      <p class="cde-tip">Читатель просматривает файлы. Редактор получает копии и готовит выдачу. Издатель публикует и отзывает. Владелец управляет доступом.</p>
      ${source.role==='owner'?`<details><summary>История прав</summary>${state.events.filter(e=>!e.issue).map(e=>
        `<p>${date(e.recorded_at)} · ${esc(e.actor)} · ${roles[e.state]} · ${esc(e.reason)}</p>`).join('')}</details>`:''}`
  }
  function form(title,content,submit,handler){
    dialog.innerHTML=`<form><div class="cde-title"><h2>${esc(title)}</h2><button type="button" data-close aria-label="Закрыть">×</button></div>
      ${content}<output role="alert"></output>${submit?`<button type="submit" class="cde-primary">${submit}</button>`:''}</form>`
    dialog.querySelector('form').onsubmit=e=>{
      e.preventDefault()
      if(!handler)return
      const values=Object.fromEntries(new FormData(e.target))
      run(async()=>{
        const result=await handler(values)
        if(dialog.open)dialog.close()
        if(!host.isConnected)return
        if(live){
          await inventory()
          panel()
          if(result?.state==='published'){
            try{await read('list',folder)}
            catch{status('Выпуск проверен. Не удалось обновить список папки.',true);return}
          }
        }
        else await local()
        if(result?.package)$('[data-pack-id="'+result.package+'"]')?.scrollIntoView({block:'center'})
        if(result?.message)status(result.message,result.state!=='published')
      })
    }
    if(!dialog.open)dialog.showModal()
  }
  function upload(version){
    form(version?'Новая редакция':'Новый файл',`<p>${esc(version?.path||folder||source.name)}</p>
      <label>Файл с компьютера<input name="file" type="file" required></label>
      <small>Сначала сохранится рабочая копия в проекте. Публикация на сервере выполняется отдельно. До 512 МиБ.</small>`,
      'Сохранить рабочую копию',async({file})=>{
        if(!file.size||file.size>512*1024*1024)throw Error('Выберите непустой файл до 512 МиБ')
        const path=version?.path||[folder,file.name].filter(Boolean).join('/')
        if(version&&path.split('.').at(-1).toLowerCase()!==file.name.split('.').at(-1).toLowerCase())
          throw Error('Расширение файла должно совпадать с исходным')
        const q=new URLSearchParams({project_id:project,source_id:source.id,path})
        if(version)q.set('version',version.version)
        const {write_token}=await get('/api/structure/config')
        if(!host.isConnected)return
        await get('/api/structure/cde/draft?'+q,{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Uvyazka-Token':write_token},body:file})
        pane='issues'
      })
  }
  const reason='<label>Основание<input name="reason" maxlength="500" required></label>'
  function manage(account){
    const selected=state.members.find(m=>m.account===account)?.role||'reader'
    form('Доступ к хранилищу',`<label>Учётная запись ОС<input name="account" required value="${esc(account)}" placeholder="ДОМЕН\\пользователь" ${account?'readonly':''}></label>
      <label>Роль<select name="level">${['reader','editor','publisher','blocked'].map(r=>`<option value="${r}" ${selected===r?'selected':''}>${roles[r]}</option>`).join('')}</select></label>${reason}`,
      'Сохранить права',v=>post({action:'grant',source_id:source.id,...v}))
  }
  function advance(action,i){
    const pack=state.packages.find(p=>p.issue===i.id)
    form(buttons[action],`<p>${esc(source.name)} · ${esc(i.destination)} · ${size(i.size)}</p>
      ${action==='publish'?`<p>На сервере будет создан отдельный файл. Исходная редакция сохранится.</p>
        <label>Получатель<input name="recipient" required maxlength="250" ${pack?'readonly':''} value="${esc(pack?.recipient||'')}"></label>`:''}
      ${action==='verify'?'<p>Сверим содержимое без повторной записи.</p>':''}${reason}`,
      action==='publish'?'Записать на сервер':buttons[action],async v=>{
        const result=await post({action,source_id:source.id,issue:i.id,...v,...(['verify','publish'].includes(action)?auth:{})})
        if(result.state==='published')invalidate()
        return result
      })
  }
  function modelInfo(v){
    const previous=versions.find(x=>x.version===v.previous)
    const candidates=versions.filter(x=>x.version!==v.version&&x.snapshot&&x.format===v.format)
    const comparison=!v.snapshot||!candidates.length?'':`<label>С чем сравнить
      <select data-earlier>${previous?.snapshot?'':'<option value="">Выберите исходный снимок</option>'}
        ${candidates.map(x=>`<option value="${x.version}" ${previous?.version===x.version?'selected':''}>№ ${x.version} · ${esc(x.path)}</option>`).join('')}</select></label>
      ${v.format==='IFC'?'<label>Сопоставить по<select data-match><option value="native">IFC GlobalId</option><option value="tag">Уникальная марка IFC Tag</option></select></label>':''}
      <p><button type="button" data-compare="${v.version}">Сравнить редакции</button></p>`
    const labels={elements:'Элементы',layers:'Слои',layouts:'Листы',blocks:'Блоки',levels:'Уровни',types:'Типы',relationships:'Связи',views:'Виды',schedules:'Спецификации',systems:'Системы'}
    const summary=v.snapshot?`<div class="cde-counts">${Object.entries(v.snapshot.counts).map(([k,n])=>`<span>${labels[k]||esc(k)}<b>${n.toLocaleString('ru-RU')}</b></span>`).join('')}</div>
      ${v.snapshot.measures?`<p>Величины IFC · ${v.snapshot.measures.total} · Без пересчёта · ${v.snapshot.measures.unknown}</p>`:''}
      <a href="${esc(modelLink(project,v.snapshot))}">Открыть данные и свойства ↗</a>
      ${['DWG','DXF'].includes(v.format)?`<p><a target="_blank" rel="noopener" href="/api/structure/cde/points?${esc(new URLSearchParams({project_id:project,source_id:source.id,version:v.version}).toString())}">Карта точек XYZ ↗</a></p>`:''}`:''
    form(v.format+' · Данные модели',`<p>${esc(v.path)}</p>${summary}${comparison}
      <p>Локальное чтение. Доступность свойств зависит от формата и версии файла.</p>`,
      v.snapshot?'Обновить снимок':'Прочитать модель',async()=>{
        status('Читаем модель…')
        const result=await post({action:'model',source_id:source.id,version:v.version})
        if(host.isConnected)location.href=modelLink(project,result)
      })
  }
  async function compare(version,previous,match,offset){
    if(!previous)throw Error('Выберите исходный снимок')
    const q=new URLSearchParams({project_id:project,source_id:source.id,version,previous,match,offset})
    const data=await get('/api/structure/cde/changes?'+q)
    if(!dialog.open)return
    status('')
    const labels={added:'Только в новой',removed:'Только в прежней',changed:'Изменились',same:'Без изменений'}
    const ids={tag:'IFC Tag',global_id:'IFC GlobalId',unique_id:'Revit UniqueId',native_guid:'Navisworks GUID',handle:'CAD Handle'}
    const names={category:'Категория',name:'Имя',layer:'Слой',startPoint:'Начало',endPoint:'Конец',start:'Начало',end:'Конец',attributes:'Атрибуты',property_sets:'Свойства',measures:'Величины'}
    const units=data.units.map(unit=>({mm:'мм',cm:'см',m:'м',km:'км'}[unit]||'не заданы'))
    const format=value=>{
      if(value===null)return 'Нет поля'
      try{
        const x=JSON.parse(value)
        if(Array.isArray(x)&&x.every(Number.isFinite))return '('+x.map(String).join(', ')+')'
        if(x===null)return 'Нет значения'
        if(typeof x==='string')return x||'Пустая строка'
        if(typeof x==='boolean')return x?'Да':'Нет'
        if(typeof x==='object')return 'См. свойства'
      }catch{return 'См. свойства'}
      return value
    }
    const field=f=>`<div class="cde-delta"><small>${esc(f.path.filter(k=>k!=='properties').map(k=>Object.hasOwn(names,k)?names[k]:k).join(' / '))}</small>
      <span>${esc(format(f.before))}${f.delta_mm?' '+units[0]:f.measurement?' '+esc(f.measurement.before_unit):''}</span> → <b>${esc(format(f.after))}${f.delta_mm?' '+units[1]:f.measurement?' '+esc(f.measurement.after_unit):''}</b>
      ${f.measurement?`<small>${esc(f.measurement.label)}</small>`:''}
      ${f.delta_mm?`<small>Δ по INSUNITS · ${esc(f.delta_mm.join(' / '))} мм</small>`:''}</div>`
    const link=(id,text)=>`<a href="${esc(modelLink(project,{dataset_id:id}))}">${text} ↗</a>`
    const object=(dataset,oid,text)=>oid?`<a href="/?${esc(new URLSearchParams({project,snapshot:dataset,model_object:oid}).toString())}#models">${text} ↗</a>`:''
    const page=(n,label)=>`<button type="button" data-compare="${version}" data-previous="${previous}" data-method="${match}" data-offset="${n}">${label}</button>`
    const title=id=>'№ '+id+' · '+versions.find(v=>v.version===id).path
    form('Сравнение · '+data.format,`<p>${link(data.before,esc(title(data.previous)))}<br>${link(data.after,esc(title(data.version)))}</p>
      <div class="cde-counts">${Object.entries(data.counts).map(([k,n])=>`<span>${labels[k]}<b>${n.toLocaleString('ru-RU')}</b></span>`).join('')}</div>
      <small>Сравнили прочитанные записи элементов по ${ids[data.identifier]}. Геометрию и соответствие проекту нужно проверить отдельно.</small>
      <p>Без однозначного ID · ${data.unmatched_before} / ${data.unmatched_after}</p>
      <p><a download href="/api/structure/cde/changes?${esc(q.toString())}&amp;download=html">Скачать сравнение ↓</a></p>
      ${data.identifier==='handle'?`<div class="pack-origin"><a target="_blank" rel="noopener" href="/api/structure/cde/alignment?${esc(q.toString())}">Совместить чертежи XY ↗</a>
        <small>Шторка, наложение и проверка по точкам · <a download href="/api/structure/cde/alignment?${esc(q.toString())}&amp;download=html">Скачать HTML ↓</a></small></div>`:''}
      ${data.identifier==='handle'?`<small>INSUNITS · ${units.join(' → ')}. Пересчёт координат предполагает соответствие единиц вставки размерам чертежа.</small>`:''}
      ${data.examples.length?`<p>Различия · ${data.offset+1}–${data.offset+data.examples.length}</p>`:''}
      ${data.examples.map(e=>`<div class="cde-version"><b>${esc(e.label)} · ${esc(e.identity)}</b> · ${labels[e.state]}
        ${(e.fields||[]).map(field).join('')}${e.more?'<small>Показаны первые пять полей.</small>':''}
        <div class="cde-pair">${object(data.before,e.before_object,'Было')} ${object(data.after,e.after_object,'Стало')}</div></div>`).join('')}
      ${data.offset?page(data.offset-30,'Назад'):''} ${data.next_offset?page(data.next_offset,'Далее'):''}`)
    dialog.scrollTop=0
  }
  function configure(kind,existing=false){
    dialog.innerHTML=`<form autocomplete="off"><div class="cde-title"><h2>${existing?esc(source.name):'Подключить хранилище'}</h2><button type="button" data-close aria-label="Закрыть">×</button></div>
      ${existing?`<p>${esc(source.address)}</p>`:`<label>Протокол<select name="kind"><option value="webdav">WebDAV</option><option value="smb">SMB / Samba</option></select></label>
      <label>Название<input name="name" required maxlength="120" placeholder="Документы заказчика"></label>
      <label>Адрес папки<input name="address" required maxlength="2048"></label>`}
      <div data-login><label>Логин<input name="user" autocomplete="off"></label>
      <label>Пароль приложения<input name="password" type="password" autocomplete="new-password"></label>
      <small>Для открытых папок оставьте поля пустыми. Пароль используется только в этом разделе до выхода из него.</small></div>
      <p data-unc>Подключение с правами текущей учётной записи Windows. Используйте доверенный сетевой ресурс.</p>
      <output role="alert"></output><button type="submit" class="cde-primary">Открыть папку →</button></form>`
    const f=dialog.querySelector('form')
    function set(k){
      kind=k
      $('[data-login]').hidden=k==='smb'
      $('[data-unc]').hidden=k!=='smb'
      if(!existing)f.elements.address.placeholder=k==='smb'?'\\\\server\\share\\Проект':'https://cloud.example.ru/dav/Проект/'
    }
    if(!existing){
      f.elements.kind.value=kind
      f.elements.kind.onchange=()=>set(f.elements.kind.value)
    }
    set(kind)
    f.onsubmit=e=>{
      e.preventDefault()
      const info=Object.fromEntries(new FormData(f))
      const credentials=kind==='webdav'?{user:info.user,password:info.password}:{user:'',password:''}
      run(async()=>{
        await read(existing?'list':'connect','',{...credentials,...(existing?{}:{kind,name:info.name,address:info.address})})
        auth=credentials
        f.reset()
      })
    }
    dialog.showModal()
  }
  host.onclick=e=>{
    const b=e.target.closest('button')
    if(!b||busy)return
    const d=b.dataset
    if('close' in d)return dialog.close()
    if('index' in d)return run(async()=>{pane='files';source=sources[+d.index];await local()})
    if('pane' in d){pane=d.pane;status('');panel();return}
    if('mark' in d)return editMark(Number(d.mark))
    if('command' in d)return packs.command(d.command,Number(d.pack))
    if('create' in d)return upload()
    if('revision' in d)return upload(versions.find(v=>v.version===+d.revision))
    if('manage' in d)return manage(d.manage)
    if('act' in d)return advance(d.act,state.issues.find(i=>i.id===+d.issue))
    if('model' in d)return modelInfo(versions.find(v=>v.version===+d.model))
    if('compare' in d)return run(()=>compare(d.compare,d.previous||$('[data-earlier]')?.value,d.method||$('[data-match]')?.value||'native',d.offset||0))
    if('connect' in d)return configure(d.connect||'webdav')
    if('open' in d){
      if(!live&&source.kind==='webdav'&&!source.address.startsWith('http://127.0.0.1:'))return configure(source.kind,true)
      return run(()=>read('list',folder))
    }
    if('local' in d)return run(local)
    if('path' in d)return run(()=>read('list',d.path))
    if('select' in d)return $('[data-pick="'+d.select+'"]').click()
    if('pull' in d){
      const expected=Object.fromEntries(items.filter(r=>chosen.has(r.path))
        .map(({path,tag,modified,size})=>[path,{tag,modified,size}]))
      return run(()=>read('pull',folder,{paths:[...chosen],expected}))
    }
    if('history' in d){
      const path=items[d.history].path
      dialog.innerHTML=`<div class="cde-title"><h2>Редакции в проекте</h2><button data-close>×</button></div><p>${esc(path)}</p>`+
        versions.filter(v=>v.path===path).map((v,i,rows)=>{
          const query=new URLSearchParams({project_id:project,source_id:source.id,version:v.version})
          return `<div class="cde-version"><a href="/api/structure/cde/version?${esc(query.toString())}" download>Скачать ↓</a>
            <b>Редакция ${rows.length-i}${i?'':' · Текущая'}</b><small>${date(v.received_at)} · ${size(v.size)}</small>
            ${v.snapshot?`<a href="${esc(modelLink(project,v.snapshot))}">Снимок ↗</a>`:''}
            <details><summary>Контрольная сумма</summary>${esc(v.sha256)}</details></div>`
        }).join('')
      if(editor())dialog.insertAdjacentHTML('beforeend',`<button data-revision="${items[d.history].local.version}" class="cde-primary">＋ Новая редакция</button>`)
      dialog.showModal()
    }
  }
  host.onchange=e=>{
    const i=e.target.dataset.pick
    if(i===undefined)return
    if(e.target.checked)chosen.add(items[i].path)
    else chosen.delete(items[i].path)
    files()
    $('[data-pick="'+i+'"]')?.focus({preventScroll:true})
  }
  dialog.onclose=()=>{if(!dialog.open)dialog.innerHTML=''}
  await run(local)
}
