// Indexed row selection. All numeric parsing and revision checks run in the shared project core.
const roles={quantity:'ВОР',estimate:'Смета',contract_quantity:'Договор',actual:'Обмер',claimed:'Акт'}
const labels={position:'Позиция',unit:'Единица',quantity:'Количество',scope:'Участок работ',rate:'Цена за единицу'}
export const describeLine=i=>[roles[i.role],i.document_number,'поз. '+i.position,'ред. '+i.edition,
  i.finish,i.scope,i.quantity+' '+i.unit,i.path,i.locator].filter(Boolean).join(' · ')

export function volumeView({snap,data,report,rows,esc,field,select,opt,button,table,get,post,notice,dialog,reload}){
  const statement=r=>report.external[r.id].statement
  const lines=r=>snap.statements?.[r.id]||[]
  const value=(r,k)=>Object.hasOwn(statement(r)?.totals||{},k)?statement(r).totals[k]:r[k]
  const link=(r,k)=>lines(r).some(l=>l.role===k)
  const controls=(r,action,title,key='')=>button(action,title,`data-key="${esc(r.id)}" data-line="${esc(key)}"`)
  function details(r){
    const summary=statement(r)
    if(!summary)return ''
    const parts=summary.project_minus_estimate
    return `<div class="lc-pad lc-statement" data-statement="${esc(r.id)}">
      <div class="lc-row"><h3>${esc(r.title)} · ${esc(r.volumes_on)}</h3>
      ${data.historical?'':controls(r,'volume-add','Добавить строку')}</div>
      ${summary.problems.length?`<div class="lc-warn">${summary.problems.map(p=>`<div>${esc(p)}</div>`).join('')}</div>`:''}
      ${report.external[r.id].problem?`<p class="lc-warn">${esc(report.external[r.id].problem)}</p>`:''}
      ${Object.hasOwn(summary.totals,'estimate')?`<p>Смета · ${esc(summary.totals.estimate??'—')} ${esc(r.unit)} · ${Object.entries(summary.estimate_cost).map(([k,v])=>esc(v+' '+k)).join(' / ')||'сумма не определена'}</p>`:''}
      ${parts?`<p>Стоимость проекта по цене работы минус смета · <strong>${esc(parts.total)} ${esc(parts.currency)}</strong>. За счёт объёма · ${esc(parts.by_quantity)}, за счёт цены · ${esc(parts.by_rate)}.</p>`:''}
      ${summary.sections?.length?table(['Участок','Обмер','Предъявлено','Акт − обмер'],summary.sections.map(s=>`<tr>
        <td>${esc(s.scope)}</td>${[s.actual,s.claimed,s.difference].map(v=>`<td>${v==null?'Нет данных':esc(v+' '+r.unit)}</td>`).join('')}</tr>`)):''}
      <h3>Исходные строки</h3>
      ${table(['Документ','Период','Участок','Объём','Источник','Действия'],lines(r).map(i=>`<tr>
        <td>${esc(roles[i.role])} · ${esc(i.document_number)}<br>Поз. ${esc(i.position)} · ред. ${i.edition}</td>
        <td>${i.start?esc(i.start+' — '+i.finish):'—'}${i.finish>r.volumes_on?'<br>Вне расчёта':''}</td>
        <td>${esc(i.scope||'—')}</td><td>${esc(i.quantity+' '+i.unit)}${i.rate?'<br>× '+esc(i.rate+' '+i.currency):''}</td>
        <td>${esc(i.path)}<br>${esc(i.locator)}<details><summary>Ячейки</summary>${Object.entries(i.cells).map(([k,a])=>esc(labels[k]+' · '+a)).join('<br>')}</details></td>
        <td>${data.historical?'':controls(r,'volume-edit','Исправить',i.key)+' '+controls(r,'volume-remove','Исключить',i.key)}</td></tr>`))}
      </div>`
  }
  function open(action,workId,lineId){
    const work=rows[workId],old=lines(work).find(i=>i.key===lineId)
    const remove=action==='volume-remove'
    const initial=old?JSON.stringify({doc_id:old.doc_id,sha256:old.sha256}):''
    dialog.innerHTML=`<form data-volume><div class="lc-row"><h2>${remove?'Исключить строку':old?'Новая редакция позиции':'Строка ведомости'}</h2>${button('close','Закрыть')}</div>
      <p>${esc(work.title)} · ${esc(work.unit)}</p>${old?`<div class="lc-quote">${esc(describeLine(old))}</div>`:''}
      ${remove?'<p>Строка останется в предыдущей версии.</p>':`
      <div class="lc-pair">${select('role',roles,old?.role,'Вид документа')}${field('document_number',old?.document_number,true,'Номер документа')}</div>
      <div class="lc-pair">${field('edition',(old?.edition||0)+1,true,'Редакция','number')}<div data-currency>${field('currency',old?.currency||work.currency||'RUB',false,'Валюта сметы')}</div></div>
      <div data-period><p>Выберите объём за период без накопления и уникальное обозначение участка для сопоставления акта с обмером.</p>
      <div class="lc-pair">${field('start',old?.start,false,'С','date')}${field('finish',old?.finish,false,'По','date')}</div></div>
      <fieldset><legend>Таблица проекта</legend>
        <div class="lc-row">${field('lookup','',false,'Часть имени файла')}${button('docs','Найти файл')}</div>
        <label>Файл<select name="document" required>${opt('','Выберите XLSX, XLSM, CSV или TSV')}${old?opt(initial,old.path,initial):''}</select></label>
        <div class="lc-row">${field('query','',false,'Текст в строке')}<button type="button" data-load>Показать строки</button></div>
        <div data-preview></div><div class="lc-pair" data-cells></div>
      </fieldset>
      <p>Редакция с тем же видом документа, номером и позицией заменяет предыдущую. Формулы не вычисляются.</p>`}
      <div class="lc-pair">${field('volumes_on',work.volumes_on,true,'Дата сверки','date')}${field('actor',snap.actor,true,'Автор')}</div>
      ${field('reason','',true,'Причина изменения')}<div role="alert"></div>
      <button class="lc-primary">${remove?'Исключить из новой версии':'Сохранить версию'}</button></form>`
    const form=dialog.querySelector('form'),f=form.elements,find=s=>form.querySelector(s)
    let page,line,generation=0
    function drawCells(){
      const role=f.role.value,period=['actual','claimed'].includes(role)
      find('[data-currency]').hidden=role!=='estimate'
      find('[data-period]').hidden=!period
      f.start.required=f.finish.required=period
      const choices={'':'Выберите ячейку'}
      for(const [a,c] of Object.entries(line?.cells||{}))if(c.usable)choices[a]=a+' · '+c.value
      const fields=['position','unit','quantity',...(period?['scope']:role==='estimate'?['rate']:[])]
      find('[data-cells]').innerHTML=line?fields.map(k=>select('cell_'+k,choices,'',labels[k])).join(''):''
      for(const el of form.querySelectorAll('[data-cells] select'))el.required=true
    }
    async function read(offset){
      const token=++generation
      const slot=find('[data-preview]')
      line=page=null
      drawCells()
      slot.textContent=''
      if(!f.document.value){notice('Выберите таблицу');return}
      slot.textContent='Читаем таблицу…'
      notice('')
      try{
        const result=await get('structure/lifecycle-volume-rows',{...JSON.parse(f.document.value),query:f.query.value,offset})
        if(!form.isConnected||token!==generation)return
        page=result
        slot.innerHTML=page.items.length?`<label>Строка<select name="row" required>${opt('','Выберите строку')}${page.items.map((i,n)=>opt(String(n),[i.sheet,'№ '+i.row_number,...Object.values(i.cells).map(c=>c.value)].filter(Boolean).join(' · ').slice(0,200))).join('')}</select></label>
          <div class="lc-row">${offset?'<button type="button" data-back>Назад</button>':''}${page.next_offset?'<button type="button" data-next>Далее</button>':''}</div>
          <div data-literal></div>`:'По запросу нет строк'
        if(!page.items.length)return
        if(offset)find('[data-back]').onclick=()=>read(offset-10)
        if(page.next_offset)find('[data-next]').onclick=()=>read(page.next_offset)
        f.row.onchange=()=>{
          line=f.row.value===''?null:page.items[Number(f.row.value)]
          find('[data-literal]').textContent=Object.entries(line?.cells||{}).map(([a,c])=>a+' · '+c.value+(c.usable?'':' (недоступно)')).join('  |  ')
          drawCells()
        }
      }catch(err){if(token===generation)slot.textContent=err.message}
    }
    if(!remove){
      f.edition.min=String((old?.edition||0)+1)
      if(old){f.role.disabled=true;f.document_number.readOnly=true}
      f.role.onchange=drawCells
      f.document.onchange=find('[data-load]').onclick=()=>read(0)
      drawCells()
      if(old)read(0)
    }
    form.onsubmit=async e=>{
      e.stopPropagation()
      e.preventDefault()
      const submit=find('.lc-primary')
      if(submit.disabled)return
      const selection={work_id:workId,volumes_on:f.volumes_on.value,lines:[],remove:remove?[old.key]:[]}
      if(!remove){
        if(!line){notice('Выберите строку таблицы');return}
        const role=f.role.value,cells={}
        for(const el of form.querySelectorAll('[data-cells] select'))cells[el.name.slice(5)]=el.value
        const spec={role,cells,document_number:f.document_number.value.trim(),edition:Number(f.edition.value),
          doc_id:page.doc_id,sha256:page.sha256,parser_revision:page.parser_revision,page_number:line.page_number}
        if(old)spec.replaces=old.key
        if(role==='estimate')spec.currency=f.currency.value.trim()
        if(['actual','claimed'].includes(role))Object.assign(spec,{start:f.start.value,finish:f.finish.value})
        selection.lines.push(spec)
      }
      submit.disabled=true
      try{
        await post('lifecycle',{volume_selection:selection,records:[],expected_revision:snap.revision,request_id:crypto.randomUUID(),
          title:f.reason.value.trim().slice(0,160),reason:f.reason.value.trim(),actor:f.actor.value.trim(),stage:snap.stage,point:snap.point})
        dialog.close()
        await reload()
      }catch(err){notice(err.message)}finally{submit.disabled=false}
    }
    dialog.showModal()
  }
  return {value,link,details,open,controls}
}
