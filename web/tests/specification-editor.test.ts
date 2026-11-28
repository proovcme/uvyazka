import test from 'node:test';
import assert from 'node:assert/strict';
import {Window} from 'happy-dom';
import {mount,printRows} from '../src/specification-editor.ts';

test('a new ordering preserves position marks and regenerates the sequence in graph 2',()=>{
 const cells=(position:string,name:string)=>[position,name,'','','','шт.','1','',''];
 const rows=printRows([
  {kind:'item',cells:cells('А-2','24. Насос')},
  {kind:'item',cells:cells('А-1','10. Вентилятор')},
  {kind:'section',cells:['','Изоляция','К-FLEX ST','','K-FLEX','','','','']},
  {kind:'item',cells:cells('И-1','Трубка')},
 ]);
 assert.deepEqual(rows.map(row=>row.cells.slice(0,2)),[
  ['А-2','1. Насос'],['А-1','2. Вентилятор'],['','Изоляция'],['И-1','1. Трубка'],
 ]);
});

test('comparison shows source evidence and applies an edit only after acceptance',async t=>{
 const win=new Window({url:'http://localhost/'});
 t.after(()=>win.happyDOM.close());
 for(const key of ['document','HTMLInputElement','Option'] as const){
  const previous=Object.getOwnPropertyDescriptor(globalThis,key);
  t.after(()=>previous?Object.defineProperty(globalThis,key,previous):Reflect.deleteProperty(globalThis,key));
  const value=key==='Option'?function(text:string,id:string){const option=win.document.createElement('option');option.textContent=text;option.value=id;return option;}:win[key];
  Object.defineProperty(globalThis,key,{value,writable:true,configurable:true});
 }
 const source={doc_id:'a'.repeat(32),sha256:'b'.repeat(64),file:'Учебный отчёт.pdf',unit:'Страница 2',table:1,row:7,page:2};
 const cells=(quantity:string)=>['А-1','Насос','P-01','','','шт.',quantity,'',''];
 const drafts=[{id:'1',name:'Рабочая',drawing:{designation:''},rows:[{kind:'item',cells:cells('1')}]},
  {id:'2',name:'Источник',drawing:{designation:''},rows:[{kind:'item',cells:cells('3'),source}]}];
 const saved:unknown[]=[];
 t.mock.method(globalThis,'fetch',async (input:string,options?:RequestInit)=>{
  const path=new URL(input,'http://localhost/').pathname;
  const body=options?.body?JSON.parse(String(options.body)):null;
  if(path.endsWith('/documents'))return Response.json({items:[],next_offset:null});
  if(path.endsWith('/workspace')&&!body)return Response.json({drafts,revision:0,write_token:'test',project_name:'Учебный'});
  if(path.endsWith('/workspace')){saved.push(body);return Response.json({revision:1});}
  assert.equal(path,'/api/specifications/reconcile');
  assert.equal(body.reference_rows[0].cells[6],'3');
  if(body.rows[0].cells[6]==='3')return Response.json({compared:1,proposals:[]});
  return Response.json({compared:1,proposals:[{kind:'update',system:'',name:'Насос',source,index:0,edits:[{field:6,current:'1',reference:'3'}]}]});
 });
 const host=win.document.createElement('div');
 win.document.body.append(host);
 await mount(host as unknown as HTMLElement,'synthetic');
 const click=(selector:string)=>host.querySelector<HTMLButtonElement>(selector)!.click();
 const settle=()=>new Promise<void>(resolve=>setImmediate(resolve));
 const quantity=()=>host.querySelector<HTMLTextAreaElement>('[data-row="0"] [data-cell="6"]')!.value;
 click('[data-action="compare"]');click('[data-action="compare-draft"]');await settle();
 assert.equal(quantity(),'1');
 assert.match(host.querySelector('[data-comparison-results] a')!.getAttribute('href')!,/#page=2$/);
 click('[data-accept-comparison="0"]');await settle();
 assert.equal(quantity(),'3');
 assert.match(host.querySelector('[data-comparison-status]')!.textContent!,/Расхождений не найдено/);
 click('[data-action="close"]');click('[data-action="save"]');await settle();
 const [write]=saved as {drafts:{rows:{accepted:Record<string,unknown>}[]}[]}[];
 assert.deepEqual(write.drafts[0].rows[0].accepted['6'],source);
});
