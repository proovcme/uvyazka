const esc = value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function request(url,body,csrf){
  const res=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':csrf||''},body:JSON.stringify(body)}:{});
  const data=await res.json();
  if(res.status===401){location.reload();return}
  if(!res.ok)throw Error(data.error||'Не удалось выполнить операцию.');
  return data;
}

const login=document.querySelector('#team-login');
if(login){
  login.innerHTML=`<small>Увязка · Командный доступ</small><h1>Вход в проект</h1>
    <form><label>Логин<input name="login" required autocomplete="username" maxlength="100"></label>
    <label>Пароль<input type="password" name="password" required autocomplete="current-password" minlength="12" maxlength="256"></label>
    <details><summary>Первый вход или смена пароля</summary><p>Задайте пароль от 12 символов в поле выше и введите одноразовый код приглашения.</p>
    <label>Код приглашения<input name="code" autocomplete="off"></label></details>
    <p role="alert"></p><button class="wa-main">Войти</button></form>`;
  login.querySelector('form').onsubmit=async e=>{
    e.preventDefault();const button=login.querySelector('button');button.disabled=true;
    try{await request('/api/signin',Object.fromEntries(new FormData(e.target)));location.reload()}
    catch(error){login.querySelector('[role=alert]').textContent=error.message}
    finally{button.disabled=false}
  };
}


const scoped=document.querySelector('#team-scope');
if(scoped){
  let fingerprint,token;
  async function update(){
    try{
      const data=await request('/api/scope');
      if(!data)return;
      token=data.write_token;
      const key=JSON.stringify(data.rows);
      const changed=fingerprint!==undefined&&key!==fingerprint;
      if(fingerprint===key)return;
      fingerprint=key;
      const tasks=data.section==='meeting-actions';
      scoped.innerHTML=`<div class="wa-line"><strong>${esc(data.name)}</strong><button data-logout>Выйти</button></div>
        <p>${esc(data.organization)}</p><h2>${tasks?'Поручения':'Объекты'} · ${data.rows.length}</h2>
        <p role="status">${changed?'Данные обновились. ':''}Только чтение</p>
        ${data.rows.map(r=>`<article class="pc-entry"><div><strong>${esc(tasks?r.name:r.object)}</strong>
          <small>${esc(tasks?[r.status,r.due||'Без срока'].join(' · '):[r.position,r.stage].filter(Boolean).join(' · '))}</small></div></article>`).join('')||'<p>Связанных записей пока нет.</p>'}`;
      scoped.querySelector('button').onclick=async()=>{await request('/api/signout',{},token);location.assign('/')};
    }catch{fingerprint=undefined;scoped.textContent='Не удалось обновить список. Повторяем подключение…'}
    finally{setTimeout(update,30000)}
  }
  scoped.classList.add('pc');
  update();
}

const roleName={scoped:'По организации',reader:'Чтение',editor:'Редактор',disabled:'Отключён'};
const stamp=n=>new Date(1000*n).toLocaleString('ru-RU',{dateStyle:'short',timeStyle:'short'});
const noteList=notes=>notes.map(n=>`<article data-note-id="${esc(n.id)}"><strong>${esc(n.actor)}</strong> <small>${stamp(n.stamp)}</small><p>${esc(n.body)}</p></article>`).join('')||'<p>Сообщений пока нет.</p>';

