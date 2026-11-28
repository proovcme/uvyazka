import {emptyGostSettings,gostColumns} from './gost-settings.ts';
import type {GostSettings} from './gost-settings.ts';
import {gostSvg,prepareSpecificationPdf} from './gost-export.ts';
import type {SpecificationPrintRow} from './gost-drawing.ts';
import {specificationDocx} from './specification-docx.ts';

type Drawing=GostSettings['drawing'];
type Source={doc_id:string;sha256:string;file:string;unit:string;table:number;row:number;page:number|null};
type Row=SpecificationPrintRow & {source?:Source;issue?:string;edited?:boolean;accepted?:Record<string,Source>};
type Draft={id:string;name:string;drawing:Drawing;rows:Row[]};
type Workspace={drafts:Draft[];revision:number;write_token:string;project_name:string};
type DocumentRecord={doc_id:string;relative_path:string;extension:string};
type Candidate={label:string;rows:Row[]};
type ImportRecord=Candidate & {file:string;checked:boolean};
type ComparisonReference={reference_rows:Row[]}|{doc_id:string;profile:string};
type Proposal={kind:'add'|'update'|'review';system:string;name:string;source:Source|null;
 index:number|null;edits:{field:number;current:string;reference:string}[];row?:Row;reason?:string};
type ComparisonResult={compared:number;proposals:Proposal[];warnings?:string[];
 observations?:{system:string;values:{field:string;value:string;unit:string;source:Source}[]}[]};
const pageSize=40,maxRows=10000,maxDrafts=50;
const escape=(value:unknown)=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]!));
const emptyCells=()=>gostColumns.map(()=>'');
const drawingLabels={designation:'Обозначение',project:'Объект',building:'Наименование части',title:'Наименование документа',organization:'Организация',stage:'Стадия',developer:'Разработал',checker:'Проверил',normcontrol:'Н. контр.',approver:'Утв.'};
const button=(name:string,label:string,primary=false)=>`<button type="button" class="${primary?'rvt-primary':'button'}" data-action="${name}">${label}</button>`;

export function printRows(rows:Row[]):SpecificationPrintRow[]{
 let ordinal=0;
 return rows.map(({kind,cells},index)=>{
  const output=[...cells];
  if(kind==='section'){
   if(!cells[1].trim())throw Error(`Строка ${index+1}. Введите название раздела.`);
   ordinal=0;
  }else if(kind==='item'){
   if(!cells.some(value=>value.trim()))throw Error(`Строка ${index+1} пуста. Заполните или удалите её.`);
   ordinal++;
   output[1]=`${ordinal}. ${cells[1].replace(/^\d+\.\s+/u,'')}`;
  }
  return {kind,cells:output};
 });
}

