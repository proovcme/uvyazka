(() => {
  const date = new Intl.DateTimeFormat('ru-RU',{dateStyle:'medium'});
  const escape = value => String(value ?? '').replace(/[&<>"']/g, char =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));

  async function request(path, options) {
    const response = await fetch(path,options);
    const data = await response.json();
    if(!response.ok)throw new Error(data.error);
    return data;
  }

  async function mount(host,{openProject,projectsChanged}) {
    const root = document.createElement('div');
    root.className = 'project-management';
    root.innerHTML = '<div class="project-management-top"><a class="button" href="#intake">Добавить проект</a><p role="status" data-message>Читаем список проектов…</p></div><div data-project-list></div>';
    host.replaceChildren(root);
    const list = root.querySelector('[data-project-list]');
    const message = root.querySelector('[data-message]');

    function render(projects) {
      list.innerHTML = [false,true].map(archived=>{
        const entries = projects.filter(project=>Boolean(project.archived_at)===archived);
        const title = archived?'Архив':'Активные проекты';
        const action = archived?'Восстановить выбранные':'Архивировать выбранные';
        return `<form class="panel project-management-group" data-archived="${archived}">
          <div class="panel-head"><h2>${title} <small>${entries.length}</small></h2>
            ${entries.length?`<button class="button" type="submit" disabled>${action}</button>`:''}</div>
          ${entries.length?`<label class="project-management-select"><input type="checkbox" data-select-all>Выбрать все</label><ul>${entries.map(project=>`
              <li><label><input type="checkbox" name="project" value="${escape(project.id)}"><span>
                <strong>${escape(project.name)}</strong>
                ${archived?`<small>В архиве с ${date.format(new Date(project.archived_at))}</small>`:project.location?`<small>${escape(project.location)}</small>`:''}
              </span></label>${archived?'':`<button class="source-button" type="button" data-open-project="${escape(project.id)}">Открыть →</button>`}</li>`).join('')}</ul>`
            :`<p class="project-management-empty">${archived?'Архив пуст.':'Нет активных проектов.'}</p>`}
        </form>`;
      }).join('');
    }

    const checks = form=>[...form.querySelectorAll('input[name="project"]')];
    list.addEventListener('change',event=>{
      const box = event.target;
      if(box.type!=='checkbox')return;
      const items = checks(box.form);
      const all = box.form.querySelector('[data-select-all]');
      if(box===all)items.forEach(item=>{item.checked=all.checked;});
      const selected = items.filter(item=>item.checked).length;
      all.checked = selected===items.length;
      all.indeterminate = selected>0&&selected<items.length;
      box.form.querySelector('[type="submit"]').disabled = !selected;
    });
    list.addEventListener('click',event=>{
      const button = event.target.closest('[data-open-project]');
      if(button)openProject(button.dataset.openProject).catch(error=>UvyazkaLanguage.showError(message,error));
    });
    let saving = false;
    list.addEventListener('submit',async event=>{
      event.preventDefault();
      const projectIds = checks(event.target).filter(box=>box.checked).map(box=>box.value);
      if(saving||!projectIds.length)return;
      saving = true;
      list.inert = true;
      message.textContent = 'Сохраняем изменения…';
      try {
        const archived = event.target.dataset.archived==='false';
        const {write_token:token} = await request('/api/intake/runtime');
        const {projects} = await request('/api/project-management',{
          method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':token},
          body:JSON.stringify({project_ids:projectIds,archived}),
        });
        await projectsChanged();
        if(!root.isConnected)return;
        render(projects);
        message.textContent = `${archived?'В архиве':'Восстановлено'}: ${projectIds.length}.`;
      } catch(error) {
        UvyazkaLanguage.showError(message,error);
      } finally {
        list.inert = false;
        saving = false;
      }
    });
    try {
      const {projects} = await request('/api/project-management');
      render(projects);
      message.textContent = 'Архивирование скрывает проект из рабочего списка. Файлы и данные сохраняются.';
    } catch(error) { UvyazkaLanguage.showError(message,error); }
  }

  window.UvyazkaProjectManagement = {mount};
})();
