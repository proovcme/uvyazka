(() => {
  const collator = new Intl.Collator('ru',{numeric:true,sensitivity:'base'});
  const value = cell => (cell?.querySelector('input:not([type=hidden]),textarea,select')?.value ?? cell?.textContent ?? '').trim();
  const normalize = text => text.replace(/\s+/g,' ').toLocaleLowerCase('ru');
  function compare(a,b) {
    const numerical = text=>/^[-+]?\d[\d\s]*(?:[.,]\d+)?$/.test(text) ? Number(text.replace(/\s+/g,'').replace(',','.')) : NaN;
    const x = numerical(a), y = numerical(b);
    return Number.isFinite(x)&&Number.isFinite(y) ? x-y : collator.compare(a,b);
  }
  function install(table) {
    if(table.matches('[data-server-table],[data-table-controls]'))return;
    const headerRows = table.tHead?.rows;
    const headers = [...(headerRows?.[headerRows.length-1]?.cells || [])];
    if(headers.length<2||table.tBodies?.length!==1||headers.some(cell=>cell.colSpan!==1))return;
    const rows = ()=>[...table.tBodies[0].rows];
    if(!rows().every(row=>row.cells.length===headers.length&&[...row.cells].every(cell=>cell.rowSpan===1&&cell.colSpan===1)))return;
    table.dataset.tableControls='';
    const wrapper = table.closest('.table-wrap,.project-linked-schedule-table,.lc-scroll');
    const container = wrapper?.querySelectorAll('table').length===1 ? wrapper : table;
    const controls = document.createElement('div');
    controls.className='local-table-controls';
    const input = document.createElement('input');
    input.type='search'; input.placeholder='Фильтр по открытым строкам'; input.setAttribute('aria-label',input.placeholder);
    const select = document.createElement('select');
    select.setAttribute('aria-label','Поле фильтра таблицы');
    select.add(new Option('Все колонки',''));
    headers.forEach((head,index)=>select.add(new Option(head.textContent.trim() || `Колонка ${index+1}`,String(index))));
    const count = document.createElement('small'); count.setAttribute('role','status');
    const toggle=document.createElement('button');
    toggle.type='button'; toggle.className='table-filter-toggle';
    toggle.innerHTML='<svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M1 4h14M3 8h10M6 12h4"/></svg> Фильтр строк';
    const reset=document.createElement('button');
    reset.type='button'; reset.textContent='Сбросить';
    controls.append(toggle,input,select,reset,count);
    if(rows().length>1)container.before(controls);
    function expand(open){
      toggle.setAttribute('aria-expanded',String(open));
      input.hidden=select.hidden=reset.hidden=!open;
      if(open)input.focus();
    }
    expand(false);
    toggle.onclick=()=>{
      if(input.value.trim()){input.focus();input.select();return}
      expand(input.hidden);
    };
    reset.onclick=()=>{
      input.value='';select.value='';filter();expand(false);toggle.focus();
    };
    controls.onkeydown=e=>{
      if(e.key==='Escape'){e.preventDefault();e.stopPropagation();reset.click()}
    };
    function filter() {
      const current = rows();
      const term = normalize(input.value.trim());
      const field = select.value;
      let shown = 0;
      for (const row of current) {
        const cells = field==='' ? [...row.cells] : [row.cells[Number(field)]];
        row.hidden=!(cells.some(cell=>normalize(value(cell)).includes(term)));
        shown += Number(!row.hidden);
      }
      count.textContent=term?`${shown} из ${current.length}`:`Строк · ${current.length}`;
      toggle.disabled=Boolean(term);
    }
    input.addEventListener('input',filter);
    select.addEventListener('change',filter);
    count.textContent=`Строк · ${rows().length}`;
    let active = -1, descending = false;
    headers.forEach((head,index)=>{
      if(head.querySelector('button,input,select,a'))return;
      const button = document.createElement('button');
      button.type='button'; button.className='project-table-sort';
      const indicator = document.createElement('span'); indicator.setAttribute('aria-hidden','true'); indicator.textContent='↕';
      button.append(...head.childNodes,' ',indicator);
      head.append(button);
      button.addEventListener('click',()=>{
        descending = active===index && !descending;
        active = index;
        for(const other of headers){
          other.removeAttribute('aria-sort');
          const icon = other.querySelector('.project-table-sort span[aria-hidden]');
          if(icon)icon.textContent='↕';
        }
        head.setAttribute('aria-sort',descending?'descending':'ascending');
        indicator.textContent=descending?'↓':'↑';
        const blank = text=>!text||text==='—';
        const sorted = rows().map(row=>({row,text:value(row.cells[index])})).sort((a,b)=>
          Number(blank(a.text))-Number(blank(b.text)) || (descending?-1:1)*compare(a.text,b.text));
        table.tBodies[0].append(...sorted.map(item=>item.row));
        if(input.value.trim())filter();
      });
    });
  }
  function scan(node) {
    if(node.nodeName==='TABLE')install(node);
    node.querySelectorAll?.('table').forEach(install);
  }
  function start() {
    const view = document.defaultView;
    if(!view||!document.body)return;
    scan(document);
    const monitor = new view.MutationObserver(records=>{
      for(const record of records)for(const node of record.addedNodes)if(node.nodeType===1)scan(node);
    });
    const watch = () => monitor.observe(document.body,{childList:true,subtree:true});
    view.addEventListener('pagehide',()=>monitor.disconnect());
    view.addEventListener('pageshow', event=>{ if(event.persisted)watch(); });
    watch();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start,{once:true});
  else queueMicrotask(start);
})();