export async function mount(host:HTMLElement,project:string){
 const root=document.createElement('section');root.className='spec-editor panel';host.replaceChildren(root);
 root.innerHTML='<p class="loading">Открываем спецификации…</p>';
 const endpoint=(action:string,query:Record<string,string>={})=>'/api/specifications/'+action+'?'+new URLSearchParams({project_id:project,...query});
 let token='';
 async function request<T>(action:string,query:Record<string,string>={},body?:object|File):Promise<T>{
  const options:RequestInit=body?{method:'POST',headers:{'X-Uvyazka-Token':token,'Content-Type':body instanceof File?'application/octet-stream':'application/json'},body:body instanceof File?body:JSON.stringify(body)}:{};
  const response=await fetch(endpoint(action,query),options),result=await response.json();
  if(!response.ok)throw Error(result.error||'Не удалось выполнить действие.');
  return result as T;
 }
 const workspace=await request<Workspace>('workspace');token=workspace.write_token;
 if(!root.isConnected)return;
 let drafts=workspace.drafts,revision=workspace.revision,current=drafts[0]?.id??'',page=0,selected=new Set<number>();
 let edit=0,synced=0,saving=false,retry:ReturnType<typeof setTimeout>|undefined;
 let undo:{drafts:Draft[];current:string}|null=null;
 root.innerHTML=`<div class="spec-editor-bar"><label class="spec-editor-picker">Спецификация<select data-draft aria-label="Спецификация"></select></label><div class="spec-editor-actions">${button('new','Новая')}${button('import','Импорт')}${button('combine','Объединить')}${button('compare','Сверить')}</div><span data-save-state role="status"></span>${button('save','Сохранить')}</div>
 <div data-editor><details class="spec-editor-stamp"><summary>Основная надпись <span data-designation></span></summary><div class="spec-editor-fields">${Object.entries(drawingLabels).map(([key,label])=>`<label>${label}<input data-field="${key}" maxlength="300"></label>`).join('')}<label>Имя в проекте<input data-name maxlength="180"></label></div></details>
 <div class="spec-editor-bar spec-editor-editbar"><div class="spec-editor-actions">${button('add','+ Строка')}${button('section','+ Раздел')}${button('duplicate','Копировать')}${button('remove','Удалить')}${button('up','↑')}${button('down','↓')}${button('extract','В новую спецификацию')}${button('split','Разбить после строки')}${button('undo','Отменить')}</div></div>
 <div class="spec-editor-grid" data-grid></div><div class="spec-editor-bar spec-editor-result"><span data-count></span><div class="spec-editor-actions">${button('previous','Назад')}${button('next','Далее')}</div><div class="spec-editor-actions spec-editor-release">${button('preview','Листы')}${button('docx','Word')}${button('pdf','PDF',true)}</div></div></div>
 <div class="spec-editor-empty" data-empty hidden><strong>В проекте пока нет спецификаций</strong><p>Создайте таблицу или импортируйте позиции из файла.</p>${button('new','Новая спецификация',true)} ${button('import','Импортировать')}</div>
 <p class="spec-editor-message" data-message role="status" hidden></p><dialog class="spec-editor-dialog" aria-labelledby="spec-editor-dialog-title"><div class="panel-head"><h2 id="spec-editor-dialog-title"></h2><button class="icon-button" data-action="close" aria-label="Закрыть">×</button></div><div data-dialog></div></dialog>`;
 const $=<T extends HTMLElement=HTMLElement>(selector:string)=>root.querySelector<T>(selector)!;
 const dialog=$<HTMLDialogElement>('dialog'),dialogBody=$('[data-dialog]');
 const active=()=>drafts.find(d=>d.id===current);
 const status=(message:string,error=false)=>{const target=$('[data-message]');target.textContent=message;target.hidden=!message;target.classList.toggle('spec-editor-error',error);};
 function change(structural=false){if(!structural){undo=null;disabled('undo',true);}edit++;$('[data-save-state]').textContent='Есть изменения';clearTimeout(retry);retry=setTimeout(()=>void save(),450);}
 async function save(){
  clearTimeout(retry);
  if(saving||synced===edit)return;
  const savingEdit=edit;saving=true;$('[data-save-state]').textContent='Сохраняем…';
  try{
   const result=await request<{revision:number}>('workspace',{}, {drafts,expected_revision:revision});
   revision=result.revision;synced=savingEdit;$('[data-save-state]').textContent='Сохранено';
  }catch(error){$('[data-save-state]').textContent='Не сохранено';status((error as Error).message,true);}
  finally{saving=false;if(synced===savingEdit&&synced!==edit)void save();}
 }
 const checkpoint=()=>{undo={drafts:structuredClone(drafts),current};};
 function disabled(action:string,value:boolean){root.querySelectorAll<HTMLButtonElement>(`[data-action="${action}"]`).forEach(b=>b.disabled=value);}
 function newDraft(name='Новая спецификация',rows:Row[]=[],drawing?:Drawing){
  if(drafts.length>=maxDrafts)throw Error('В проекте уже 50 спецификаций. Освободите место.');
  if(rows.length>maxRows)throw Error('В одной спецификации допускается до 10 000 строк.');
  return {id:crypto.randomUUID(),name:name.slice(0,180),drawing:drawing?{...drawing,designation:''}:{...emptyGostSettings().drawing,project:workspace.project_name},rows};
 }
 function useDraft(draft:Draft){drafts.push(draft);current=draft.id;page=0;selected.clear();change(true);render();}
 function render(){
  const draft=active(),picker=$<HTMLSelectElement>('[data-draft]');
  picker.replaceChildren(...(drafts.length?drafts.map(d=>new Option(d.name,d.id)):[new Option('Нет спецификаций','')]));picker.value=current;
  $('[data-editor]').hidden=!draft;$('[data-empty]').hidden=!!draft;
  disabled('combine',drafts.length<2);
  disabled('compare',!draft);
  if(!draft)return;
  $('[data-designation]').textContent=draft.drawing.designation;
  $<HTMLInputElement>('[data-name]').value=draft.name;
  root.querySelectorAll<HTMLInputElement>('[data-field]').forEach(input=>{input.value=draft.drawing[input.dataset.field as keyof Drawing];});
  renderRows();
 }
 function count(){
  const rows=active()?.rows??[],n=rows.length,seen=selected.size,single=seen===1,first=[...selected][0];
  $('[data-count]').textContent=(n?`${page*pageSize+1}–${Math.min(n,(page+1)*pageSize)} из ${n}`:'0 строк')+(seen?` · Выбрано ${seen}`:'');
  for(const action of ['duplicate','remove','extract'])disabled(action,!seen);
  disabled('split',!single||first>=n-1);disabled('up',!single||first===0);disabled('down',!single||first===n-1);
  disabled('previous',page===0);disabled('next',(page+1)*pageSize>=n);disabled('undo',!undo);
  for(const action of ['preview','pdf','docx'])disabled(action,!n);
  const all=$<HTMLInputElement>('[data-select-page]');
  const inPage=rows.slice(page*pageSize,(page+1)*pageSize).filter((_,i)=>selected.has(page*pageSize+i)).length;
  all.checked=!!n&&inPage===Math.min(pageSize,n-page*pageSize);all.indeterminate=!!inPage&&!all.checked;
 }
 function renderRows(){
  const rows=active()!.rows;
  page=Math.min(page,Math.max(0,Math.ceil(rows.length/pageSize)-1));
  const grid=$('[data-grid]');
  grid.innerHTML=`<table aria-label="Форма 1"><colgroup><col class="spec-editor-select">${gostColumns.map(([key])=>`<col class="spec-editor-col-${key}">`).join('')}<col class="spec-editor-source"></colgroup><thead><tr><th scope="col"><input type="checkbox" data-select-page aria-label="Выбрать строки на странице" ${rows.length?'':'disabled'}></th>${gostColumns.map(([,label])=>`<th scope="col">${escape(label)}</th>`).join('')}<th scope="col" title="Источник строки">Источник</th></tr></thead><tbody>${rows.slice(page*pageSize,(page+1)*pageSize).map((row,i)=>{
   const index=page*pageSize+i,section=row.kind==='section';
   const evidence=row.source||Object.keys(row.accepted??{}).length;
   return `<tr data-row="${index}" class="${section?'spec-editor-section':''}" aria-selected="${selected.has(index)}"><td><input type="checkbox" data-select="${index}" ${selected.has(index)?'checked':''} aria-label="Выбрать строку ${index+1}"></td>${row.cells.map((value,col)=>`<td><textarea rows="${col===1?2:1}" data-cell="${col}" maxlength="5000" aria-label="Строка ${index+1}, ${gostColumns[col][1]}">${escape(value)}</textarea></td>`).join('')}<td><button class="source-button" type="button" data-action="source" aria-label="Данные строки ${index+1}">${row.issue?'Проверить':evidence?'↗':'⋯'}</button></td></tr>`;
  }).join('') || '<tr><td colspan="11" class="spec-editor-grid-empty">Добавьте строку или импортируйте таблицу.</td></tr>'}</tbody></table>`;
  count();
 }
 function showDialog(title:string,body:string){$('#spec-editor-dialog-title').textContent=title;dialogBody.innerHTML=body;if(!dialog.open)dialog.showModal();}
 function sourceLabel(source:Source){
  const file=source.file.split(/[\\/]/).at(-1)||source.file;
  const label=source.page===null?`${source.unit}, строка ${source.row}`:`PDF, стр. ${source.page}`;
  if(source.page===null)return `${escape(file)} · ${escape(label)}`;
  const link='/api/pdf?'+new URLSearchParams({project_id:project,doc_id:source.doc_id,sha256:source.sha256})+'#page='+source.page;
  return `<a href="${escape(link)}" target="_blank" rel="noopener">${escape(file)} · ${escape(label)}</a>`;
 }
 function showSource(index:number){
  const row=active()!.rows[index],s=row.source;
  const accepted=Object.entries(row.accepted??{}).map(([col,evidence])=>
   `<li>${escape(gostColumns[Number(col)][1])} · ${sourceLabel(evidence)}</li>`).join('');
  showDialog(`Строка ${index+1}`,`<div class="spec-editor-dialog-fields"><label>Тип строки<select data-row-kind="${index}">${Object.entries({item:'Позиция',section:'Раздел',text:'Текст'}).map(([kind,label])=>`<option value="${kind}" ${row.kind===kind?'selected':''}>${label}</option>`).join('')}</select></label>${s?`<p>${sourceLabel(s)}<br>${escape(s.unit)}, таблица ${s.table}, строка ${s.row}</p>`:'<p>Введена вручную</p>'}${row.edited?'<p>Строка изменена вручную.</p>':''}${accepted?`<details open><summary>Принято при сверке</summary><ul>${accepted}</ul></details>`:''}${row.issue?`<p>${escape(row.issue)}</p><button type="button" class="button" data-reviewed="${index}">Строка проверена</button>`:''}</div>`);
 }
 let reference:ComparisonReference|null=null,comparison:ComparisonResult|null=null;
 let comparisonVersion=-1,comparisonPage=0,comparisonRequest=0;
 const metrics:Record<string,string>={required_cooling:'Требуемая холодопроизводительность (RTC)',
  available_cooling:'Располагаемая холодопроизводительность (ATC)',cooling_input:'Потребляемая мощность при охлаждении (PI-C)',outdoor_mass:'Масса наружного блока'};
 function openComparison(){
  reference=null;comparison=null;comparisonPage=0;comparisonRequest++;
  const choices=drafts.filter(d=>d.id!==current);
  showDialog('Сверить спецификацию',`<div class="spec-editor-dialog-fields" data-comparison>
   ${choices.length?`<div class="spec-editor-actions"><label>Спецификация в проекте<select data-comparison-draft>${choices.map(d=>`<option value="${escape(d.id)}">${escape(d.name)}</option>`).join('')}</select></label>${button('compare-draft','Сверить')}</div>`:''}
   <details ${choices.length?'':'open'}><summary>Отчёт подбора</summary><div class="spec-editor-dialog-fields">
    <label>Профиль чтения<select data-report-profile><option value="midea-mssp">Midea MSSP</option></select></label>
    <label>PDF с компьютера<input type="file" accept=".pdf,application/pdf" data-comparison-file></label>
    <details><summary>Выбрать PDF из проекта</summary><label>Найти файл<input type="search" data-document-query></label><div data-documents></div><button type="button" class="button" data-document-more hidden>Ещё</button></details>
   </div></details>
   <p data-comparison-status role="status">${choices.length?'Выберите источник сверки.':'Выберите отчёт подбора или импортируйте вторую спецификацию.'}</p>
   <label data-comparison-filter hidden>Найти расхождение<input type="search" data-comparison-query placeholder="Система, позиция или марка"></label><div data-comparison-results></div>
  </div>`);
  void loadDocuments(true);
 }
 function comparisonStatus(message:string){dialogBody.querySelector('[data-comparison-status]')!.textContent=message;}
 function renderComparison(){
  if(!comparison)return;
  const {proposals:all,observations,warnings,compared}=comparison,slice=30;
  const query=$<HTMLInputElement>('[data-comparison-query]').value.trim().toLocaleLowerCase('ru');
  const proposals=all.map((proposal,index)=>({proposal,index})).filter(({proposal:p})=>
   [p.system,p.name,...(p.row?.cells??[]),...p.edits.flatMap(e=>[e.current,e.reference])].some(text=>text.toLocaleLowerCase('ru').includes(query)));
  $('[data-comparison-filter]').hidden=!all.length;
  comparisonPage=Math.max(0,Math.min(comparisonPage,Math.ceil(proposals.length/slice)-1));
  const start=comparisonPage*slice,end=Math.min(proposals.length,start+slice);
  comparisonStatus(all.length?`Проверено позиций: ${compared}. Позиций для сверки: ${all.length}.`:`Проверено позиций: ${compared}. Расхождений не найдено.`);
  $('[data-comparison-results]').innerHTML=`${warnings?.length?`<details><summary>Ограничения чтения</summary><ul>${warnings.map(w=>`<li>${escape(w)}</li>`).join('')}</ul></details>`:''}
   ${observations?.length?`<details><summary>Параметры подбора</summary>${observations.map(group=>`<details><summary>${escape(group.system)}</summary><ul>${group.values.map(v=>`<li>${escape(metrics[v.field]??v.field)} · ${escape(v.value)} ${escape(v.unit)} · ${sourceLabel(v.source)}</li>`).join('')}</ul></details>`).join('')}</details>`:''}
   ${query&&!proposals.length?'<p>По этому запросу расхождений не найдено.</p>':''}
   ${proposals.slice(start,end).map(({proposal:p,index})=>`<section class="spec-editor-comparison-row">
    <strong>${escape([p.system,p.name].filter(Boolean).join(' · '))}</strong>${p.source?`<p>${sourceLabel(p.source)}</p>`:''}
    ${p.kind==='review'?`<p>${escape(p.reason)}</p>`:p.kind==='add'?`<p>Добавить ${escape(p.row!.cells.filter((v,index)=>v&&[2,5,6].includes(index)).join(' · '))}</p>`:
      `<ul>${p.edits.map(e=>`<li>${escape(gostColumns[e.field][1])} · ${escape(e.current||'пусто')} → ${escape(e.reference)}</li>`).join('')}</ul>`}
    ${p.kind!=='review'?`<button type="button" class="button" data-accept-comparison="${index}">${p.kind==='add'?'Добавить строку':'Принять исправление'}</button>`:''}
   </section>`).join('')}
   ${proposals.length>slice?`<div class="spec-editor-actions"><button type="button" class="button" data-comparison-step="-1" ${start===0?'disabled':''}>Назад</button><span>${start+1}–${end} из ${proposals.length}</span><button type="button" class="button" data-comparison-step="1" ${end===proposals.length?'disabled':''}>Далее</button></div>`:''}`;
 }
 async function runComparison(using:ComparisonReference,seq=++comparisonRequest){
  const host=dialogBody.querySelector('[data-comparison]'),draft=active(),version=edit;
  if(!host||!draft)return;
  reference=using;comparison=null;
  $('[data-comparison-results]').replaceChildren();
  comparisonStatus('Сверяем позиции…');
  try{
   const result=await request<ComparisonResult>('reconcile',{}, {rows:draft.rows,...using});
   if(seq!==comparisonRequest||!dialog.open||!host.isConnected)return;
   if(active()!==draft||edit!==version){comparisonStatus('Спецификация изменилась. Запустите сверку заново.');return;}
   comparison=result;comparisonVersion=version;renderComparison();
  }catch(error){if(seq===comparisonRequest&&host.isConnected)comparisonStatus((error as Error).message);}
 }
 async function compareReport(file:File|string){
  const host=dialogBody.querySelector('[data-comparison]'),seq=++comparisonRequest;
  if(!host)return;
  const profile=$<HTMLSelectElement>('[data-report-profile]').value;
  comparison=null;$('[data-comparison-results]').replaceChildren();
  comparisonStatus('Открываем отчёт…');
  try{
   const docId=typeof file==='string'?file:(await request<{doc_id:string}>('upload',{filename:file.name},file)).doc_id;
   if(seq===comparisonRequest&&host.isConnected&&dialog.open){comparisonPage=0;await runComparison({doc_id:docId,profile},seq);}
  }catch(error){if(seq===comparisonRequest&&host.isConnected)comparisonStatus((error as Error).message);}
 }
 function acceptComparison(index:number){
  const p=comparison?.proposals[index],draft=active();
  if(!p||!draft||!reference||p.kind==='review'||p.index===null)return;
  if(comparisonVersion!==edit){comparisonStatus('Спецификация изменилась. Запустите сверку заново.');return;}
  if(p.kind==='add'&&draft.rows.length>=maxRows)throw Error('В одной спецификации допускается до 10 000 строк.');
  checkpoint();
  if(p.kind==='add'){draft.rows.splice(p.index,0,structuredClone(p.row!));selected.clear();}
  else{
   const row=draft.rows[p.index];
   for(const item of p.edits){
    row.cells[item.field]=item.reference;
    if(p.source)(row.accepted??={})[String(item.field)]=p.source;
    else if(row.accepted)delete row.accepted[String(item.field)];
   }
  }
  page=Math.floor(p.index/pageSize);change(true);renderRows();
  status(p.kind==='add'?'Строка добавлена.':'Исправление принято.');
  void runComparison(reference);
 }
 let found:ImportRecord[]=[],warnings:string[]=[],busy=false,importSession=0,docOffset=0,docSearch=0;
 function openImport(){
  importSession++;found=[];warnings=[];docOffset=0;busy=false;
  showDialog('Импорт спецификаций',`<div class="spec-editor-dialog-fields"><label>С этого компьютера<input type="file" data-import-file multiple accept=".pdf,.docx,.xlsx,.xls,.xlsm,.csv,.tsv"></label><details><summary>Выбрать документ проекта</summary><label>Найти файл<input type="search" data-document-query></label><div data-documents></div><button type="button" class="button" data-document-more hidden>Ещё</button></details><div class="spec-editor-range"><label>С листа <input data-from type="number" min="1" max="10000" value="1"></label><label>По лист <input data-to type="number" min="1" max="10000" placeholder="До конца"></label></div><p data-import-status role="status" hidden></p><div data-import-results></div><div class="spec-editor-actions"><button type="button" class="rvt-primary" data-import-create disabled>Создать спецификации</button><button type="button" class="button" data-import-append disabled>Добавить в текущую</button></div></div>`);
  void loadDocuments(true);
 }
 async function loadDocuments(reset:boolean){
  const host=dialogBody.querySelector<HTMLElement>('[data-documents]');if(!host)return;
  const seq=++docSearch;if(reset){docOffset=0;host.textContent='Читаем список…';}
  const q=dialogBody.querySelector<HTMLInputElement>('[data-document-query]')!.value;
  try{
   const result=await request<{items:DocumentRecord[];next_offset:number|null}>('documents',{q,offset:String(docOffset)});
   if(seq!==docSearch||!host.isConnected)return;
   const comparisonMode=!!dialogBody.querySelector('[data-comparison]');
   const html=result.items.filter(d=>!comparisonMode||d.extension==='.pdf').map(d=>`<button type="button" class="button spec-editor-doc" data-document="${escape(d.doc_id)}" data-file-name="${escape(d.relative_path)}">${escape(d.relative_path)}</button>`).join('');
   if(reset)host.innerHTML=html||'<p>Документы не найдены.</p>';else host.insertAdjacentHTML('beforeend',html);
   dialogBody.querySelector<HTMLElement>('[data-document-more]')!.hidden=result.next_offset===null;docOffset=result.next_offset??0;
  }catch(error){if(seq===docSearch)host.textContent=(error as Error).message;}
 }
 const importBusy=(message:string)=>{const t=dialogBody.querySelector<HTMLElement>('[data-import-status]');if(t){t.textContent=message;t.hidden=!message;}};
 function importResults(){
  $('[data-import-results]').innerHTML=found.map(({label,rows,file,checked},i)=>`<label class="spec-editor-candidate"><input type="checkbox" data-candidate="${i}" ${checked?'checked':''}><span><strong>${escape(file.split(/[\\/]/).at(-1))} · ${escape(label)}</strong><small>${rows.length} строк · ${escape(rows.find(r=>r.kind==='item')?.cells[1]?.slice(0,130)??rows[0]?.cells[1]?.slice(0,130))}</small></span></label>`).join('')+(warnings.length?`<details class="spec-editor-warnings"><summary>Ограничения чтения · ${warnings.length}</summary>${warnings.map(w=>`<p>${escape(w)}</p>`).join('')}</details>`:'');
  importButtons();
 }
 function importButtons(){const any=found.some(r=>r.checked);$<HTMLButtonElement>('[data-import-create]').disabled=busy||!any;$<HTMLButtonElement>('[data-import-append]').disabled=busy||!any||!active();}
 async function parse(docId:string,file:string,session:number,from:number,to:number){
  let start=from;
  while(start<=to&&session===importSession&&dialog.open){
   importBusy(`${file.split(/[\\/]/).at(-1)} · читаем с листа ${start}`);
   const result=await request<{tables:Candidate[];warnings:string[];next_unit:number|null}>('parse',{}, {doc_id:docId,start,limit:Math.min(5,to-start+1)});
   if(session!==importSession||!dialog.open)return;
   for(const table of result.tables)found.push({...table,file,checked:true});
   warnings.push(...result.warnings.map(w=>file.split(/[\\/]/).at(-1)+': '+w));
   if(!result.next_unit)break;
   start=result.next_unit;
  }
 }
 async function importFiles(files:(File|{doc_id:string;name:string})[]){
  if(busy)return;
  const from=Number($<HTMLInputElement>('[data-from]').value),to=Number($<HTMLInputElement>('[data-to]').value||10000);
  if(!Number.isInteger(from)||!Number.isInteger(to)||from<1||to<from||to>10000){importBusy('Укажите корректный диапазон листов.');return;}
  const session=importSession;busy=true;importButtons();
  for(const file of files){
   if(session!==importSession||!dialog.open)return;
   try{
    if(file instanceof File)importBusy(`Читаем ${file.name}`);
    const docId=file instanceof File?(await request<{doc_id:string}>('upload',{filename:file.name},file)).doc_id:file.doc_id;
    await parse(docId,file.name,session,from,to);
   }catch(error){warnings.push(file.name+': '+(error as Error).message);}
  }
  if(session!==importSession||!dialog.open)return;
  busy=false;importBusy(found.length?`Таблиц найдено: ${found.length}`:'Спецификации не распознаны.');importResults();
 }
 function addImported(append:boolean){
  const chosen=found.filter(r=>r.checked),rows=chosen.flatMap(r=>r.rows);
  if(!rows.length)return;
  const draft=active();
  if(append&&draft){if(draft.rows.length+rows.length>maxRows)throw Error('Импорт превысит 10 000 строк. Разбейте спецификацию.');checkpoint();draft.rows.push(...rows);change(true);renderRows();}
  else{
   const files=new Map<string,ImportRecord[]>();
   for(const record of chosen){const group=files.get(record.file)??[];group.push(record);files.set(record.file,group);}
   if(drafts.length+files.size>maxDrafts)throw Error('Импорт превысит 50 спецификаций в проекте.');
   const incoming=[...files].map(([file,tables])=>newDraft(file.split(/[\\/]/).at(-1)!.replace(/\.[^.]+$/,''),tables.flatMap(t=>t.rows)));
   checkpoint();drafts.push(...incoming.slice(0,-1));useDraft(incoming.at(-1)!);
  }
  dialog.close();status(`Импортировано строк: ${rows.length}`);
 }
 function combine(){showDialog('Объединить спецификации',`<div class="spec-editor-dialog-fields">${drafts.map(d=>`<label class="spec-editor-candidate"><input type="checkbox" data-combine="${escape(d.id)}"><span>${escape(d.name)} <small>${d.rows.length} строк</small></span></label>`).join('')}<button type="button" class="rvt-primary" data-combine-do>Создать общую спецификацию</button><p data-combine-status role="status"></p></div>`);}
 function combineSelected(){
  const keys=[...dialogBody.querySelectorAll<HTMLInputElement>('[data-combine]:checked')].map(x=>x.dataset.combine),source=drafts.filter(d=>keys.includes(d.id));
  if(source.length<2){$('[data-combine-status]').textContent='Выберите хотя бы две спецификации.';return;}
  const draft=newDraft('Объединённая спецификация',structuredClone(source.flatMap(d=>d.rows)),source[0].drawing);
  checkpoint();useDraft(draft);dialog.close();
 }
 function modify(action:string){
  const draft=active();if(!draft)return;
  const rows=draft.rows,indices=[...selected].sort((a,b)=>a-b),first=indices[0],last=indices.at(-1);
  if(action==='extract'||action==='split'){
   const moved=action==='split'?rows.slice(first+1):indices.map(i=>rows[i]);
   if(!moved.length)return;
   const part=newDraft(draft.name+' · часть',moved,draft.drawing);checkpoint();
   draft.rows=action==='split'?rows.slice(0,first+1):rows.filter((_,i)=>!selected.has(i));useDraft(part);return;
  }
  if(action==='undo'&&undo){({drafts,current}=undo);undo=null;page=0;selected.clear();change(true);render();return;}
  if(['add','section','duplicate'].includes(action)&&rows.length+(action==='duplicate'?indices.length:1)>maxRows)throw Error('В одной спецификации допускается до 10 000 строк.');
  checkpoint();
  if(action==='add'||action==='section'){
   const index=last===undefined?rows.length:last+1;rows.splice(index,0,{kind:action==='section'?'section':'item',cells:emptyCells()});selected=new Set([index]);page=Math.floor(index/pageSize);
  }else if(action==='duplicate'){rows.splice(last!+1,0,...indices.map(i=>structuredClone(rows[i])));selected=new Set(indices.map((_,i)=>last!+1+i));}
  else if(action==='remove'){draft.rows=rows.filter((_,i)=>!selected.has(i));selected.clear();}
  else {const target=first+(action==='up'?-1:1);[rows[first],rows[target]]=[rows[target],rows[first]];selected=new Set([target]);page=Math.floor(target/pageSize);}
  change(true);renderRows();
  if(action==='add'||action==='section')$<HTMLTextAreaElement>(`[data-row="${[...selected][0]}"] [data-cell="1"]`).focus();
 }
 let exporting=false;
 async function generate(format:string){
  const draft=active();if(!draft||exporting)return;
  const problem=draft.rows.findIndex(r=>r.issue);
  if(problem>=0){page=Math.floor(problem/pageSize);renderRows();showSource(problem);throw Error(`Проверьте прочитанную строку ${problem+1}.`);}
  if(!draft.drawing.designation.trim().endsWith('.СО')){const details=$<HTMLDetailsElement>('.spec-editor-stamp');details.open=true;$('[data-field="designation"]').focus();throw Error('Укажите обозначение спецификации с окончанием .СО.');}
  if(['project','title','organization','stage'].some(field=>!draft.drawing[field as keyof Drawing].trim())){$<HTMLDetailsElement>('.spec-editor-stamp').open=true;throw Error('Заполните объект, наименование, организацию и стадию.');}
  if(!draft.rows.some(r=>r.kind==='item'))throw Error('Добавьте хотя бы одну позицию.');
  exporting=true;status('Формируем листы…');
  try{
   const result=await prepareSpecificationPdf(printRows(draft.rows),{...draft.drawing});
   if(format==='preview'){
    showDialog('Листы',`<div class="spec-editor-bar">${button('prev-sheet','←')}<span data-sheet-count></span>${button('next-sheet','→')}</div><div class="spec-editor-preview" data-sheet></div>`);
    let i=0;const render=()=>{$('[data-sheet]').replaceChildren(gostSvg(result.pages[i]));$('[data-sheet-count]').textContent=`${i+1} из ${result.pages.length}`;disabled('prev-sheet',i===0);disabled('next-sheet',i===result.pages.length-1);};
    $('[data-action="prev-sheet"]').onclick=()=>{i--;render();};$('[data-action="next-sheet"]').onclick=()=>{i++;render();};render();
   }else{
    const bytes=format==='pdf'?result.pdf():specificationDocx(result.pages);
    const link=document.createElement('a'),object=URL.createObjectURL(new Blob([Uint8Array.from(bytes).buffer],{type:format==='pdf'?'application/pdf':'application/vnd.openxmlformats-officedocument.wordprocessingml.document'}));
    link.href=object;link.download=draft.drawing.designation.replace(/[<>:"/\\|?*]/g,'-')+'.'+format;link.click();setTimeout(()=>URL.revokeObjectURL(object),1000);
   }
   status('Листов: '+result.pages.length);
  }finally{exporting=false;}
 }
 root.addEventListener('input',event=>{
  const input=event.target as HTMLInputElement|HTMLTextAreaElement,draft=active();
  if(input.matches('[data-document-query]')){void loadDocuments(true);return;}
  if(input.matches('[data-comparison-query]')){comparisonPage=0;renderComparison();return;}
  if(!draft)return;
  if(input.dataset.field){const field=input.dataset.field as keyof Drawing;draft.drawing[field]=input.value;$('[data-designation]').textContent=draft.drawing.designation;change();}
  else if(input.dataset.cell!==undefined){const row=draft.rows[Number(input.closest<HTMLElement>('[data-row]')!.dataset.row)];row.cells[Number(input.dataset.cell)]=input.value;if(row.accepted)delete row.accepted[input.dataset.cell];if(row.source)row.edited=true;change();}
  else if(input.matches('[data-name]')&&input.value.trim()){draft.name=input.value;$<HTMLSelectElement>('[data-draft]').selectedOptions[0].text=draft.name;change();}
 });
 root.addEventListener('change',event=>{
  const input=event.target as HTMLInputElement|HTMLSelectElement;
  if(input.matches('[data-draft]')){current=input.value;page=0;selected.clear();render();}
  else if(input.matches('[data-name]')&&!input.value.trim()){input.value=active()!.name;}
  else if(input instanceof HTMLInputElement&&input.dataset.select!==undefined){const row=Number(input.dataset.select);if(input.checked)selected.add(row);else selected.delete(row);input.closest('tr')!.setAttribute('aria-selected',String(input.checked));count();}
  else if(input instanceof HTMLInputElement&&input.matches('[data-select-page]')){active()!.rows.slice(page*pageSize,(page+1)*pageSize).forEach((_,i)=>input.checked?selected.add(page*pageSize+i):selected.delete(page*pageSize+i));renderRows();}
  else if(input instanceof HTMLInputElement&&input.dataset.candidate!==undefined){found[Number(input.dataset.candidate)].checked=input.checked;importButtons();}
  else if(input instanceof HTMLInputElement&&input.matches('[data-import-file]')){const files=[...(input.files??[])];input.value='';void importFiles(files);}
  else if(input instanceof HTMLInputElement&&input.matches('[data-comparison-file]')){const file=input.files?.[0];input.value='';if(file)void compareReport(file);}
  else if(input.dataset.rowKind!==undefined){const index=Number(input.dataset.rowKind);checkpoint();active()!.rows[index].kind=input.value as Row['kind'];change(true);renderRows();}
 });
 root.addEventListener('click',event=>{
  const target=(event.target as HTMLElement).closest<HTMLButtonElement>('button');if(!target||target.disabled)return;
  const action=target.dataset.action;
  try{
   if(action==='new'){const draft=newDraft();checkpoint();useDraft(draft);}
   else if(action==='import')openImport();
   else if(action==='combine')combine();
   else if(action==='compare')openComparison();
   else if(action==='compare-draft'){
    const other=drafts.find(d=>d.id===$<HTMLSelectElement>('[data-comparison-draft]').value);
    if(other){comparisonPage=0;void runComparison({reference_rows:other.rows});}
   }
   else if(action==='close')dialog.close();
   else if(action==='save')void save();
   else if(action==='source')showSource(Number(target.closest<HTMLElement>('[data-row]')!.dataset.row));
   else if(action==='previous'||action==='next'){page+=action==='previous'?-1:1;renderRows();}
   else if(action&&['pdf','docx','preview'].includes(action))void generate(action).catch(error=>status(error.message,true));
   else if(action&&['add','section','duplicate','remove','extract','split','undo','up','down'].includes(action))modify(action);
   else if(target.dataset.document){
    if(dialogBody.querySelector('[data-comparison]'))void compareReport(target.dataset.document);
    else void importFiles([{doc_id:target.dataset.document,name:target.dataset.fileName!}]);
   }
   else if(target.matches('[data-document-more]'))void loadDocuments(false);
   else if(target.dataset.acceptComparison!==undefined)acceptComparison(Number(target.dataset.acceptComparison));
   else if(target.dataset.comparisonStep!==undefined){comparisonPage+=Number(target.dataset.comparisonStep);renderComparison();}
   else if(target.matches('[data-import-create],[data-import-append]'))addImported(target.matches('[data-import-append]'));
   else if(target.matches('[data-combine-do]'))combineSelected();
   else if(target.dataset.reviewed!==undefined){checkpoint();delete active()!.rows[Number(target.dataset.reviewed)].issue;change(true);renderRows();dialog.close();}
  }catch(error){const message=(error as Error).message;if(dialog.open){const p=document.createElement('p');p.setAttribute('role','alert');p.textContent=message;dialogBody.querySelector('[role="alert"]')?.remove();dialogBody.append(p);}else status(message,true);}
 });
 render();
}
