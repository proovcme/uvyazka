(() => {
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const sourceStatus = {matched:'Найдено',no_match:'Совпадений нет',partial:'Частичная выдача',source_error:'Источник недоступен'};
  const lifecycle = {active:'Действующая позиция',phasing_out:'Выводится из ассортимента',withdrawn:'Снята с продажи',discontinued:'Снята с производства'};

  function sourceLink(url, label) {
    try {
      const source = new URL(url);
      if (['http:', 'https:'].includes(source.protocol)) {
        return `<a href="${esc(source.href)}" target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>`;
      }
    } catch { /* An incomplete source link remains text. */ }
    return esc(label);
  }

  async function mount(host) {
    const root = document.createElement('section');
    root.className = 'panel equipment-catalog';
    host.replaceChildren(root);
    root.innerHTML = '<div class="detail-info" role="status">Подключаем каталог оборудования…</div>';
    async function request(route, options) {
      const response = await fetch('/api/equipment/'+route, options);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Запрос к каталогу не выполнен');
      return data;
    }

    try {
      const config = await request('config');
      if (!config.configured) {
        root.innerHTML = `<p class="detail-info" role="status">${esc(config.message)}</p>`;
        return;
      }
      const post = (route, data) => request(route, {method:'POST',
        headers:{'Content-Type':'application/json','X-Uvyazka-Token':config.write_token},body:JSON.stringify(data)});
      const vendors = (await post('vendors', {})).result;
      const names = new Map(vendors.map(vendor=>[vendor.id,vendor.name]));
      root.innerHTML = `<form class="equipment-search" role="search">
        <label>Название, серия или артикул<input name="query" type="search" required minlength="2" maxlength="120" placeholder="Например, лоток 400 × 50"></label>
        <label>Производитель<select name="vendor"><option value="all">Все подключённые</option>
          ${vendors.map(vendor=>`<option value="${esc(vendor.id)}">${esc(vendor.name)}</option>`).join('')}</select></label>
        <label>Режим<select name="action"><option value="search">По названию или серии</option><option value="product">Точный артикул</option></select></label>
        <button class="rvt-primary" type="submit">Найти</button>
      </form><p data-status class="equipment-status" role="status"></p><div data-results></div>
      <details class="equipment-coverage"><summary>Подключённые производители · ${vendors.length}</summary>
      <ul>${vendors.map(vendor=>`<li>${sourceLink(vendor.homepage,vendor.name)} <span>${esc(vendor.search_scope)}</span></li>`).join('')}</ul></details>`;
      const form = root.querySelector('form');
      const status = root.querySelector('[data-status]');
      const results = root.querySelector('[data-results]');
      const button = form.querySelector('button');
      form.elements.action.addEventListener('change', () => {
        form.elements.query.maxLength = form.elements.action.value==='product' ? 80 : 120;
      });
      form.addEventListener('submit', async event => {
        event.preventDefault();
        const values = new FormData(form);
        const action = values.get('action');
        button.disabled = true;
        status.textContent = 'Проверяем карточки производителей…';
        results.replaceChildren();
        try {
          const data = await post(action, {query:values.get('query'),vendor:values.get('vendor')});
          const products = data.products || [];
          const sources = data.sources || [];
          const issues = sources.filter(({status})=>['partial','source_error'].includes(status)).length;
          status.textContent = products.length ? `Найдено позиций: ${products.length}` : 'По этому запросу позиций в проверенных источниках нет.';
          if (issues) status.textContent += ` · Источников с ограничениями: ${issues}`;
          const cards = products.map(item => {
            const specs = Object.entries(item.specs || {});
            const fields = specs.length ? specs : Object.entries(item.attributes || {});
            const documents = (item.documents || []).map(doc=>`<li>${sourceLink(doc.url,doc.title)}</li>`).join('');
            const phase = lifecycle[item.lifecycle?.status];
            return `<article class="equipment-card"><div class="equipment-card-head">
              <p>${esc(names.get(item.vendor) || item.vendor)} · <strong>${esc(item.sku)}</strong></p>
              <h2>${esc(item.name)}</h2>
              ${phase ? `<p>${sourceLink(item.lifecycle.source_url || item.source_url,phase)}</p>` : ''}
              <p>${sourceLink(item.source_url,'Карточка производителя')}</p></div>
              ${fields.length ? `<details ${products.length===1 ? 'open' : ''}><summary>Характеристики</summary>
                <dl>${fields.map(([name,value])=>`<dt>${esc(name)}</dt><dd>${esc(value)}</dd>`).join('')}</dl></details>` : ''}
              ${documents ? `<details><summary>Документы · ${item.documents.length}</summary><ul>${documents}</ul></details>` : ''}</article>`;
          }).join('');
          const coverage = sources.map(source=>`<li><strong>${esc(names.get(source.vendor) || source.vendor)}</strong>
            · ${esc(sourceStatus[source.status] || source.status)}${source.note ? `<br><span>${esc(source.note)}</span>` : ''}</li>`).join('');
          results.innerHTML = `${cards}${coverage ? `<details class="equipment-coverage" ${issues ? 'open' : ''}><summary>Проверенные источники</summary><ul>${coverage}</ul></details>` : ''}`;
        } catch (error) {
          status.textContent = error.message;
        } finally {
          button.disabled = false;
        }
      });
    } catch (error) {
      root.innerHTML = `<p class="detail-info" role="alert">${esc(error.message)}</p>`;
    }
  }
  window.UvyazkaEquipment = {mount};
})();
