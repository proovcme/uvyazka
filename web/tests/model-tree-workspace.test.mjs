import test from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'esbuild';
import {Window} from 'happy-dom';
import {fileURLToPath} from 'node:url';

test('workspace wires simple/parameter search, hidden rows, selection, reset and reload to the renderer',async t=>{
 const win=new Window({url:'http://localhost/simulation/?project=test'});
 t.after(()=>{win.dispatchEvent(new win.Event('pagehide'));win.happyDOM.close();});
 for(const name of ['document','location','history','Option','CustomEvent','Event','localStorage'])Object.defineProperty(globalThis,name,{value:win[name],writable:true,configurable:true});
 globalThis.window=win;globalThis.addEventListener=win.addEventListener.bind(win);globalThis.matchMedia=win.matchMedia.bind(win);globalThis.requestAnimationFrame=win.requestAnimationFrame.bind(win);globalThis.cancelAnimationFrame=win.cancelAnimationFrame.bind(win);
 document.body.innerHTML='<div id="app"></div>';
 globalThis.Option=function(text,value){const option=document.createElement('option');option.textContent=text;option.value=value;return option;};
 const make=(id,name,power,storey)=>({id,step_id:Number(id),name,role:'element',storey_id:storey,class:'IfcPump',materials:[],global_id:'gid-'+id,property_sets:{Technical:{Power:power}},quantity_sets:{},mesh:{},source:{}});
 const model={model_id:'a'.repeat(64),contract:'ModelPackage',source:{filename:'sample.rvt',format:'rvt',schema:'IFC2X3',sha256:'a'.repeat(64)},statistics:{physical_elements:3,meshes:3},storeys:[{id:'L1',name:'Первый'},{id:'L2',name:'Второй'}],systems:[],elements:[make('1','Насос A',15,'L1'),make('2','Насос B',5,'L1'),make('3','Установка',812345,'L2')]};
 globalThis.fetch=async input=>{
  const url=new URL(String(input),'http://localhost');
  if(url.pathname==='/api/rvt/catalog')return new Response(JSON.stringify({document:{schema_version:1,schema_sha256:'b'.repeat(64),status:'partial',clipped_records:0,source:{filename:'sample.rvt',sha256:'a'.repeat(64),size_bytes:42},summary:{},evaluated_schedule_body_available:false,shared_store:{project_id:'test',extraction_id:'f'.repeat(64),origin:'native_extraction'},records:[{identity:{element_id:'9007199254740993'},class_name:'DBViewDrafting',kind:'view',status:'partial',source:{stream:'Partitions/1'},graph:{objects:[{class_name:'DBViewDrafting',fields:{m_viewName:'Первый лист',m_sheetNumber:'АР-1'}}],edges:[]}}]}}));
  if(url.pathname.endsWith('/geometry.bin'))return new Response(new ArrayBuffer(4));
  let body;if(url.pathname==='/api/projects')body={projects:[{id:'test',name:'Test'}],default_project:'test'};
  else if(url.pathname.endsWith('/models'))body={items:[{model_id:'a'.repeat(64),name:'sample'}]};
  else if(url.pathname.endsWith('/runs'))body={items:[]};
  else if(url.pathname.endsWith('/model'))body=model;
  else throw Error('Unexpected fixture URL '+url);
  return new Response(JSON.stringify(body),{headers:{'Content-Type':'application/json'}});
 };
 const result=await build({entryPoints:[fileURLToPath(new URL('../src/main.ts',import.meta.url))],bundle:true,write:false,format:'esm',loader:{'.css':'empty','.svg':'dataurl'},define:{'import.meta.env.VITE_UVYAZKA_DEMO':'"0"'},plugins:[{name:'presentation-stubs',setup(build){
  build.onResolve({filter:/^\.\/viewer$/},()=>({path:'viewer',namespace:'fixture'}));
  build.onResolve({filter:/^\.\/spatial-panel$/},()=>({path:'spatial',namespace:'fixture'}));
  build.onLoad({filter:/.*/,namespace:'fixture'},args=>({contents:args.path==='spatial'?'export const spatialPanel=()=>({reset(){}});':`export class Viewer { constructor(){globalThis.__workspaceViewer=this;return new Proxy(this,{get:(o,k)=>k in o?o[k]:()=>{}});} visible=[];loads=0;load(){this.loads++;}show(ids){this.visible=[...ids];} }`,loader:'js'}));
 }}]});
 await import('data:text/javascript;base64,'+Buffer.from(result.outputFiles[0].text).toString('base64'));
 const node=id=>document.getElementById(id),wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
 const until=async predicate=>{for(let i=0;i<100&&!predicate();i++)await wait(10);assert.ok(predicate());};
 await until(()=>globalThis.__workspaceViewer.visible.length===3||!node('error').hidden);assert.equal(node('error').hidden,true,node('error').textContent);assert.deepEqual(globalThis.__workspaceViewer.visible,['1','2','3']);
 await until(()=>document.querySelector('.branch-document'));
 const sourceCatalogue=document.querySelector('.branch-document').parentElement;assert.equal(sourceCatalogue.open,false);sourceCatalogue.open=true;
 const sheets=document.querySelector('.branch-document');sheets.open=true;sheets.dispatchEvent(new win.Event('toggle'));document.querySelector('.document-item').click();assert.equal(node('rvt-document').open,true);assert.equal(node('rvt-show-source-records').checked,true);assert.match(node('rvt-record-detail').textContent,/9007199254740993/);assert.match(node('rvt-catalog-storage').textContent,/Общая база/);node('rvt-document-close').click();
 node('element-search').value='Насос A';node('element-search').dispatchEvent(new win.Event('input'));assert.equal(node('hide-matches').disabled,true);await wait(220);
 assert.equal(document.querySelectorAll('.element-item').length,1);assert.deepEqual(globalThis.__workspaceViewer.visible,['1']);
 node('visibility-filter').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['1','2','3']);
 node('hide-matches').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['2','3']);assert.equal(document.querySelectorAll('.element-item').length,1);
 node('show-matches').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['1','2','3']);
 document.querySelector('.element-item').click();node('hide-selected').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['2','3']);
 const loads=globalThis.__workspaceViewer.loads;node('models').dispatchEvent(new win.Event('change'));await until(()=>globalThis.__workspaceViewer.loads>loads);assert.deepEqual(globalThis.__workspaceViewer.visible,['2','3']);
 node('reset-visibility').click();node('parameter-name').value='Power';node('parameter-operator').value='gte';node('parameter-value').value='10';node('parameter-operator').dispatchEvent(new win.Event('change'));
 assert.equal(document.querySelectorAll('.element-item').length,2);node('isolate-matches').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['1','3']);
 node('reset-visibility').click();node('element-search').value='Насос A';node('element-search').dispatchEvent(new win.Event('input'));await wait(220);document.querySelector('.element-item').click();
 node('element-search').value='';node('element-search').dispatchEvent(new win.Event('input'));await wait(220);
 const level2=[...document.querySelectorAll('#level-filter input')].find(input=>input.value===JSON.stringify('L2'));assert.ok(level2);level2.click();assert.deepEqual(globalThis.__workspaceViewer.visible,['3']);node('show-selected').click();assert.equal(node('visibility-filter').checked,false);assert.equal(level2.checked,true);assert.deepEqual(globalThis.__workspaceViewer.visible,['1','2','3']);
 node('reset-visibility').click();node('tree-grouping').value='levels';node('tree-grouping').dispatchEvent(new win.Event('change'));assert.equal(document.querySelectorAll('.branch-storey').length,2);
 const levels=document.querySelectorAll('#level-filter input');levels[0].click();levels[1].click();assert.deepEqual(globalThis.__workspaceViewer.visible,['1','2','3']);
 node('parameter-name').value='Power';node('parameter-value').value='10';node('parameter-operator').value='gte';node('add-parameter').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['1','3']);
 node('parameter-name').value='Наименование';node('parameter-value').value='Насос';node('parameter-operator').value='contains';node('parameter-operator').dispatchEvent(new win.Event('change'));assert.deepEqual(globalThis.__workspaceViewer.visible,['1']);
 node('parameter-combine').value='any';node('parameter-combine').dispatchEvent(new win.Event('change'));assert.deepEqual(globalThis.__workspaceViewer.visible,['1','2','3']);
 node('element-search').value='812345';node('element-search').dispatchEvent(new win.Event('input'));await wait(220);assert.equal(document.querySelectorAll('.element-item').length,0);
 node('reset-visibility').click();node('element-search').value='Насос';node('element-search').dispatchEvent(new win.Event('input'));await wait(220);node('visibility-filter').click();
 const pumps=[...document.querySelectorAll('.element-item')];pumps[0].click();pumps[1].dispatchEvent(new win.MouseEvent('click',{bubbles:true,ctrlKey:true}));
 assert.equal(node('selection-count').textContent,'Выбрано 2');node('hide-selected').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['3']);
 assert.equal(node('hidden-count').textContent,'Скрыто: 2');
 // Lose selection and use a query which cannot find the hidden pumps.
 node('system-filter').dispatchEvent(new win.Event('change'));assert.equal(node('selection-count').textContent,'Выбрано 0');
 node('element-search').value='Установка';node('element-search').dispatchEvent(new win.Event('input'));await wait(220);
 const beforeBrowse=[...globalThis.__workspaceViewer.visible];node('browse-hidden').click();
 assert.deepEqual(globalThis.__workspaceViewer.visible,beforeBrowse,'browsing hidden rows must not change 3D visibility');
 assert.equal(document.querySelectorAll('.element-item').length,2);assert.equal(node('hidden-list-note').hidden,false);
 assert.ok([...document.querySelectorAll('.tree-element-row input')].every(input=>!input.checked));
 document.querySelector('.tree-element-row input').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['1','3']);
 assert.equal(node('hidden-count').textContent,'Скрыто: 1');assert.equal(document.querySelectorAll('.element-item').length,1);
 assert.equal(node('element-search').value,'Установка');assert.equal(node('visibility-filter').checked,false);
 node('restore-hidden').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['1','2','3']);
 assert.equal(node('hidden-count').textContent,'Скрыто: 0');assert.equal(node('restore-hidden').disabled,true);
 assert.equal(node('hidden-list-note').hidden,true);assert.equal(node('element-search').value,'Установка');
 node('undo-visibility').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['1','3']);
 node('undo-visibility').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['3']);
 node('element-search').value='Насос';node('element-search').dispatchEvent(new win.Event('input'));await wait(220);

 node('undo-visibility').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['1','2','3']);assert.equal(node('element-search').value,'Насос');
 node('reset-visibility').click();node('undo-visibility').click();assert.equal(node('element-search').value,'Насос');assert.equal(node('visibility-filter').checked,false);

 node('reset-visibility').click();if(node('visibility-filter').checked)node('visibility-filter').click();node('element-search').value='Насос A';node('element-search').dispatchEvent(new win.Event('input'));await wait(220);document.querySelector('.element-item').click();node('hide-selected').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['2','3']);
 node('element-search').value='Установка';node('element-search').dispatchEvent(new win.Event('input'));await wait(220);node('visibility-filter').click();assert.deepEqual(globalThis.__workspaceViewer.visible,['3']);
 node('open-specifications').click();[...document.querySelectorAll('.spec-template-cards button')].find(b=>b.textContent.includes('Произвольная таблица')).click();document.querySelector('[data-build]').click();document.querySelector('[data-table] tbody tr td button').click();
 assert.equal(node('visibility-filter').checked,false);assert.deepEqual(globalThis.__workspaceViewer.visible,['1','2','3']);assert.equal(node('selection-count').textContent,'Выбрано 1');assert.equal(node('element-search').value,'Установка','navigating from a table preserves the tree query');

});
