(() => {
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch =>
    ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const sourceNames = {
    path: 'Путь в Увязке', local_path: 'Локальный путь', cloud_path: 'Путь в Яндекс MCP',
    sha256: 'SHA-256', revision: 'Ревизия', modified: 'Изменён', size: 'Размер, байт', format: 'Формат',
    sheet: 'Лист', row: 'Строка', page: 'Страница', textbox: 'Текстовое поле', note: 'Примечание',
    sender: 'Отправитель письма', received_at: 'Получено', subject: 'Тема письма',
    message_id: 'Internet Message-ID', attachment: 'Вложение',
  };
  const number = new Intl.NumberFormat('ru-RU');
  const pageSize = 40;
  const asText = value => typeof value === 'boolean' ? value ? 'Да' : 'Нет' : value ?? '';

  async function mount(host, project) {
    const root = document.createElement('section');
    root.className = 'panel project-registers';
    root.innerHTML = `
      <header class="project-register-head">
        <label>Реестр<select data-catalog aria-label="Реестр" disabled></select></label>
        <button data-export type="button" disabled>Выгрузить Excel</button>
      </header>
      <form class="project-register-query" data-query-form role="search">
        <label><span class="sr-only">Поиск по реестру</span><input type="search" data-query maxlength="250" placeholder="Поиск по реестру"></label>
        <button type="submit">Найти</button>
      </form>
      <details class="project-register-settings" data-constructor>
        <summary>Конструктор <small data-settings-count></small></summary>
        <div class="project-register-settings-grid">
          <section aria-label="Колонки"><h3>Колонки</h3><div data-visible></div></section>
          <section aria-label="Группировка"><h3>Группировка</h3><div data-groups></div></section>
          <section aria-label="Фильтры"><h3>Фильтры</h3><div data-filters></div></section>
        </div>
      </details>
      <p class="project-register-status" data-status role="status">Загружаем реестры…</p>
      <div data-table></div><div class="project-register-page" data-pagination></div>
      <dialog class="project-register-dialog" data-dialog aria-labelledby="project-register-dialog-title">
        <header><h2 id="project-register-dialog-title"></h2><button type="button" data-close>Закрыть</button></header>
        <div data-dialog-body></div>
      </dialog>`;
    host.replaceChildren(root);
    const find = name => root.querySelector(`[data-${name}]`);
    const catalog = find('catalog');
    const dialog = find('dialog');
    const status = find('status');
    const queryInput = find('query');
    let active = '', fields = [], groups = [], visible = [], filters = [], query = '', offset = 0;
    let seq = 0, page = null, applied = {};
    const savedKey = () => `uvyazka-register:${project}:${active}`;
    const filterMap = () => Object.fromEntries(filters.filter(row => row.key && row.value.trim()).map(row => [row.key,row.value]));
    const label = key => fields.find(item => item.id === key)?.label ?? key;
    function defaultColumns(keys) {
      const auxiliary = new Set(['object_id','file_id','original_id','original','basis','verification']);
      const important = ['object','file','subject','name','package'];
      const available = fields.map(field=>field.id);
      return [...new Set([...keys,...important.filter(key=>available.includes(key)),
        ...available.filter(key=>!auxiliary.has(key))])];
    }

    function url(path, args = {}) {
      return '/api/project-registers/' + path + '?' + new URLSearchParams({project_id: project, ...args});
    }

    async function request(path, args, options) {
      const response = await fetch(url(path, args), options);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Не удалось прочитать реестр');
      return data;
    }

    function persist() {
      if (!active || !fields.length) return;
      try { localStorage.setItem(savedKey(), JSON.stringify({groups,visible,filters})); }
      catch { /* The register remains usable without local storage. */ }
    }

    function restored() {
      try { return JSON.parse(localStorage.getItem(savedKey()) || '{}'); }
      catch { return {}; }
    }

    function listEditors(target, items, kind, addLabel) {
      const options = fields.filter(field => !items.includes(field.id));
      const caption = kind === 'visible' ? 'колонку' : 'уровень';
      const rows = items.map((key,i) => `<div class="project-register-order-row">
        <span title="${esc(label(key))}">${esc(label(key))}</span>
        <button type="button" data-move="${kind}" data-index="${i}" data-dir="-1" aria-label="Выше: ${esc(label(key))}" ${i===0?'disabled':''}>↑</button>
        <button type="button" data-move="${kind}" data-index="${i}" data-dir="1" aria-label="Ниже: ${esc(label(key))}" ${i===items.length-1?'disabled':''}>↓</button>
        <button type="button" data-remove="${kind}" data-index="${i}" aria-label="Убрать: ${esc(label(key))}" ${kind==='visible'&&items.length===1?'disabled':''}>×</button>
      </div>`).join('');
      target.innerHTML = rows + (options.length ? `<select data-add="${kind}" aria-label="Добавить ${caption}">
        <option value="">${esc(addLabel)}</option>${options.map(field=>`<option value="${esc(field.id)}">${esc(field.label)}</option>`).join('')}</select>` : '');
    }

    function controls() {
      listEditors(find('visible'),visible,'visible','Добавить колонку');
      listEditors(find('groups'),groups,'groups','Добавить уровень');
      find('filters').innerHTML = filters.map((filter,i)=>`<div class="project-register-filter">
        <select data-filter-field="${i}" aria-label="Поле фильтра ${i+1}">${fields.filter(field=>field.id===filter.key||!filters.some(item=>item.key===field.id)).map(field=>
          `<option value="${esc(field.id)}" ${filter.key===field.id?'selected':''}>${esc(field.label)}</option>`).join('')}</select>
        <input data-filter-value="${i}" maxlength="250" value="${esc(filter.value)}" aria-label="Значение фильтра ${i+1}" placeholder="Содержит…">
        <button type="button" data-remove-filter="${i}" aria-label="Убрать фильтр ${i+1}">×</button></div>`).join('') +
        `<div class="project-register-filter-actions"><button type="button" data-add-filter ${filters.length===fields.length?'disabled':''}>Добавить фильтр</button>
          <button type="button" data-apply-filters ${filters.length?'':'disabled'}>Применить</button></div>`;
      find('settings-count').textContent = [
        groups.length ? groups.map(label).join(' → ') : 'Без группировки',
        `${visible.length} колонок`,
        Object.keys(filterMap()).length ? `фильтров: ${Object.keys(filterMap()).length}` : '',
      ].filter(Boolean).join(' · ');
    }

    function render() {
      const table = find('table');
      const pager = find('pagination');
      if (!page?.rows.length) {
        table.innerHTML = '<div class="empty">По этому отбору строк нет.</div>';
        pager.replaceChildren();
        return;
      }
      const ordered = visible.map(key => fields.findIndex(field=>field.id===key));
      const linkIndex = (['file','subject','name','object','package'].map(key=>visible.indexOf(key)).find(index=>index>=0)) ?? 0;
      const groupColumns = groups.map(key => fields.findIndex(field=>field.id===key));
      let previous = [];
      const body = page.rows.map((row,index) => {
        const values = groupColumns.map(column => asText(row.cells[column]));
        let unchanged = 0;
        while (unchanged < values.length &&
          String(previous[unchanged] ?? '\u0000').toLocaleLowerCase('ru') === String(values[unchanged]).toLocaleLowerCase('ru')) unchanged++;
        const headers = values.slice(unchanged).map((value,i) => {
          const depth = unchanged + i;
          return `<tr class="project-register-group" data-depth="${Math.min(depth,5)}">
            <th colspan="${ordered.length}" scope="row"><small>${esc(label(groups[depth]))}</small>
            <strong>${esc(value === '' ? 'Не указано' : value)}</strong><span>${number.format(row.group_counts[depth])}</span></th></tr>`;
        }).join('');
        previous = values;
        return headers + '<tr>' + ordered.map((column,i) => {
          const value = asText(row.cells[column]);
          const content = value === '' ? '—' : esc(value);
          return i === linkIndex
            ? `<td><button class="project-register-row" type="button" data-row="${index}" title="${esc(value)}">${content}</button></td>`
            : `<td title="${esc(value)}">${content}</td>`;
        }).join('') + '</tr>';
      }).join('');
      table.innerHTML = `<div class="table-wrap project-register-table"><table aria-label="${esc(page.register.title)}">
        <thead><tr>${ordered.map(i=>`<th scope="col">${esc(fields[i].label)}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div>`;
      pager.innerHTML = `<span>${number.format(offset+1)}–${number.format(offset+page.rows.length)} из ${number.format(page.total)}</span>
        <button type="button" data-page="-1" ${offset?'':'disabled'}>Назад</button>
        <button type="button" data-page="1" ${page.next_offset===null?'disabled':''}>Далее</button>`;
    }

    function argumentsForView() {
      return {register_id:active,q:query,group_by:JSON.stringify(groups),filters:JSON.stringify(filterMap())};
    }

    async function load(useDefault=false) {
      if (!active) return;
      const marker = ++seq;
      status.textContent = 'Читаем реестр…';
      find('export').disabled = true;
      find('table').setAttribute('aria-busy','true');
      try {
        const args = {register_id:active,q:query,offset,limit:pageSize};
        if (!useDefault) Object.assign(args,argumentsForView());
        const data = await request('rows',args);
        if (!root.isConnected || marker !== seq) return;
        page = data;
        applied = {...args,group_by:JSON.stringify(data.group_by)};
        fields = data.register.fields;
        if (useDefault) {
          const stored = restored();
          const keys = new Set(fields.map(field=>field.id));
          const keep = values => Array.isArray(values) ? [...new Set(values.filter(key=>keys.has(key)))] : [];
          groups = Array.isArray(stored.groups) ? keep(stored.groups) : data.group_by;
          visible = keep(stored.visible);
          if (!visible.length) visible = defaultColumns(groups);
          filters = Array.isArray(stored.filters) ? stored.filters.filter(row=>keys.has(row.key)&&typeof row.value==='string') : [];
          controls();
          if (JSON.stringify(groups) !== JSON.stringify(data.group_by) || Object.keys(filterMap()).length) {
            return await load();
          }
        }
        status.textContent = `${number.format(page.total)} из ${number.format(page.register.row_count)} записей`;
        find('export').disabled = false;
        render();
      } catch (error) {
        if (marker === seq) {
          status.textContent = error.message;
          find('table').replaceChildren();
          find('pagination').replaceChildren();
        }
      } finally {
        if (marker === seq) find('table').removeAttribute('aria-busy');
      }
    }

    async function select(id, record=null) {
      active=id; query=''; queryInput.value=''; offset=0; page=null;
      const current = new URL(location.href);
      current.searchParams.set('register',id);
      if (record) current.searchParams.set('record',record);
      else current.searchParams.delete('record');
      history.replaceState(null,'',current);
      await load(true);
      if (record) await showRecord(record);
    }

    const classificationAction = '<button type="button" data-edit-classification>Изменить привязку и класс</button>';

    async function showRecord(id, saved=false) {
      const register = active;
      let picked;
      try { picked=await request('record',{register_id:register,row_id:id}); }
      catch(error) { if (register===active) status.textContent=error.message; return; }
      if (register!==active||!root.isConnected) return;
      const row = picked.row;
      const detail = fields.map((field,i)=>[field.label,asText(row.cells[i])]).filter(([,value])=>value!=='');
      const attachments = row.sources.map((source,index) => `<dl>${Object.entries(source).filter(([,value])=>value!=null&&value!=='').map(([key,value])=>
        `<dt>${esc(sourceNames[key]||key)}</dt><dd>${esc(value)}</dd>`).join('')}</dl>
        ${source.path ? `<button type="button" data-evidence="${index}" data-record="${esc(id)}">Читать фрагмент</button>
        <pre data-fragment="${index}" hidden></pre>` : ''}`).join('');
      const pdf = row.doc_id&&row.sha256&&row.extension==='.pdf'
        ? '/api/pdf?' + new URLSearchParams({project_id:project,doc_id:row.doc_id,sha256:row.sha256}) : '';
      const related = picked.related.map(link=>{
        const href = '/?' + new URLSearchParams({project,register:link.register_id,record:link.row_id}) + '#registers';
        return `<li><a href="${esc(href)}">${esc(link.name)}</a><small>${esc(link.register_title)} · ${esc(link.basis)}</small></li>`;
      }).join('');
      const current = new URL(location.href);
      current.searchParams.set('record',id);
      history.replaceState(null,'',current);
      dialog.querySelector('h2').textContent = 'Карточка записи';
      const fieldIds = new Set(fields.map(field=>field.id));
      const review = ['file_id','review','basis','stage','object','document_kind'].every(field=>fieldIds.has(field));
      const editable = fieldIds.has('document_kind') && (register==='documents' || review);
      find('dialog-body').innerHTML = `
        ${saved ? '<p class="project-classification-feedback" role="status">Изменения сохранены.</p>' : ''}
        ${editable ? `<div data-classification>${classificationAction}<p data-classification-open-error role="alert" hidden></p></div>` : ''}
        <dl>${detail.map(([key,value])=>`<dt>${esc(key)}</dt><dd>${esc(value)}</dd>`).join('')}</dl>
        ${related ? '<h3>Связанные записи</h3><ul class="project-register-related">'+related+'</ul>' : ''}
        ${attachments ? '<h3>Источники</h3>' + attachments : ''}
        ${row.source_changed ? '<p>Зарегистрированный файл отличается от версии в реестре.</p>' : ''}
        ${pdf ? `<a href="${esc(pdf)}" target="_blank" rel="noopener">Открыть PDF</a>` : ''}`;
      if (!dialog.open) dialog.showModal();
      if (saved) find('edit-classification')?.focus();
    }

    async function editClassification(button) {
      const register = active;
      const id = new URL(location.href).searchParams.get('record');
      const target = find('classification');
      const notice = find('classification-open-error');
      button.disabled = true;
      notice.hidden = true;
      let state;
      try {
        state = await request('file-classification',{register_id:register,row_id:id});
      } catch (error) {
        notice.hidden = false;
        notice.textContent = error.message;
      } finally {
        button.disabled = false;
      }
      if (!state || !button.isConnected || !dialog.open) return;

      const labels = {stage:'Этап строительства',discipline:'Стадия / раздел',document_kind:'Класс файла'};
      const inputs = Object.entries(labels).map(([key,title])=>`
        <label>${title}<input name="${key}" value="${esc(state.file[key])}" list="classify-${key}" maxlength="160" autocomplete="off"></label>
        <datalist id="classify-${key}">${state.options[key].map(value=>`<option value="${esc(value)}"></option>`).join('')}</datalist>`).join('');
      const selected = new Set(state.file.object_ids);
      const choices = state.objects.map(object=>{
        const label = [object.name,object.stage].filter(Boolean).join(' · ');
        return `<label class="project-classification-object"><input type="checkbox" name="object_ids" value="${esc(object.id)}" ${selected.has(object.id)?'checked':''}><span>${esc(label)}</span></label>`;
      }).join('');
      const knownIds = new Set(state.objects.map(object=>object.id));
      const initialIds = state.file.object_ids.filter(id=>knownIds.has(id)).sort();
      const history = state.history.map(entry=>{
        const keys = {...labels,object:'Объект'};
        const changes = Object.entries(keys)
          .filter(([key])=>entry.before[key]!==entry.after[key])
          .map(([key,label])=>`<li>${esc(label)} · ${esc(entry.before[key] || '—')} → ${esc(entry.after[key] || '—')}</li>`).join('');
        const date = new Date(entry.changed_at).toLocaleString('ru-RU');
        return `<li><time datetime="${esc(entry.changed_at)}">${esc(date)}</time><p>${esc(entry.reason)}</p><ul>${changes}</ul></li>`;
      }).join('');
      const currentObject = state.file.object && (!initialIds.length || state.file.object_ids.length!==initialIds.length);
      target.innerHTML = `
        <form class="project-classification" aria-label="Привязка и класс файла">
          <h3>Привязка и класс файла</h3>
          <p class="project-classification-filename">${esc(state.file.file)}</p>
          <div class="project-classification-fields">${inputs}</div>
          <fieldset>
            <legend>Объекты</legend>
            ${currentObject ? `<p>Текущая привязка вне справочника · ${esc(state.file.object)}</p>` : ''}
            ${choices ? `<label><span class="sr-only">Поиск объекта</span><input type="search" data-classification-search placeholder="Найти объект"></label>
              <div class="project-classification-objects">${choices}</div><p data-no-objects hidden>Объекты не найдены.</p>` : '<p>Справочник объектов пуст.</p>'}
            <div class="project-classification-object-actions">
              <span data-selected-objects role="status"></span>
              <button type="button" data-clear-objects>Снять привязку к объектам</button>
            </div>
          </fieldset>
          <label>Основание правки <textarea name="reason" rows="2" maxlength="500" required></textarea></label>
          <div class="project-classification-actions">
            <button type="submit" data-save-classification>Сохранить</button>
            <button type="button" data-cancel-classification>Отмена</button>
          </div>
          <p data-classification-feedback role="status" hidden></p>
          ${history ? '<details><summary>История правок</summary><ul>'+history+'</ul></details>' : ''}
        </form>`;
      const form = target.querySelector('form');
      const search = find('classification-search');
      const checks = [...form.querySelectorAll('input[name="object_ids"]')];
      const clearButton = find('clear-objects');
      const save = find('save-classification');
      const cancel = find('cancel-classification');
      const feedback = find('classification-feedback');
      const close = find('close');
      let cleared = false;
      const checkedIds = () => checks.filter(check=>check.checked).map(check=>check.value).sort();
      const countSelection = () => {
        const count = checkedIds().length;
        find('selected-objects').textContent = count ? `Выбрано объектов · ${number.format(count)}` : 'Объекты не выбраны';
        clearButton.disabled = !count && (!currentObject || cleared);
      };
      countSelection();
      form.elements.stage.focus();
      form.addEventListener('change',countSelection);
      search?.addEventListener('input',()=>{
        const query = search.value.toLocaleLowerCase('ru').trim();
        for (const check of checks) {
          const choice = check.closest('label');
          choice.hidden = !choice.textContent.toLocaleLowerCase('ru').includes(query);
        }
        find('no-objects').hidden = checks.some(check=>!check.closest('label').hidden);
      });
      clearButton.addEventListener('click',()=>{
        for (const check of checks) check.checked = false;
        cleared = true;
        countSelection();
      });
      cancel.addEventListener('click',()=>{
        target.innerHTML = classificationAction+'<p data-classification-open-error role="alert" hidden></p>';
        find('edit-classification').focus();
      });
      form.addEventListener('submit',async event=>{
        event.preventDefault();
        const changes = {};
        for (const key of Object.keys(labels)) {
          const value = form.elements[key].value.trim();
          if (value !== (state.file[key] ?? '')) changes[key] = value || null;
        }
        const ids = checkedIds();
        if (JSON.stringify(ids)!==JSON.stringify(initialIds) || cleared && currentObject) changes.object_ids = ids;
        feedback.hidden = false;
        const reason = form.elements.reason.value.trim();
        if (!Object.keys(changes).length || !reason) {
          feedback.textContent = reason ? 'Измените хотя бы одно поле.' : 'Укажите основание правки.';
          return;
        }
        feedback.textContent = 'Сохраняем изменения…';
        dialog.dataset.saving = 'true';
        save.disabled = cancel.disabled = close.disabled = true;
        try {
          const configResponse = await fetch('/api/file-register/config');
          const {write_token:token} = await configResponse.json();
          if (!configResponse.ok || !token) throw new Error('Не удалось получить доступ к записи.');
          await request('file-classification',{register_id:register,row_id:id},{
            method:'POST',headers:{'Content-Type':'application/json','X-Uvyazka-Token':token},
            body:JSON.stringify({revision:state.revision,changes,reason}),
          });
        } catch (error) {
          feedback.textContent = error.message;
          return;
        } finally {
          delete dialog.dataset.saving;
          save.disabled = cancel.disabled = close.disabled = false;
        }
        await showRecord(id,true);
        await load();
        if (offset && page && offset>=page.total) {
          offset = Math.max(0,Math.floor((page.total-1)/pageSize)*pageSize);
          await load();
        }
      });
    }

    function exportDialog() {
      dialog.querySelector('h2').textContent = 'Выгрузить в Excel';
      find('dialog-body').innerHTML = `
        <p>Будут выгружены все строки текущего отбора в порядке выбранных групп и колонок.</p>
        <label class="project-register-check"><input type="checkbox" data-export-sources checked>Включить лист с источниками и метаданными</label>
        <button type="button" data-export-download>Скачать XLSX</button>
        <p data-export-status role="status"></p>`;
      dialog.showModal();
    }

    async function download(button) {
      button.disabled = true;
      const note = find('export-status');
      note.textContent = 'Формируем Excel…';
      try {
        const response = await fetch(url('xlsx',{...applied,columns:JSON.stringify(visible),sources:find('export-sources').checked?'1':'0'}));
        if (!response.ok) throw new Error((await response.json()).error || 'Выгрузка не сформирована');
        const fileUrl = URL.createObjectURL(await response.blob());
        const link = document.createElement('a');
        link.href = fileUrl;
        link.download = `${page.register.title.replace(/[<>:"/\\|?*]/g,'-')}.xlsx`;
        link.click();
        setTimeout(() => URL.revokeObjectURL(fileUrl),1000);
        dialog.close();
      } catch (error) {
        note.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    }

    async function readFragment(button) {
      button.disabled=true;
      const fragment=dialog.querySelector(`[data-fragment="${button.dataset.evidence}"]`);
      fragment.hidden=false;
      fragment.textContent='Читаем источник…';
      try {
        const {text}=await request('evidence',{register_id:active,row_id:button.dataset.record,source_index:button.dataset.evidence});
        fragment.textContent=text;
      } catch(error) {
        fragment.textContent=error.message;
      } finally {
        button.disabled=false;
      }
    }

    function updateView(kind) {
      persist();
      controls();
      if (kind === 'visible') render();
      else {offset=0; void load();}
    }

    catalog.addEventListener('change',()=>void select(catalog.value));
    find('query-form').addEventListener('submit', event => {
      event.preventDefault(); query=queryInput.value.trim(); offset=0; void load();
    });
    root.addEventListener('change',event=>{
      const target=event.target;
      if (target.dataset.add && target.value) {
        const items=target.dataset.add==='visible'?visible:groups;
        items.push(target.value); updateView(target.dataset.add);
      } else if (target.dataset.filterField!==undefined) filters[Number(target.dataset.filterField)].key=target.value;
    });
    root.addEventListener('input',event=>{
      if (event.target.dataset.filterValue!==undefined) filters[Number(event.target.dataset.filterValue)].value=event.target.value;
    });
    root.addEventListener('keydown',event=>{
      if (event.key==='Enter'&&event.target.dataset.filterValue!==undefined) {
        event.preventDefault();
        updateView('filters');
        find('apply-filters')?.focus();
      }
    });
    root.addEventListener('click',event=>{
      const button=event.target.closest('button');
      if (!button || button.disabled) return;
      if (button.dataset.move || button.dataset.remove) {
        const kind=button.dataset.move || button.dataset.remove;
        const items=kind==='visible'?visible:groups, index=Number(button.dataset.index);
        const [value]=items.splice(index,1);
        if (button.dataset.move) items.splice(index+Number(button.dataset.dir),0,value);
        updateView(kind);
      } else if (button.hasAttribute('data-add-filter')) {
        const unused=fields.find(field=>!filters.some(filter=>filter.key===field.id));
        if (unused) {filters.push({key:unused.id,value:''});controls();find('filters').querySelectorAll('input')[filters.length-1]?.focus();}
      } else if (button.dataset.removeFilter!==undefined) {
        filters.splice(Number(button.dataset.removeFilter),1); updateView('filters');
      } else if (button.hasAttribute('data-apply-filters')) updateView('filters');
      else if (button.dataset.page) {offset=Math.max(0,offset+Number(button.dataset.page)*pageSize);void load();}
      else if (button.dataset.row!==undefined) {
        const row = page?.rows[Number(button.dataset.row)];
        if (row) void showRecord(row.id);
      }
      else if (button.hasAttribute('data-export')) exportDialog();
      else if (button.hasAttribute('data-export-download')) void download(button);
      else if (button.dataset.evidence!==undefined) void readFragment(button);
      else if (button.hasAttribute('data-edit-classification')) void editClassification(button);
      else if (button.hasAttribute('data-close')) dialog.close();
    });
    dialog.addEventListener('cancel',event=>{
      if (dialog.dataset.saving) event.preventDefault();
    });
    dialog.addEventListener('close',()=>{
      const current = new URL(location.href);
      current.searchParams.delete('record');
      history.replaceState(null,'',current);
    });
    try {
      const {registers} = await request('list');
      if (!root.isConnected) return;
      if (!registers.length) {
        status.textContent = 'В проекте ещё нет реестров.';
        find('query-form').hidden = true;
        find('constructor').hidden = true;
        return;
      }
      catalog.innerHTML = registers.map(register=>`<option value="${esc(register.id)}">${esc(register.title)} · ${number.format(register.row_count)}</option>`).join('');
      catalog.disabled = false;
      const parameters = new URLSearchParams(location.search);
      const desired = parameters.get('register');
      catalog.value = registers.some(register=>register.id===desired) ? desired : registers[0].id;
      await select(catalog.value,catalog.value===desired ? parameters.get('record') : null);
    } catch (error) {
      status.textContent = error.message;
    }
  }

  window.UvyazkaProjectRegisters = {mount};
})();
