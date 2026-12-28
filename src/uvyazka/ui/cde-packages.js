import {configuration} from '/cde-baseline.js'
import {mountMap} from '/cde-map.js'
const types={main:'Основной',attachment:'Прилагаемый',reference:'Ссылочный'}
const decisions={accepted:'Принято',returned:'Возврат',pending:'Ждём ответ'}
const titles={planning:'Готов к сборке',shared:'На выдачу',sending:'Идёт запись',conflict:'Конфликт',uncertain:'Проверить запись',published:'Ждём получения',withdrawn:'Отозван',received:'Получено',gap:'Нужны файлы'}
const day=value=>new Date(value).toLocaleDateString('ru-RU')
export function packages({state,source,versions,project,esc,folder,form,post,editor,publisher,live,dialog,advance,focus}){
  const q=(key,val)=>esc(new URLSearchParams({project_id:project,source_id:source.id,[key]:val}).toString())
  const issue=p=>state.issues.find(i=>i.id===p.issue)
  const link=id=>`<a href="/?${esc(new URLSearchParams({project,store:source.id,package:id}).toString())}#cde">Комплект № ${id} ↗</a>`
  const cfg=configuration({project,source,esc,publisher,post,form,link})
  const returned=l=>l.review?.status==='returned'&&!l.successor
  const list=[...state.packages].sort((a,b)=>Number(b.id===focus)-Number(a.id===focus))
  const heading=(p,title)=>`<button data-pack="${p.id}" data-command="${title}">${{edit:'Изменить опись',copy:'Создать по образцу',verify:'Проверить запись'}[title]}</button>`
  function delivery(check){
    if(!check)return ''
    const labels={failed:'Недоставка',delayed:'Задержка',auto:'Автоответ',report:'Служебное уведомление',delivered:'Доставлено сервером',relayed:'Передано дальше',expanded:'Рассылка раскрыта'}
    const notices=check.notices.map(n=>`<p><b>${labels[n.kind]}</b> · ${day(n.received_at)}
      <br>${esc(n.recipient||(n.kind==='auto'?'Проверьте срок отсутствия':'Сверьте адрес в Outlook'))}
      ${esc([n.code,n.detail].filter(Boolean).join(' · '))}</p>
      ${n.results?.length?`<details class="cde-dsn"><summary>Строки отчёта · ${n.results.length}</summary>
        ${n.results.map(r=>`<div ${r.selected?'class="target"':''}>
          <b>${esc(r.recipient||'Адрес не разобран')}${r.selected?' · адресат комплекта':''}</b>
          <span>${r.valid?labels[r.action]:'Требует проверки'} · ${esc([r.code,r.detail,r.smtp?'SMTP '+r.smtp:''].filter(Boolean).join(' · '))}</span>
          <small>Вложение № ${r.part} · запись ${r.index}</small></div>`).join('')}
        ${n.original?`<small>Исходящее · ${esc(n.original)}</small>`:''}</details>`:''}`).join('')
    return `<section class="cde-delivery-log">${notices||'<small>Связанных уведомлений не найдено</small>'}
      <small>${check.partial?'Поиск неполный. ':''}Получение подтверждается отдельно.</small></section>`
  }
  function holders(p){
    if(!p.copies?.length)return ''
    const done=p.copies.filter(c=>c.recall).length
    return `<details class="copy-register" ${done<p.copies.length?'open':''}><summary>Прежние копии · отозвано ${done} из ${p.copies.length}</summary>
      ${p.copies.map((c,i)=>`<div class="copy-holder"><div><b>${esc(c.recipient)}</b> · ${link(c.previous)}
        <small>${c.whole?'Весь комплект · '+esc(c.code)+' · Выпуск № '+c.version+' → № '+c.replacement:esc(c.code)+' · № '+c.version+' → '+esc(c.after)+' · № '+c.replacement}</small>
        <div class="copy-steps"><span class="done">Выдано</span><span class="${c.notice?'done':''}">Уведомление</span><span class="${c.recall?'done':''}">Отзыв</span></div>
        ${[c.notice,c.recall].map((e,j)=>e?`<small>${j?'Отзыв':'Уведомление'} · ${day(e.occurred_on+'T12:00:00')} · ${esc(e.evidence)} · ${esc(e.actor)}</small>`:'').join('')}</div>
        ${publisher&&!c.recall?c.whole&&c.notice&&!p.receipt?'<small>Ждём получения полного комплекта</small>':`<button data-command="copy-${i}" data-pack="${p.id}">${c.notice?'Подтвердить отзыв':'Учесть уведомление'}</button>`:''}</div>`).join('')}</details>`
  }
  function letters(p){
    if(p.state!=='published')return ''
    const records=p.letters||[]
    const pending=records.length&&!records[0].dispatch
    return `<details class="pack-origin" ${records.length?'open':''}><summary>Сопроводительные письма · ${records.length} · Отправок ${p.delivery?.attempts||0}</summary>
      ${records.map(l=>`<p><a target="_blank" rel="noopener" href="/api/structure/cde/letter?${q('letter',l.id)}">Исх. № ${esc(l.number)} от ${day(l.issued_on+'T12:00:00')} ↗</a>
        · <a download href="/api/structure/cde/letter?${q('letter',l.id)}&amp;download=html">Скачать ↓</a>
        ${l.retry?`<small>Повтор исх. № ${esc(l.retry.number)} · ${esc(l.retry.code)} · ${esc(l.retry.previous_address)} → ${esc(l.dispatch?.outlook?.address||(l.dispatch?'отправка по реестру':'ожидает отправки'))} · ${esc(l.retry.reason)}</small>`:''}
        <small>${l.dispatch?'Отправлено '+day(l.dispatch.sent_on+'T12:00:00')+' · '+esc(l.dispatch.evidence):'Отправка не подтверждена'}</small>
        ${l.dispatch?.outlook?`<small>ZIP проверен · ${esc(l.dispatch.outlook.attachment.name)} · ${esc(l.dispatch.outlook.recipient)}</small>`:''}</p>`).join('')}
      ${publisher&&!p.annulled&&!(p.batch&&p.receipt)?`<div class="cde-actions">
        ${records[0]?.failure&&!p.receipt?`<button data-command="retry" data-pack="${p.id}">Повторная доставка</button>`:
          pending&&records[0]?.retry?'':`<button data-command="letter" data-pack="${p.id}">${records.length?'Новое письмо':'Подготовить письмо'}</button>`}
        ${pending?`<button data-command="outlook" data-pack="${p.id}">Сверить с Outlook</button><button data-command="dispatch" data-pack="${p.id}">Учесть отправку</button>`:''}</div>`:''}</details>`
  }
  function mailing(p){
    const g=p.batch
    if(!g)return ''
    const labels={...titles,sent:'Ждём квитанцию',waiting:'Ждём отправку',failed:'Недоставка',delayed:'Задержка',retry_pending:'Подтвердить повтор',resent:'Повтор отправлен'}
    return `<details class="cde-batch" ${p.id===focus||g.id===p.id?'open':''}>
      <summary>Рассылка № ${g.id} · Получили ${g.received} из ${g.total}${g.retry?' · На контроле '+g.retry:''}</summary>
      <a target="_blank" rel="noopener" href="/api/structure/cde/batch?${q('batch',g.id)}">Лист рассылки для печати ↗</a>
      <p>Реестр · ${({open:'Требуется сверка',approved:'Список утверждён',changed:'Изменились участники'})[g.audit.state]}</p>
      ${g.audit.items.filter(i=>i.status!=='confirmed').map(i=>`<small>${esc(i.name)} · ${({match:'Есть совпадение',missing:'Не найден',changed:'Данные изменились',ambiguous:'Несколько совпадений'})[i.status]}</small>`).join('')}
      ${publisher&&g.audit.state!=='approved'?`<button data-command="recipients" data-pack="${p.id}">Сверить список</button>`:''}
      ${g.audit.history.map(v=>`<small>${day(v.at)} · ${esc(v.actor)} · ${esc(v.reason)}</small>`).join('')}
      <div class="batch-track" aria-hidden="true">${g.rows.map(r=>`<i data-step="${r.received?'ok':r.retry?'retry':r.attempts?'sent':'wait'}"></i>`).join('')}</div>
      ${g.rows.map(r=>`<div class="batch-row" data-current="${p.id===r.package}"><span>${esc(r.recipient)}<small>${labels[r.status]||'Проверить'} · Отправок ${r.attempts}</small></span>${p.id===r.package?'Здесь':link(r.package)}</div>`).join('')}
    </details>`
  }
  function card(p){
    const status=p.annulled?'withdrawn':p.receipt?'received':!p.issue&&(p.missing||p.stale)?'gap':p.state
    const code=p.id
    const url=p.issue?`/api/structure/cde/file?${q('issue',p.issue)}`:''
    const primary=(key,label)=>`<button class="cde-primary" data-pack="${code}" data-command="${key}">${label}</button>`
    const count=p.lines.filter(l=>l.kind!=='reference').length
    const ready=count-p.missing-p.stale
    return `<article class="pack-card" data-pack-id="${code}" data-status="${status}">
      <div class="pack-top"><div><small>Комплект № ${code} · Опись № ${p.revision} · ${day(p.created_at)}</small>
        <h3>${esc(p.title)}</h3><span>${esc(p.recipient)}</span></div><b>${titles[status]}</b></div>
      ${p.series?`<p>Шифр · <b>${esc(p.series)}</b></p>`:''}
      ${p.annulled?`<div class="pack-origin"><b>Экземпляр аннулирован</b> · ${day(p.annulled.occurred_on+'T12:00:00')}
        <small>${esc(p.annulled.evidence)} · ${link(p.annulled.package)}</small></div>`:''}
      ${p.full?`<div class="pack-origin"><b>Полный перевыпуск</b> · ${esc(p.full.basis)}
        <small>Прежние комплекты · ${p.full.previous.map(x=>link(x.package)).join(' · ')}</small>
        <small>Проверено позиций · ${p.full.required}　Без замены файла · ${p.full.retained}　Новых · ${p.lines.length-p.full.required}</small></div>`:''}
      ${mailing(p)}
      ${holders(p)}
      <div class="pack-line"><span><i style="width:${100*ready/count}%"></i></span>
       ${ready} из ${count} актуальны</div>
      ${p.reissue?`<div class="pack-origin">${link(p.reissue.package)} → № ${p.id} · ${esc(p.reissue.basis)}
        ${p.reissue.links.map(l=>`<small>${esc(l.before)} · № ${l.version} → ${esc(l.after)} · № ${l.replacement} · ${esc(l.reason)}</small>`).join('')}</div>`:''}
      ${p.state==='published'?`<div class="pack-verdicts">${Object.entries(decisions).map(([k,v])=>`<span data-result="${k}">${v} · ${p.review[k]}</span>`).join('')}
        ${p.review.pending&&p.review.due?`<b>${p.review.overdue?'Просрочено':'Срок'} · ${day(p.review.due+'T12:00:00')}</b>`:''}</div>`:''}
      <details ${p.id===focus||status==='gap'?'open':''}><summary>Опись · ${p.lines.length}${p.missing?' · Без файла '+p.missing:''}${p.stale?' · Заменено '+p.stale:''}</summary>
       ${p.lines.map(l=>`<div class="pack-doc"><span><b>${esc(l.code)}</b> · ${esc(l.name)}<small>${types[l.kind]}</small>
       ${l.review?`<strong data-result="${l.review.status}">${decisions[l.review.status]}${l.review.reason?' · '+esc(l.review.reason):''}</strong>`:''}
       ${l.successor?`<small>→ ${link(l.successor.package)} · ${esc(l.successor.code)} · ${decisions[l.successor.decision]||titles[l.successor.state]}</small>`:''}</span>
       ${l.version?`<a href="/api/structure/cde/version?${q('version',l.version)}" download>${esc(l.path)} ↓<small>${l.status==='stale'?'Есть новая · ':''}Редакция СОД № ${l.version}</small></a>`:
         l.kind==='reference'?'<small>По ссылке</small>':'<b class="bad">Без файла</b>'}</div>`).join('')}
       <small>Папка выдачи · ${esc(p.folder||'Корень')}${p.destination?' · '+esc(p.destination):''}</small>
       ${p.issue?`<p>${esc(issue(p)?.message||'')} · Выпуск № ${p.issue}</p>`:''}</details>
      ${!p.receipt&&p.review.receipt_due?`<p>${p.review.receipt_overdue?'Получение просрочено':'Получить до'} · ${day(p.review.receipt_due+'T12:00:00')}</p>`:''}
      ${p.receipt?`<p>Получено ${day(p.receipt.received_on+'T12:00:00')} ${p.receipt.incoming?'· Вх. № '+esc(p.receipt.incoming):''} · ${esc(p.receipt.evidence)}</p>`:''}
      ${p.receipt?.reply?`<details><summary>Ответ Outlook · ${esc(p.receipt.reply.sender_address)}</summary>
        <p>${esc(p.receipt.reply.subject)} · ${esc(p.receipt.reply.received_at)}</p>
        <small>Исходящее · ${esc(p.receipt.reply.parent)}<br>Ответ · ${esc(p.receipt.reply.message_id||'Без Message-ID')}</small></details>`:''}
      ${p.review.history.length?`<details><summary>История ответов · ${p.review.history.length}</summary>${p.review.history.map(e=>
        `<p>${e.answered_on?day(e.answered_on+'T12:00:00'):'Сроки'} · ${esc(e.evidence)}<small> · Внёс ${esc(e.actor)} · ${day(e.recorded_at)}</small>
        ${e.correction?`<br>Исправление ответа № ${e.correction.event} · ${esc(e.correction.reason)}`:''}
        ${e.due?' · Ответ до '+day(e.due+'T12:00:00'):''}${e.receipt_due?' · Получить до '+day(e.receipt_due+'T12:00:00'):''}
        ${e.items.map(i=>`<br>${esc(i.code)} · № ${i.version} · ${decisions[i.status]}${i.reason?' · '+esc(i.reason):''}`).join('')}</p>`).join('')}</details>`:''}
      ${cfg.view(p)}
      ${p.verification?`<p>Внешняя сверка · ${p.verification.verified?'Совпадает':'Ошибка'} · ${({import:'На рассмотрении',confirm:'Квитанция подтверждена',reject:'Квитанция отклонена'})[p.verification.action]}<br>${esc(p.verification.source)}</p>`:''}
      ${p.baseline?`<div class="cde-actions"><a href="/api/structure/cde/archive?${q('package',p.id)}" download>Архив с зависимостями ↓</a>
      <a href="/api/structure/cde/manifest?${q('package',p.id)}" download>Отдельная опись ↓</a>
      <a href="/?${esc(new URLSearchParams({project,bi_view:'time',tm_view:'cde',tm_package:p.id}).toString())}#bi">Сверка ZIP и квитанции ↗</a></div>`:''}
      ${letters(p)}
      ${(p.letters||[]).filter(l=>l.checks?.length).map(l=>`<details ${l.checks[0].notices.length?'open':''}>
        <summary>Доставка · исх. № ${esc(l.number)} · проверок ${l.checks.length}</summary>
        ${l.checks.map(c=>`<small>${esc(c.address)} · ${esc(new Date(c.checked_at).toLocaleString('ru-RU'))}</small>${delivery(c)}`).join('')}
        </details>`).join('')}
      ${!live&&['shared','sending','uncertain'].includes(p.state)?'<small>Откройте сервер для публикации или сверки.</small>':''}
      <div class="cde-actions">
        ${!p.issue&&editor?(p.batch?heading(p,'copy'):heading(p,'edit'))+(status==='planning'?primary('seal','Собрать ZIP'):''):''}
        ${editor&&p.state==='published'?`<button data-command="full" data-pack="${code}">Полный перевыпуск</button>`:''}
        ${editor&&p.lines.some(returned)?primary('reissue','Повторная выдача'):''}
        ${publisher&&p.lines.some(l=>l.review?.event&&!l.successor)?`<button data-command="correct" data-pack="${p.id}">Исправить решение</button>`:''}
        ${p.issue&&editor?heading(p,'copy'):''}
        ${publisher&&live&&p.state==='shared'&&!p.stale&&p.batch?.audit.state!=='changed'&&!['changed','revise'].includes(p.baseline?.status)?primary('publish','Опубликовать'):''}
        ${publisher&&live&&['sending','uncertain'].includes(p.state)?heading(p,'verify'):''}
        ${publisher&&!p.annulled&&!p.receipt&&p.letters?.[0]?.dispatch?.outlook?primary('reply','Проверить доставку и ответы Outlook'):''}
        ${publisher&&!p.annulled&&p.state==='published'&&!p.receipt&&!(p.letters?.[0]?.retry&&!p.letters[0].dispatch)?primary('receipt','Подтвердить получение'):''}
        ${publisher&&!p.annulled&&p.state==='published'&&(p.review.pending||!p.receipt)?primary('review',p.review.pending?'Ответ по документам':'Срок получения'):''}
        ${url?`<a href="${url}" download>Скачать ZIP ↓</a>`:''}
      </div></article>`
  }
  function html(){
    return `<div class="pack-header"><b>Комплекты · ${list.length}</b>${editor?'<button data-command="create" class="cde-primary">＋ Новая опись</button>':''}</div>
      ${list.length>1?'<section data-map></section>':''}
      ${list.map(card).join('')||'<div class="cde-welcome">Добавьте обозначения документов и выберите полученные редакции. Пропуски можно заполнить позже.</div>'}`
  }
  function edit(p,copy,complete=false){
    const origin=complete?p:!copy&&p?.full?list.find(x=>x.id===p.full.package):null
    const latest=new Map()
    for(const v of versions)if(!latest.has(v.path))latest.set(v.path,v.version)
    form(origin?'Полный перевыпуск':!p?'Новый комплект':copy?'Комплект по образцу':'Изменить опись',`
      ${origin?`<p>Включите изменённые и неизменённые документы. После получения новой выдачи проверьте отзыв прежних комплектов с этим шифром у получателя.</p>`:''}
      <div class="pack-fields">
      <label>Название<input name="title" maxlength="160" required value="${esc(p?.title||'')}"></label>
      <label>Получатель<input name="recipient" maxlength="250" required ${origin?'readonly':''} value="${esc(p?.recipient||'')}"></label>
      ${!origin&&(!p||copy)?`<label>Другие получатели<textarea name="additional" placeholder="По одному в строке" rows="2"></textarea><small>Для каждого создаётся отдельная опись и свой ZIP. Состав рассылки фиксируется при сохранении.</small></label>`:''}
      <label>Шифр комплекта<input name="series" maxlength="120" ${origin?'required':''} ${origin?.series?'readonly':''} value="${esc(p?.series||'')}"></label>
      ${origin?`<label>Основание<input name="basis" maxlength="500" required value="${esc(!copy&&p.full?.basis||'')}"></label>`:''}
      </div><label>Папка выдачи на сервере<input name="folder" value="${esc(p?.folder??folder)}" placeholder="Корень"></label>
      <div data-lines></div><button type="button" data-append>＋ Документ</button>
      <p>Пустые позиции останутся на контроле. Ссылочные документы перечисляются без файла.</p>`,
      'Сохранить опись',async({title,recipient,folder,series,basis,additional})=>{
        const lines=Array.from(dialog.querySelectorAll('[data-line]'),r=>{
          const val=k=>r.querySelector('[data-'+k+']').value
          return {kind:val('kind'),code:val('code'),name:val('name'),version:Number(val('version'))||null}
        })
        return post({source_id:source.id,action:'manifest',fields:{title,recipient,folder,lines,series,additional:additional?.trim()?additional.split('\n').map(s=>s.trim()).filter(Boolean):undefined,
          ...(origin?{full:{package:origin.id,basis}}:{}),...(p&&!copy?{package:p.id,revision:p.revision}:{})}})
      })
    function append(l={}){
      const r=document.createElement('div')
      r.dataset.line=''
      r.innerHTML=`<div class="pack-fields"><label>Обозначение<input data-code required maxlength="120" value="${esc(l.code||'')}"></label>
        <label>Наименование<input data-name required maxlength="250" value="${esc(l.name||'')}"></label>
        <label>Вид<select data-kind>${Object.entries(types).map(([k,t])=>`<option value="${k}" ${l.kind===k?'selected':''}>${t}</option>`).join('')}</select></label>
        <label>Редакция СОД<select data-version><option value="">Без файла</option>${versions.filter(v=>v.version===l.version||v.version===latest.get(v.path)).map(v=>
          `<option value="${v.version}" ${v.version===l.version?'selected':''}>№ ${v.version} · ${esc(v.path)}${v.version!==latest.get(v.path)?' · заменена':''}</option>`).join('')}</select></label></div>
        <button type="button" data-remove>Убрать строку</button>`
      const kind=r.querySelector('[data-kind]'),select=r.querySelector('[data-version]')
      kind.onchange=()=>{
        select.disabled=kind.value==='reference'
        if(select.disabled)select.value=''
      }
      kind.onchange()
      r.querySelector('[data-remove]').onclick=()=>r.remove()
      dialog.querySelector('[data-lines]').append(r)
      return r
    }
    if(complete){
      const required=new Map()
      const earlier=list.filter(x=>x===p||p.series&&x.state==='published'&&x.recipient===p.recipient&&x.series?.toLowerCase()===p.series.toLowerCase())
      earlier.sort((a,b)=>a.published_at.localeCompare(b.published_at)||a.issue-b.issue)
      for(const pack of earlier){
        for(const link of pack.reissue?.links||[])required.delete(link.before.toLowerCase())
        for(const l of pack.lines)required.set(l.code.toLowerCase(),l)
      }
      for(const l of required.values())append({...l,version:latest.get(l.path)||l.version})
    }else for(const line of p?.lines||[{}])append(line)
    dialog.querySelector('[data-append]').onclick=()=>append().querySelector('input').focus()
  }
  function review(p){
    const pending=p.lines.filter(l=>l.review?.status==='pending')
    const now=new Date(),today=new Date(+now-now.getTimezoneOffset()*60000).toISOString().slice(0,10)
    form('Ответ по документам',`<p>${esc(p.title)} · ${esc(p.recipient)}. Отметьте только рассмотренные позиции. Записанные решения сохранятся за этими редакциями.</p>
      <label>Основание<input name="evidence" required maxlength="500" placeholder="Письмо или протокол"></label>
      ${!p.receipt?`<label>Срок получения<input name="receipt_due" type="date" value="${p.review.receipt_due||''}"></label>`:''}
      ${pending.length?`<div class="pack-fields"><label>Дата ответа<input name="answered_on" type="date" value="${today}" max="${today}"></label>
      <label>Срок ответа<input name="due" type="date" value="${p.review.due||''}"></label></div>`:''}
      ${pending.map(l=>`<div data-response><label>${esc(l.code)} · ${esc(l.name)} · № ${l.version}
        <select><option value="">Без ответа</option><option value="accepted">Принято</option><option value="returned">Возврат</option></select></label>
        <input hidden aria-label="Причина возврата" placeholder="Причина возврата" maxlength="500"></div>`).join('')}`,
      'Записать',values=>{
        const items=Array.from(dialog.querySelectorAll('[data-response]'),(row,i)=>({
          code:pending[i].code,version:pending[i].version,status:row.querySelector('select').value,reason:row.querySelector('input').value
        })).filter(item=>item.status)
        const due=values.due&&values.due!==p.review.due?values.due:null
        const receipt_due=values.receipt_due&&values.receipt_due!==p.review.receipt_due?values.receipt_due:null
        if(!items.length&&!due&&!receipt_due)throw Error('Выберите решение или измените срок')
        return post({source_id:source.id,action:'review',fields:{...values,package:p.id,revision:p.revision,
          expected_event:p.review.history.at(-1)?.id||0,due,receipt_due,items}})
      })
    for(const row of dialog.querySelectorAll('[data-response]')){
      const sel=row.querySelector('select'),reason=row.querySelector('input')
      sel.onchange=()=>{reason.required=sel.value==='returned';reason.hidden=!reason.required}
    }
  }
  function reissue(parent,draft){
    const latest=new Map()
    for(const v of versions)if(!latest.has(v.path))latest.set(v.path,v)
    const candidates=parent.lines.filter(returned)
    const extra=parent.lines.filter(l=>!returned(l))
    const row=l=>{
      const link=draft?.reissue.links.find(x=>x.before===l.code)
      const version=link?.replacement||latest.get(l.path)?.version
      const choices=[...latest.values()].filter(v=>v.version>l.version&&v.sha256!==l.sha256)
      return `<div data-line><label class="pack-confirm"><input type="checkbox" data-use ${!draft||link?'checked':''}>
        ${esc(l.code)} · ${esc(l.name)} · № ${l.version}</label><p>${esc(l.review.reason)}</p>
        <div class="pack-fields"><label>Обозначение<input data-code maxlength="120" value="${esc(link?.after||l.code)}"></label>
        <label>Исправленный файл<select data-version><option value="">Выберите редакцию</option>
        ${choices.map(v=>`<option value="${v.version}" ${version===v.version?'selected':''}>№ ${v.version} · ${esc(v.path)}</option>`).join('')}</select></label></div>
        <label class="pack-confirm" hidden><input type="checkbox" data-rename>Подтверждаю смену обозначения</label>
        ${choices.length?'':'<p>Сначала получите изменённый файл в разделе «Файлы».</p>'}</div>`
    }
    form('Повторная выдача',`<p>Комплект № ${parent.id} → ${esc(parent.recipient)} · Отметьте исправленные документы. Приёмка начнётся заново для каждой включённой позиции.</p>
      <label>Название<input name="title" maxlength="160" required value="${esc(draft?.title||parent.title)}"></label>
      <label>Основание<input name="basis" maxlength="500" required value="${esc(draft?.reissue.basis||'')}"></label>
      <label>Папка выдачи<input name="folder" value="${esc((draft||parent).folder)}"></label>
      ${candidates.map(row).join('')}
      ${extra.length?`<details><summary>Сопутствующие документы · ${extra.length}</summary>
        <p>Если исправляете только приложения, добавьте основной документ.</p>
        ${extra.map((l,i)=>`<label class="pack-confirm"><input type="checkbox" data-include="${i}" ${(draft?draft.lines.some(x=>x.code===l.code):!candidates.some(x=>x.kind==='main')&&l.kind==='main')?'checked':''}>
          ${types[l.kind]} · ${esc(l.code)} · ${esc(l.name)} ${l.version?'· № '+latest.get(l.path)?.version:''}</label>`).join('')}</details>`:''}`,
      'Сохранить опись',async({title,basis,folder})=>{
        const lines=[],links=[]
        dialog.querySelectorAll('[data-line]').forEach((r,i)=>{
          if(!r.querySelector('[data-use]').checked)return
          const l=candidates[i],code=r.querySelector('[data-code]').value.trim(),version=Number(r.querySelector('[data-version]').value)
          if(!code||!version)throw Error('Выберите исправленный файл и обозначение · '+l.code)
          lines.push({code,version,kind:l.kind,name:l.name})
          links.push({before:l.code,after:code,event:l.review.event,confirm:r.querySelector('[data-rename]').checked})
        })
        for(const el of dialog.querySelectorAll('[data-include]:checked')){
          const l=extra[+el.dataset.include]
          lines.push({code:l.code,name:l.name,kind:l.kind,version:l.version?latest.get(l.path)?.version:null})
        }
        if(!links.length)throw Error('Выберите возврат')
        if(!lines.some(l=>l.kind==='main'))throw Error('Добавьте основной документ из сопутствующих')
        return post({source_id:source.id,action:'manifest',fields:{title,recipient:parent.recipient,folder,lines,
          reissue:{package:parent.id,basis,links},...(draft?{package:draft.id,revision:draft.revision}:{})}})
      })
    dialog.querySelectorAll('[data-line]').forEach((r,i)=>{
      const code=r.querySelector('[data-code]'),check=r.querySelector('[data-rename]')
      code.oninput=()=>{check.checked=false;check.parentElement.hidden=code.value.trim()===candidates[i].code}
      code.oninput()
    })
  }
  function correct(p){
    const lines=p.lines.filter(l=>l.review?.event&&!l.successor)
    form('Исправить решение',`<p>Первоначальный ответ останется в истории.</p>
      <label>Решение<select name="index">${lines.map((l,i)=>`<option value="${i}">${esc(l.code)} · № ${l.version} · ${decisions[l.review.status]}</option>`).join('')}</select></label>
      <label>Новое решение<select name="status"><option value="accepted">Принято</option><option value="returned">Возврат</option></select></label>
      <label>Причина при возврате<input name="reason" maxlength="500"></label>
      <label>Что исправляем<input name="why" maxlength="500" required></label>
      <label>Документ-основание<input name="evidence" required maxlength="500"></label>
      <label>Дата исправления<input type="date" name="answered_on" required></label>`,'Записать исправление',values=>{
        const l=lines[+values.index]
        return post({action:'review',source_id:source.id,fields:{package:p.id,revision:p.revision,
          correction:{event:l.review.event,reason:values.why},evidence:values.evidence,answered_on:values.answered_on,
          expected_event:p.review.history.at(-1).id,items:[{code:l.code,version:l.version,status:values.status,reason:values.reason}]}})
      })
  }
  function verifyMail(p){
    const last=p.letters[0]
    const send=fields=>post({action:'outlook_check',source_id:source.id,fields:{package:p.id,expected:last.id,...fields}})
    form('Исходящие Outlook',`<p>${esc(p.recipient)} · исх. № ${esc(last.number)} · ${esc(last.archive)}</p>
      <label>Поиск по теме или адресату<input name="query" required maxlength="200" value="${esc(last.number)}"></label>
      <button type="button" data-search-mail>Найти письма с вложениями</button>
      <div data-mail-result></div><div data-proof></div>
      <p>Для регистрации нужны совпадение ZIP по SHA-256 и адресат в поле «Кому». Получение регистрируется отдельно.</p>`,
      'Подтвердить отправку',fields=>send({...fields,confirm:true}))
    const find=s=>dialog.querySelector(s),result=find('[data-mail-result]'),proof=find('[data-proof]')
    const submit=find('[type=submit]'),search=find('[data-search-mail]'),query=find('[name=query]'),output=find('output')
    submit.disabled=true
    let serial=0
    const reset=()=>{serial++;proof.replaceChildren();submit.disabled=true;output.textContent=''}
    query.oninput=()=>{reset();result.replaceChildren()}
    search.onclick=async()=>{
      reset();result.replaceChildren()
      const token=serial
      output.textContent='Поиск исходящих с даты письма…'
      try{
        const data=await send({query:query.value})
        if(serial!==token||!result.isConnected)return
        output.textContent=data.partial?'Поиск неполный. Уточните запрос или проверьте доступ к Outlook.':''
        if(!data.messages.length){result.textContent='Исходящих с вложениями не найдено.';return}
        result.innerHTML=`<label>Исходящее письмо<select required name="reference">${data.messages.map(m=>`<option value="${esc(m.reference)}">${esc(m.sent_at.slice(0,10)+' · '+m.subject+' · '+m.to)}</option>`).join('')}</select></label>
          <p data-address></p><label>Адресат как в поле «Кому»<input name="recipient" required maxlength="250" value="${esc(p.recipient)}"></label>
          <label>Основание смены имени или адреса<input name="basis" maxlength="500"></label>
          <button type="button" data-check-mail>Сверить вложения</button>`
        const pick=find('[name=reference]')
        const address=()=>{reset();find('[data-address]').textContent='Кому · '+data.messages[pick.selectedIndex].to}
        pick.onchange=address;address()
        find('[name=recipient]').oninput=reset
        find('[data-check-mail]').onclick=async()=>{
          reset()
          const version=serial
          output.textContent='Читаем вложения и проверяем контрольные суммы…'
          try{
            const check=await send(Object.fromEntries(new FormData(find('form'))))
            if(version!==serial||!result.isConnected)return
            output.textContent=''
            proof.innerHTML=`<div class="pack-origin"><b>${check.archive?'ZIP совпадает':'Точный ZIP не найден'} · ${check.recipient_match?'адресат совпадает':'проверьте адресата'}</b>
              <small>Отдельные файлы по описи · ${check.matched.length} из ${check.matched.length+check.missing.length}. Недоступно вложений · ${check.unavailable}</small>
              <details><summary>Вложения · ${check.files.length}</summary>${check.files.map(f=>`<p>${esc(f.name)} · ${esc(f.sha256||'Не прочитано')}</p>`).join('')}</details></div>`
            find('[name=basis]').required=check.mapping
            submit.disabled=!check.archive||!check.recipient_match
          }catch(e){if(version===serial)output.textContent=e.message}
        }
      }catch(e){if(serial===token)output.textContent=e.message}
    }
  }
  function findReply(p){
    const last=p.letters[0]
    const send=fields=>post({action:'reply',source_id:source.id,fields:{package:p.id,expected:last.id,...fields}})
    form('Подтверждение получения',`<p>${esc(p.recipient)} · исх. № ${esc(last.number)} от ${day(last.issued_on+'T12:00:00')}</p>
      <div data-answers>Ищем прямые ответы в Outlook…</div>
      <section data-check-reply hidden>
        <pre style="max-height:210px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;font:inherit"></pre>
        <p>Сверьте содержание и полномочия отправителя. Укажите реквизиты поступления комплекта у получателя.</p>
        <div class="pack-fields"><label>Дата получения<input name="received_on" type="date" min="${last.dispatch.sent_on}" required></label>
        <label>Входящий номер<input name="incoming" maxlength="120" required></label></div>
        <label>Основание<input name="evidence" required maxlength="500" placeholder="Реквизиты подтверждения"></label>
        <label><input type="checkbox" required> Ответ подтверждает получение этого комплекта</label>
      </section>`,'Записать получение',fields=>send({...fields,confirm:true}))
    const box=dialog.querySelector('[data-answers]'),panel=dialog.querySelector('[data-check-reply]')
    const submit=dialog.querySelector('[type=submit]'),output=dialog.querySelector('output')
    submit.disabled=true
    send({monitor:true}).then(result=>{
      if(!box.isConnected)return
      box.innerHTML=`<p>Адресат · ${esc(result.address)} · проверка записана</p>${delivery(result)}
        ${result.messages.length?`<label>Прямой ответ<select name="reference" required><option value="">Выберите письмо</option>
        ${result.messages.map(m=>`<option value="${esc(m.reference)}" ${m.verified?'':'disabled'}>${esc(m.received_at.slice(0,10)+' · '+m.sender_address+' · '+m.subject+(m.verified?'':' · другой адрес'))}</option>`).join('')}</select></label>`:'<p>Прямых ответов не найдено. Можно зарегистрировать квитанцию вручную.</p>'}`
      const pick=box.querySelector('select')
      if(!pick)return
      let seq=0
      pick.onchange=async()=>{
        const n=++seq
        panel.hidden=true;submit.disabled=true;output.textContent=''
        for(const node of panel.querySelectorAll('input')){node.value='';node.checked=false}
        if(!pick.value)return
        output.textContent='Читаем ответ…'
        try{
          const item=await send({reference:pick.value})
          if(seq!==n||!box.isConnected)return
          panel.querySelector('pre').textContent=(item.body||'Текст не извлечён')+(item.truncated?' …\nПоказано начало. Откройте полный текст в Outlook.':'')
          panel.querySelector('[name=received_on]').max=item.received_at.slice(0,10)
          panel.hidden=false;submit.disabled=false;output.textContent=''
        }catch(e){if(n===seq)output.textContent=e.message}
      }
    }).catch(e=>{if(box.isConnected)box.textContent=e.message})
  }
  function command(action,id){
    const p=list.find(p=>p.id===id)
    if(action==='recipients'){
      const {id:batch,audit}=p.batch
      const people=state.people||[]
      return form('Сверка получателей',`<p>Назначьте запись из реестра каждому адресату. При несовпадении имени проверьте полномочия и укажите основание. Имена в описях сохранятся.</p>
        ${!people.length?'<p>Сначала заполните реестр участников.</p>':''}
        ${audit.items.map((r,i)=>`<label>${esc(r.name)}${r.saved?' · ранее '+esc(r.saved.name):''}
        <select required name="row${i}"><option value="">Выберите участника</option>${people.map(v=>`<option value="${esc(v.id)}" ${r.current?.id===v.id?'selected':''}>${esc([v.name,v.role,v.organization,v.process].filter(Boolean).join(' · '))}</option>`).join('')}</select></label>`).join('')}
        <label>Основание<input name="reason" required maxlength="500"></label>`,people.length?'Утвердить список':'',
        values=>post({action:'recipients',source_id:source.id,fields:{batch,stamp:audit.stamp,expected:audit.expected,
          bindings:Object.fromEntries(audit.items.map((r,i)=>[r.name,values['row'+i]])),reason:values.reason}}))
    }
    if(action.startsWith('base-'))return cfg.command(p,action)
    if(action==='outlook')return verifyMail(p)
    if(action==='reply')return findReply(p)
    if(['letter','dispatch','retry'].includes(action)){
      const last=p.letters?.[0]
      const failure=action==='retry'?last.failure:null
      const send=({retry_reason,...values})=>post({action:'letter',source_id:source.id,fields:{
        package:p.id,revision:p.revision,expected:last?.id||0,...values,retry:failure?{check:failure.check,index:failure.index,reason:retry_reason}:undefined}})
      const now=new Date(),today=new Date(+now-now.getTimezoneOffset()*60000).toISOString().slice(0,10)
      if(action==='dispatch')return form('Подтверждение отправки',`<p>${esc(p.recipient)} · № ${esc(last.number)}</p>
        <label>Дата отправки<input type="date" name="sent_on" required max="${today}" min="${last.issued_on}"></label>
        <label>Основание<input name="evidence" required maxlength="500" placeholder="Реестр отправки, квитанция"></label>`,'Записать отправку',send)
      const old=p.copies.filter(c=>c.recipient===p.recipient&&!c.recall)
      return form(failure?'Повторная доставка':'Сопроводительное письмо',`<p>${esc(p.recipient)} · ${esc(p.title)} · файлов ${p.files}</p>
        ${failure?`<p>Исх. № ${esc(last.number)} · ${esc(failure.previous_address)} · ${esc(failure.code)} · ${failure.kind==='delayed'?'Задержка':'Недоставка'}</p>
          <label>Основание повтора<input name="retry_reason" maxlength="500" required></label>`:''}
        ${old.length?`<p>К аннулированию после получения · ${old.map(c=>esc(c.code)+' (№ '+c.previous+')').join(', ')}</p>`:''}
        <label>Отправитель<input name="sender" required maxlength="250" value="${esc(last?.sender||'')}"></label>
        <div class="pack-fields"><label>Исходящий №<input name="number" required maxlength="100"></label>
        <label>Дата<input type="date" name="issued_on" required value="${today}" max="${today}"></label></div>
        <label>Текст и сведения об изменениях<textarea style="width:100%;font:inherit" rows="5" name="message" required maxlength="3000">${esc(last?.message||'Направляем '+p.title+'. Просим подтвердить получение.')}</textarea></label>
        <label>Должность и имя подписанта<input name="signer" required maxlength="250" value="${esc(last?.signer||'')}"></label>
        <p>Проверьте согласованный текст. Опись и перечень прежних копий будут приложены автоматически. Письмо останется в журнале без отправки.</p>`,'Зарегистрировать письмо',send)
    }
    if(action==='full')return edit(p,true,true)
    if(action.startsWith('copy-')){
      const c=p.copies[Number(action.slice(5))]
      const kind=c.notice?'recall':'notice'
      return form(c.notice?'Подтвердить отзыв':'Учесть уведомление',`<p>${esc(c.recipient)} · № ${c.previous} · ${esc(c.code)} · ${c.whole?'Выпуск':'Редакция'} № ${c.version}</p>
        <p>Укажите подтверждающий документ. Запись останется в журнале проекта. Письма не отправляются, файлы сохраняются.</p>
        <label>Дата события<input type="date" name="occurred_on" required></label>
        <label>Письмо или акт<input name="evidence" required maxlength="500"></label>`,
        'Внести в журнал',values=>post({action:'copy_event',source_id:source.id,
          fields:{current:p.id,previous:c.previous,code:c.code,kind,...values}}))
    }
    if(action==='reissue')return reissue(p)
    if(action==='edit'&&p.reissue)return reissue(list.find(x=>x.id===p.reissue.package),p)
    if(action==='correct')return correct(p)
    if(action==='review')return review(p)
    if(['edit','copy','create'].includes(action))return edit(p,action==='copy')
    if(action==='publish'||action==='verify')return advance(action,issue(p))
    const seal=action==='seal'
    const refs=seal?p.lines.filter(l=>l.kind==='reference'):[]
    const replaced=new Set(versions.map(v=>v.previous))
    form(seal?'Собрать комплект':'Подтвердить получение',`<p>${esc(p.title)} · ${esc(p.recipient)}</p>
      ${seal?`${state.plans?.length?`<label>План жизненного цикла<select name="plan_id"><option value="">Без привязки к плану</option>
        ${state.plans.map(t=>`<option value="${esc(t.plan_id)}" ${p.delta?.plan===t.plan_id?'selected':''}>${esc(t.name)} · № ${t.revision}</option>`).join('')}</select></label>`:''}
        ${refs.map((l,i)=>`<label>Ссылка · ${esc(l.code)} · ${esc(l.name)}<select name="pin_${i}"><option value="">Без редакции · пробел в составе</option>
          ${versions.filter(v=>!replaced.has(v.version)).map(v=>`<option value="${v.version}">№ ${v.version} · ${esc(v.path)}</option>`).join('')}</select></label>`).join('')}
        ${refs.length?'<p>Ссылочные файлы сохранятся в зависимостях. В ZIP войдут только их обозначения и названия.</p>':''}
        <p>Состав будет зафиксирован. В архив войдут файлы и опись. Запись на сервер выполняется отдельно.</p><label>Основание<input name="reason" required maxlength="500"></label>`:
      `<p>Зарегистрируйте подтверждение от получателя. Оно не означает согласования документов.</p><label>Дата получения<input name="received_on" type="date" required></label><label>Входящий номер<input name="incoming" maxlength="120" ${p.letters?.[0]?.dispatch?.outlook?'required':''}></label><label>Письмо или расписка<input name="evidence" required maxlength="500"></label>`}`,
      seal?'Собрать ZIP':'Записать подтверждение',values=>{
        if(seal){
          values.references=Object.fromEntries(refs.map((l,i)=>[l.code,Number(values['pin_'+i])]).filter(([,v])=>v))
          refs.forEach((_,i)=>delete values['pin_'+i])
          values.plan_revision=state.plans?.find(t=>t.plan_id===values.plan_id)?.revision
        }
        return post({action,source_id:source.id,fields:{package:p.id,revision:p.revision,...values}})
      })
  }
  return {html,command,mount:(host,get)=>mountMap(host,list,get,esc,project,source.id,focus,q)}
}