export async function mount(host,project){
  const path='/api/sharing?'+new URLSearchParams({project_id:project});
  const data=await request(path);if(!data||!host.isConnected)return;
  const team=data.team,write=body=>request(path,body,data.write_token);
  const organizations=Object.entries(data.organizations||{});
  const sectionName={'meeting-actions':'Поручения',objects:'Объекты'};
  const admin=team?'':`<section class="wa-card"><h2>Доступ к проекту</h2>
    ${data.origin?`<a href="${esc(data.origin)}" target="_blank" rel="noopener noreferrer">${esc(data.origin)} ↗</a>
      ${data.origin.startsWith('http:')?'<p>Адрес работает на этом компьютере. Для других устройств нужен отдельный HTTPS-адрес.</p>':''}`:
      `<p>Запустите командный вход на сервере проекта.</p><code>uvyazka team ${esc(project)}</code>`}
    <h3>Пригласить участника</h3><form class="wa-line" data-invite>
      <label>Имя<input name="name" required maxlength="100" placeholder="Имя и фамилия"></label>
      <label>Логин<input required name="login" minlength="2" maxlength="100" placeholder="Почта или логин" autocapitalize="off"></label>
      <label>Права<select name="role"><option value="reader">Чтение</option><option value="editor">Редактор</option>${organizations.length?'<option value="scoped">По организации</option>':''}</select></label>
      <label data-limit hidden>Организация<select name="organization" disabled required><option value="">Выберите организацию</option>
      ${organizations.map(([id,n])=>`<option value="${esc(id)}">${esc(n)}</option>`).join('')}</select></label>
      <label data-limit hidden>Раздел<select name="section" disabled><option value="meeting-actions">Поручения</option><option value="objects">Объекты</option></select></label>
      <small data-limit hidden>Откроются все текущие и будущие записи раздела с прямой связью с этой организацией. Для поручений видны название, срок и статус. Для объектов видны наименование, позиция и этап.</small>
      <button class="wa-main">Создать код</button></form>
    <small>Чтение открывает все реестры проекта, контакты, схемы, материалы и поручения. Редактор также изменяет поручения и пишет в обсуждение.</small>
    <div data-code></div>
    <h3>Пользователи · ${data.members?.length}</h3>
    ${data.members?.map((m,i)=>`<article class="wa-line" data-user="${i}"><div><strong>${esc(m.name)}</strong>
      <small>${esc(m.login)} · ${roleName[m.role]}${m.organization?' · '+esc(data.organizations?.[m.organization]||'Организация удалена')+' · '+esc(sectionName[m.section]):''} · ${esc(m.state)}</small></div>
      ${!m.organization&&m.role!=='disabled'?`<button data-grant="role">${m.role==='reader'?'Дать редактирование':'Только чтение'}</button>`:''}
      <button data-grant="reset">Новый код</button>${m.role!=='disabled'?'<button data-grant="block">Закрыть доступ</button>':''}</article>`).join('')||'<p>Приглашений пока нет.</p>'}
    <details><summary>История доступа</summary>${data.events?.map(e=>`<p>${stamp(e.stamp)} · ${esc(e.actor)} · ${esc(e.action)}</p>`).join('')||'<p>Событий пока нет.</p>'}</details></section>`;
  host.innerHTML=`<div class="wa"><p role="alert"></p>${admin}
    ${team?`<div class="wa-card wa-line"><strong>${esc(team.name)} · ${roleName[team.role]}</strong><button data-logout>Выйти</button></div>`:''}
    <section class="wa-card"><h2>Обсуждение проекта</h2>
    ${team?.role==='reader'?'<p>Для отправки сообщений нужны права редактора.</p>':
    '<form class="wa-line" data-note><label>Сообщение для команды<textarea name="text" maxlength="2000" rows="2" required></textarea></label><button class="wa-main">Отправить</button></form>'}
    <div data-feed>${noteList(data.notes)}</div></section></div>`;
  const get=sel=>host.querySelector(sel);
  const note=new URL(location.href).searchParams.get('note');
  if(note&&/^\d+$/.test(note)){
    const item=get(`[data-note-id="${note}"]`);
    if(item){
      item.style.background='var(--uvyazka-accent-wash)';
      item.scrollIntoView({block:'center'});
    }
  }
  function warn(e){get('[role=alert]').textContent=e.message}
  async function change(body){
    const res=await write(body);
    if(!host.isConnected)return;
    await mount(host,project);
    if(res.code&&host.isConnected){
      get('[data-code]').innerHTML=`<p>Код для ${esc(res.login)} действует сутки и показывается один раз. Передайте его участнику лично.</p><code>${esc(res.code)}</code>`;
      get('[data-code]').scrollIntoView({block:'nearest'});
    }
  }
  const permissions=get('[name=role]');
  if(permissions)permissions.onchange=()=>{
    for(const node of host.querySelectorAll('[data-limit]')){
      node.hidden=permissions.value!=='scoped';
      const selector=node.querySelector('select');
      if(selector)selector.disabled=node.hidden;
    }
  };
  host.onsubmit=async e=>{
    e.preventDefault();const form=e.target,b=form.querySelector('button');b.disabled=true;
    try{
      const payload=Object.fromEntries(new FormData(form));
      if(form.hasAttribute('data-invite'))await change({action:'invite',...payload});
      else {const notes=await write({action:'note',...payload});get('[data-feed]').innerHTML=noteList(notes);form.reset()}
    }catch(error){warn(error)}finally{b.disabled=false}
  };
  host.onclick=async e=>{
    const b=e.target.closest('button');
    if(!b)return;
    try{
      if(b.hasAttribute('data-logout')){await request('/api/signout',{},data.write_token);location.assign('/');return}
      const action=b.dataset.grant;if(!action)return;
      const m=data.members[Number(b.closest('[data-user]').dataset.user)];
      if(!confirm(`${b.textContent} · ${m.name}? Текущие сеансы завершатся.${action==='reset'?' Прежний пароль перестанет действовать.':''}`))return;
      const role=m.organization?'scoped':action==='role'?(m.role==='reader'?'editor':'reader'):m.role==='disabled'?'reader':m.role;
      await change({action,role,revision:m.revision,login:m.login,organization:m.organization,section:m.section});
    }catch(error){warn(error)}
  };
  const feed=get('[data-feed]');
  async function tick(){
    if(!feed.isConnected)return;
    try{if(!document.hidden){const latest=await request(path);if(feed.isConnected)feed.innerHTML=noteList(latest.notes)}}catch(e){if(feed.isConnected)warn(e)}
    if(feed.isConnected)setTimeout(tick,12000);
  }
  setTimeout(tick,12000);
}
