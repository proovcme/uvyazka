import './registry-picker.css';

type Row={doc_id:string;sha256?:string;extension:string;source_changed:boolean;cells:string[];source_path:string};
type Result={included:boolean;state:string;message:string};

export async function pickModels(project:string, hashes:Set<string>, load:(row:Row,signal:AbortSignal)=>Promise<Result>,stop:()=>void){
  if(document.querySelector('.registry-picker'))return;
  const dialog=document.createElement('dialog');
  dialog.className='registry-picker';
  dialog.innerHTML=`<header><strong>Сводная модель из реестра</strong><button>Закрыть</button></header>
  <p>Выбранные модели добавятся к текущей сцене в исходных координатах. Проверьте совмещение перед сохранением.</p>
  <input type="search" placeholder="Файл, объект, раздел или стадия" aria-label="Поиск моделей">
  <select aria-label="Источник моделей"><option value="">Все источники</option></select>
  <section></section><footer><span role="status">Читаем реестр…</span><button disabled>Добавить в сцену</button></footer>`;
  document.body.append(dialog);
  const [close,apply]=dialog.querySelectorAll('button'),search=dialog.querySelector('input')!,list=dialog.querySelector('section')!,status=dialog.querySelector('span')!;
  const controller=new AbortController(),signal=controller.signal;
  let running=false;
  dialog.oncancel=e=>{e.preventDefault();close.click();};
  close.onclick=()=>{
    if(running){controller.abort();stop();close.disabled=true;return;}
    controller.abort();dialog.close();dialog.remove();
  };
  dialog.showModal();
  const source=dialog.querySelector('select')!;
  const root=(row:Row)=>row.source_path?.split(/[\\/]/)[0]||'';
  const roots=new Set<string>();
  const items:{row:Row;box:HTMLInputElement;label:HTMLLabelElement;name:string;note:HTMLElement}[]=[];
  const selected=()=>items.filter(i=>i.box.checked);
  function filter(){
    const terms=search.value.toLowerCase().trim().split(/\s+/);
    let count=0;
    for(const i of items){
      const text=i.label.textContent!.toLowerCase();
      i.label.hidden=!!source.value&&source.value!==root(i.row)||!terms.every(t=>text.includes(t));
      if(!i.label.hidden)count++;
    }
    status.textContent='Найдено '+count+' из '+items.length+' · Выбрано '+selected().length;
    apply.disabled=!selected().length;
  }
  try{
    let offset:number|null=0;
    const seen=new Set<string>();
    do{
      const query:URLSearchParams=new URLSearchParams({project_id:project,register_id:'bim-models',limit:'100',offset:String(offset)});
      const res=await fetch('/api/project-registers/rows?'+query,{signal});
      if(!res.ok)throw Error('Не удалось прочитать реестр моделей.');
      const data=await res.json();
      const fields:string[]=data.register.fields.map((f:{id:string})=>f.id);
      for(const row of data.rows as Row[]){
        const field=(id:string)=>row.cells[fields.indexOf(id)];
        const name=field('file')||row.source_path?.split(/[\\/]/).pop()||'Без имени';
        const label=document.createElement('label'),box=document.createElement('input'),body=document.createElement('div'),detail=document.createElement('small'),note=document.createElement('small');
        box.type='checkbox';
        const identity=row.sha256||row.doc_id;
        const reason=row.source_changed?'Файл изменён':!row.doc_id||!/^\.(rvt|ifc|nwd|nwc)$/i.test(row.extension)?'Нет доступного оригинала':row.sha256&&hashes.has(row.sha256)?'Уже в сцене':seen.has(identity)?'Повтор файла':'';
        if(!reason)seen.add(identity);
        box.disabled=!!reason;
        note.textContent=reason;
        if(root(row)&&!roots.has(root(row))){roots.add(root(row));source.add(new Option(root(row),root(row)));}
        detail.textContent=[root(row),...['stage','object','design_stage','section'].map(field)].filter(Boolean).join(' · ');
        body.append(name,detail,note);label.append(box,body);list.append(label);
        items.push({row,box,label,name,note});
      }
      offset=data.next_offset;
      status.textContent='Прочитано '+items.length+' из '+data.total;
    }while(offset!=null);
    source.onchange=filter;search.oninput=filter;list.onchange=filter;filter();
  }catch(e){status.textContent=String(e);return;}
  apply.onclick=async()=>{
    const batch=selected();
    running=true;close.textContent='Остановить';apply.disabled=true;search.disabled=true;source.disabled=true;
    for(const i of items){i.label.hidden=!i.box.checked;i.box.disabled=true;}
    let added=0,partial=0,done=0;
    for(const i of batch){
      if(signal.aborted)break;
      status.textContent='Открываем '+(done+1)+' из '+batch.length;
      i.label.scrollIntoView({block:'nearest'});i.note.textContent='Загрузка…';
      try{
        const result=await load(i.row,signal);
        if(result.included)added++;
        if(result.included&&result.state!=='completed')partial++;
        i.note.textContent=result.included?(result.state==='completed'?'Добавлено':'Добавлено частично · '+result.message):result.message;
      }catch(e){i.note.textContent=signal.aborted?'Остановлено':e instanceof Error?e.message:String(e);}
      done++;
    }
    running=false;close.disabled=false;close.textContent='К сцене';apply.remove();
    status.textContent='Добавлено '+added+' из '+batch.length+' · Частично '+partial+(signal.aborted?' · Остановлено':'');
    if(added===batch.length&&!partial)close.click();
  };
}
