'use strict'
const $=s=>document.querySelector(s)
const root=$('#content'), modal=$('#dialog')
const token=location.hash.slice(1)||sessionStorage.getItem('wf')
if(location.hash&&location.hash!=='#content'){sessionStorage.setItem('wf',token); history.replaceState(null,'','/')}
const clean=v=>String(v??'').replace(/[<>'"&]/g,c=>({'<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;','&':'&amp;'}[c]))
const count=v=>Number(v||0).toLocaleString('zh-CN')
const fmt=v=>v?v.slice(0,16).replace('T',' '):'尚无记录'
const paths={home:'M3 10l9-7 9 7v11h-7v-8h-4v8H3z',ask:'M3 5q0-2 2-2h14q2 0 2 2v10q0 2-2 2H9l-6 4z M7 8h10M7 12h6',tasks:'M9 4h12M9 12h12M9 20h12M2 3l2 2 3-4M2 11l2 2 3-4M2 19l2 2 3-4',topics:'M12 6Q7 3 2 5v15q5-2 10 1 5-3 10-1V5q-5-2-10 1v15',lookup:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',system:'M3 6h18M3 12h18M3 18h18M8 4v4m8 2v4m-6 2v4',docs:'M4 3h11l5 5v13H4zM14 3v6h6M8 13h8M8 17h5',terms:'M3 5h8v8H3zM14 12h7v8h-7zM11 9h6v3M7 13v4h7',arrow:'M5 12h14m-6-6 6 6-6 6',pin:'M10 13a4 4 0 0 0 6 0l4-4a4 4 0 0 0-6-6l-2 2M14 11a4 4 0 0 0-6 0l-4 4a4 4 0 0 0 6 6l2-2'}
const icon=k=>`<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[k]||paths.arrow}"/></svg>`
const btn=(label,act,value='',cls='text')=>`<button type="button" class="${cls}" data-do="${act}" data-value="${clean(value)}">${clean(label)}</button>`
const go=(label,k,cl='text')=>`<button class="${cl}" data-go="${k}">${clean(label)}</button>`
const tag=(v,warn=false)=>`<span class="tag${warn?' amber':''}">${clean(v)}</span>`
const empty=msg=>`<div class="empty">${clean(msg)}</div>`
const card=(title,body,link='',ico='')=>`<section class="card"><div class="cardtop"><h2>${ico?icon(ico):''}${clean(title)}</h2>${link}</div>${body}</section>`
const head=(title,sub='',right='')=>`<div class="head"><div><h1>${clean(title)}</h1>${sub?`<p class="muted sub">${clean(sub)}</p>`:''}</div>${right}</div>`
const signal=(ok,label)=>`<i class="led ${ok?'good':''}"></i>${clean(label)}`
let H, page='home', state={}, stack=[], epoch=0, busy=false, timer=0, notifyTimer
async function call(action,data={}){
 const r=await fetch('/api',{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json','X-WikiFruit':token||''},body:JSON.stringify({...data,action})})
 const v=await r.json()
 if(!v.ok)throw Error(v.error||'本页访问凭据已失效，请从本机重新打开管理台。')
 return v.data
}
function say(text,ms=5200){clearTimeout(notifyTimer);$('#toast').textContent=text;$('#toast').hidden=false;if(ms)notifyTimer=setTimeout(()=>$('#toast').hidden=true,ms)}
const getName=k=>H.availableKinds[k]||({meeting:'会议听记'})[k]||k
const nav=[['home','今日概览'],['ask','问 Javis'],['tasks','事项跟进'],['topics','工作专题'],['lookup','全文检索'],['docs','来源目录'],['terms','术语与别名'],['system','运行管理']]
function drawRail(){
 const parent=({topic:'topics',context:'docs',prep:'ask'})[page]||page
 const left=$('#nav').scrollLeft
 $('#nav').innerHTML=nav.map(([k,v])=>`${k==='topics'?'<div class="navpart">个人知识库</div>':k==='system'?'<div class="navpart">维护</div>':''}<button data-go="${k}" ${parent===k?'aria-current="page"':''}>${icon(k)}${v}</button>`).join('')
 $('#nav').scrollLeft=left
 $('#crumb').textContent=nav.find(([k])=>k===parent)?.[1]||'Javis'
 $('#build').textContent='本机 · '+H.version.slice(0,8)
 $('#live').innerHTML=signal(true,'仅本机运行')
}
function askBar(q=''){
 return `<form class="ask" data-form="ask">${icon('lookup')}<input aria-label="向 Javis 提问" name="q" value="${clean(q)}" type="search" maxlength="300" required placeholder="问一个项目、决定或上次没谈完的事"><button class="dark">提问 ↗</button></form>`
}
function jumpRef(r,label=''){return `<button class="refrow" data-do="ref" data-value="${clean(r)}">${icon('pin')}<span>${clean(label||r)}</span></button>`}
function refs(links){
 return links.map(r=>jumpRef(r.ref,`${r.day} · ${r.title} · ${getName(r.kind)} ${r.time==='—'?'':r.time}`)).join('')
}
function chapter(s){return `<section class="chapter"><h2>${clean(s.title)}</h2><p>${clean(s.text)}</p>${refs(s.links||s.refs)}</section>`}
function compactTopic(t){return `<div class="listrow"><div class="meta">${t.updated} · ${t.sections||''} 节</div>${btn(t.title,'topic',t.id,'rowlink')}<p class="sub">${clean(t.summary)}</p></div>`}
function task(t,short=false){
 return `<div class="listrow"><div class="meta">${tag(({review:'待核对',open:'已确认',done:'已完成',cancelled:'已取消'})[t.state],t.state==='review')}${clean(t.due||'')}${t.state==='open'&&t.due&&t.due<=H.todays?tag('已到期',true):''}</div>${btn(t.title,'task',t.id,'rowlink')}${short?'':`<p class="sub">${clean(t.note)}</p>${t.reason?`<p class="sub">处理依据 · ${clean(t.reason)}</p>`:''}<div class="copy">${(t.refs||[]).map((r,i)=>btn('证据 '+(i+1),'ref',r,'pill')).join('')}${btn('变更记录','tasklog',t.id,'text')}</div>`}</div>`
}
const later=()=>H.tasks.filter(t=>['open','review'].includes(t.state))
function docRow(d){
 const type=d.note?getName(d.origin):d.asr?'转写 '+count(d.asr)+' 段':d.summary?'仅摘要':'无正文'
 return `<div class="listrow"><div class="meta">${clean(d.day)} ${tag(type,!d.note&&!d.asr)}${d.unread?tag('未阅'):''}</div>${btn(d.title,'ref',d.id,'rowlink')}${d.reason?`<small>${clean(d.reason)}</small>`:''}</div>`
}
function hero(){
 const date=new Date(H.todays+'T12:00:00+08:00').toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai',month:'long',day:'numeric',weekday:'long'})
 const names=H.terms.slice(0,4)
 return `<section class="hero"><svg class="orchard" viewBox="0 0 300 190" aria-hidden="true">
 <path d="M83 165Q158 52 329 33M160 91Q191 86 244 104M204 66Q222 44 229 9" stroke="#6a9152" stroke-width="2" fill="none"/>
 <path d="M110 133Q33 121 43 55Q115 58 110 133" fill="#a5bf74"/><path d="M161 89Q104 74 126 18Q183 32 161 89" fill="#648861"/>
 <path d="M214 59Q260 0 298 36Q269 81 214 59" fill="#385f48"/><path d="M244 103Q274 62 312 94Q284 122 244 103" fill="#8aa764"/>
 <path d="M110 133L66 78M161 89L138 39M214 59L278 38" stroke="#ecf0c9" stroke-width="1.2" fill="none"/>
 <g transform="rotate(-24 210 127)"><ellipse cx="210" cy="127" rx="56" ry="47" fill="#46684c"/><ellipse cx="210" cy="127" rx="51" ry="42" fill="#b4d373"/><ellipse cx="210" cy="127" rx="32" ry="27" stroke="#355b3e" stroke-width="12" fill="none" stroke-dasharray="2 8" pathLength="180"/><ellipse cx="210" cy="127" rx="19" ry="14" fill="#f3f3bc"/></g></svg>
 <div class="eyebrow">JAVIS &nbsp; / &nbsp; ${clean(date)}</div><h1>今天，接着上次聊。</h1><p>上次怎么定的，后来有什么变化，都能沿引文查回去。</p>${askBar()}<div class="ideas">${btn('最近关注什么','ask','最近关注什么')}${btn('哪些事情还没定','ask','上次有哪些事没定')}${names[0]?btn(names[0].name+' 的进展','ask',names[0].name):''}</div></section>`
}
function renderHome(){
 const todo=later()
 return hero()+`<div class="cols"><div class="stack">${card('最近更新的专题',H.topics.slice(0,3).map(compactTopic).join('')||empty('用带出处的摘记建立第一个专题。'),go('全部 '+H.topics.length+' 篇 →','topics'),'topics')}${card('新近听记',H.recent.slice(0,4).map(docRow).join('')||empty('暂无听记'),go('来源目录 →','docs'),'docs')}</div>
 <div class="stack">${card('近期关注',H.focus.map(x=>`<p class="now">${clean(x)}</p>`).join('')||empty('暂无关注事项。'))}
 ${card('需要判断',todo.slice(0,4).map(t=>task(t,true)).join('')||empty('没有待跟进事项。'),go('查看全部 →','tasks'),'tasks')}
 ${card('本机资料',`<p class="muted">会议正文截至 ${H.last||'暂无'}，${count(H.counts.asr)} 场有转写。${count(H.citations)} 处专题引文可回查。</p>`,go('管理 →','system'))}</div></div>`
}
function resultRows(hits){
 return hits.map(h=>`<div class="listrow"><div class="meta">${clean(h.day)} ${tag(h.note?getName(h.origin):h.asr?'有转写':h.summary?'仅摘要':'仅目录')}</div>${btn(h.title,'ref',h.id,'rowlink')}
 ${h.passages.map(p=>`<div class="quote"><div class="meta">${clean(getName(p.kind))} ${clean(p.speaker)} ${p.time==='—'?'':clean(p.time)}</div>${clean(p.text)}<div>${btn('查看前后文 →','ref',p.ref)}</div></div>`).join('')}${h.title_only?'<small>只命中标题。</small>':''}</div>`).join('')
}
async function answer(p){
 const q=state.q||''
 const lead=head(p==='prep'?'会前准备':'问 Javis','优先查阅已整理的专题，再核对原文。这里使用本机检索和编辑过的判断。')+askBar(q)
 if(!q)return lead+`<div class="gap">${card('从最近的讨论开始',H.topics.slice(0,7).map(t=>`<div class="listrow">${btn(t.title,'ask',t.title,'rowlink')}</div>`).join(''))}</div>`
 const r=await call(p,{q}),t=r.topics[0]
 const summary=[q,...r.focus,...r.topics.slice(0,1).flatMap(t=>[t.title,t.summary]),...r.sections.map(x=>x.day+' · '+x.text+'\n'+x.refs.map(y=>y.ref).join(' ')),...r.tasks.map(t=>t.title+' · '+t.note),'会议截至 '+r.through+'  · 版本 '+r.version].join('\n\n')
 const top=t?`<div class="meta">${tag('专题判断')} ${t.updated}</div>${btn(t.title,'topic',t.id,'rowlink')}<p class="lead">${clean(t.summary)}</p>`:''
 return lead+`<div class="stack gap">${card(r.label,top+r.focus.map(x=>`<p class="now">${clean(x)}</p>`).join('')+r.sections.map(chapter).join('')+(!t&&!r.focus.length&&!r.tasks.length?empty(r.sources.length?'没有足够匹配的专题，以下为相关材料。':'未找到直接依据，请试用更短的关键词。'):'')+(r.newer?.length?`<div class="gap">${tag('较新线索，尚未纳入上述判断',true)}${resultRows(r.newer)}</div>`:'')+(r.tasks.length?`<h3 class="gap">未决问题与已确认事项</h3>${r.tasks.map(x=>task(x)).join('')}`:'')+`<div class="tags gap">${r.topics.slice(1).map(t=>btn(t.title,'topic',t.id,'pill')).join('')}</div>`,btn('复制交接稿','copy',summary,'lite'))}
 ${r.sources.length?card('原文线索',`<p class="small">按「${clean(r.query)}」找到 ${r.matched} 份，以下为选摘。</p>`+resultRows(r.sources),btn('继续检索','lookup',r.query)):''}</div>`
}
function option(v,label,current){return `<option value="${clean(v)}" ${v===current?'selected':''}>${clean(label)}</option>`}
function searchBar(mode,placeholder){
 const source=['docs','lookup'].includes(mode)
 return `<form class="filters" data-form="${mode}"><input type="search" name="q" aria-label="${clean(placeholder)}" value="${clean(state.q)}" placeholder="${clean(placeholder)}" maxlength="300">${source?`<select name="kind" aria-label="来源类别">${['','meeting','asr','summary','note','chat'].map(k=>option(k,k?getName(k):'全部来源',state.kind)).join('')}</select><input type="date" name="since" aria-label="起始日期" value="${clean(state.since)}"><input type="date" name="until" aria-label="结束日期" value="${clean(state.until)}">`:''}<button class="dark">查找</button>
 ${mode==='lookup'?'<div class="row">'+[['literal','不扩展别名'],['time','最新在前'],['title','只匹配标题']].map(([k,v])=>`<label><input type="checkbox" name="${k}" ${state[k]?'checked':''}> ${v}</label>`).join('')+'</div>':''}</form>`
}
function pages(total,n,shown){
 const pos=state.offset||0
 return `<div class="row gap">${pos?btn('← 上一页','offset',Math.max(pos-n,0),'lite'):''}<small>${shown?`${pos+1}–${pos+shown}`:'0'}${Number.isFinite(total)?' / '+total:''}</small>${(Number.isFinite(total)?total>pos+shown:shown===n)?btn('下一页 →','offset',pos+n,'lite'):''}</div>`
}
async function library(){
 const d=await call('documents',state)
 return head('来源目录',`按会议日期、文件修改日或摘记日期排列 · ${H.unread} 份新增或变更待阅`)+searchBar('docs','按标题筛选')+
 `<div class="tabs">${[['','全部'],['unread','待阅'],['missing','缺少摘要或转写'],['noasr','缺转写']].map(([k,v])=>btn(v,'filter',k,'pill '+((state.filter||'')===k?'on':''))).join('')}</div>`+
 card('共 '+d.total+' 份',d.items.map(docRow).join('')||empty('当前条件下没有资料。'))+pages(d.total,28,d.items.length)
}
async function lookup(){
 const q=state.q
 const top=head('全文检索','多个关键词用空格隔开，可跨段命中同一份资料。')+searchBar('lookup','输入关键词或原句')
 if(!q)return top+card('常用名称',`<div class="tags">${H.terms.map(t=>btn(t.name,'lookup',t.name,'pill')).join('')||'暂无术语'}</div>`)
 const r=await call('lookup',state)
 return top+`<section class="stack">${r.topics?.length?card('相关专题',r.topics.map(([k,v])=>`<div class="listrow">${btn(v,'topic',k,'rowlink')}</div>`).join('')):''}${card(`命中 ${count(r.matched)} 份资料`,`<p class="small">显示 ${r.hits.length} 份。检索用词包括 ${clean(r.terms.map(g=>g.join(' / ')).join('、'))}。</p>`+(resultRows(r.hits)||empty('没有找到符合条件的正文。')))}</section>`
}
function topics(){
 const q=state.q||''
 const rows=H.topics.filter(t=>(t.title+' '+t.summary+' '+t.id).toLowerCase().includes(q.toLowerCase())&&(!state.term||t.terms.includes(state.term)))
 return head('工作专题',`${H.topics.length} 篇 · ${count(H.citations)} 处引用。保留旧判断、后续变化和核对依据。`,btn('＋ 新建专题','revise','','lite'))+searchBar('topics','标题、摘要或专题编号')+
 `<div class="tabs">${btn('全部','term','','pill '+(!state.term?'on':''))}${H.terms.filter(t=>H.topics.some(x=>x.terms.includes(t.id))).map(t=>btn(t.name,'term',t.id,'pill '+(state.term===t.id?'on':''))).join('')}</div><div class="grid">${rows.map(t=>`<section class="card"><div class="meta">${t.updated} · ${t.sections} 节</div>${btn(t.title,'topic',t.id,'rowlink')}<p class="muted">${clean(t.summary)}</p><div class="tags">${t.terms.slice(0,4).map(k=>tag(H.terms.find(t=>t.id===k)?.name||k)).join('')}</div></section>`).join('')||empty('没有符合条件的专题。')}</div>`
}
async function topic(){
 const t=await call('topic',state)
 return `<article class="article"><div class="row back">${btn('← 返回','back')}<div class="right actions">${btn('补充新证据','revise',t.id,'lite')}${btn('复制摘要','copy',t.title+'\n'+t.summary+'\n'+t.updated+' · '+H.version,'pale')}</div></div>
 <section class="card"><div class="eyebrow">工作专题 &nbsp; / &nbsp; ${t.updated}</div><h1>${clean(t.title)}</h1><p class="lead">${clean(t.summary)}</p>${t.sections.map(chapter).join('')}</section></article>`
}
async function context(){
 const d=await call('context',state)
 const anchored=state.id.includes('.')
 return `<article class="article"><div class="row back">${btn('← 返回','back')}${btn('复制编号','copy',state.id,'lite right')}${btn('标为已阅','mark',d.id,'pale')}</div><section class="card"><div class="eyebrow">${clean(d.day)} &nbsp; / &nbsp; ${clean(d.id)}</div><h1>${clean(d.title)}</h1>
 <div class="tags gap">${Object.entries(d.kinds).map(([k,n])=>btn(`${getName(k)} ${count(n)}`,'kind',k,'pill '+((d.kind||d.parts[0]?.kind)===k?'on':''))).join('')}</div>
 ${d.issues.map(x=>`<p class="muted sub">${clean(x)}</p>`).join('')}<div class="gap">${d.parts.map(p=>`<div class="listrow ${p.ref===state.id?'hit':''}"><div class="meta">${clean(getName(p.kind))} ${clean(p.speaker)} ${p.time==='—'?'':p.time} ${btn('复制引文号','copy',p.ref,'text right')}</div><p class="body">${clean(p.text)}</p><small class="mono">${clean(p.ref)} · ${clean(p.loc)}</small></div>`).join('')||empty('当前记录没有可用正文。')}</div>
 ${anchored?btn('回到本条完整记录','ref',d.id,'lite more'):pages(d.kind?d.kinds[d.kind]:Object.values(d.kinds).reduce((s,v)=>s+v,0),36,d.parts.length)}</section></article>`
}
function tasks(){
 const active=later()
 return head('事项跟进','从会议里推断的事项先待核对。只有本人确认后才会按到期日提示。',btn('＋ 新建事项','task','','lite'))+
 `<div class="cols"><div class="stack">${card('已确认',active.filter(t=>t.state==='open').map(t=>task(t)).join('')||empty('还没有明确交办的事项。'))}${card('待核对',active.filter(t=>t.state==='review').map(t=>task(t)).join('')||empty('暂无待核对事项。'))}</div>${card('已处理',H.tasks.filter(t=>!active.includes(t)).map(t=>task(t)).join('')||empty('完成或取消后，将在这里保留处理依据。'))}</div>`
}
function glossary(){
 const q=(state.q||'').toLowerCase()
 return head('术语与别名','检索变体可以帮助找资料，不能单独证明是同一个对象。')+searchBar('terms','输入名称、别名或旧称')+
 `<div class="grid">${H.terms.filter(t=>[t.id,t.name,t.note,...t.aliases,...t.hidden].join(' ').toLowerCase().includes(q)).map(t=>`<section class="card">${btn(t.name,'lookup',t.name,'rowlink')}<p class="muted">${clean(t.note)}</p><div class="tags">${t.aliases.map(v=>tag(v)).join('')}${t.hidden.map(v=>tag(v,true)).join('')}</div>${H.topics.some(x=>x.terms.includes(t.id))?btn('查看相关专题 →','term',t.id,'text more'):''}</section>`).join('')||empty('尚无匹配的术语。')}</div>`
}
function statusRow(label,v,detail='',warn=false){
 return `<div class="status"><div><strong>${clean(label)}</strong>${detail?`<div class="small">${clean(detail)}</div>`:''}</div>${tag(v,warn)}</div>`
}
const ops={sync:'重建索引',refresh:'增量同步',verify:'校验资料',note:'保存摘记',mark:'标记已阅',task:'处理事项',revise:'更新专题'}
async function system(){
 const c=H.counts,z=H.coverage
 const v=await call('versions')
 return head('运行管理','数据留在本机，服务仅供回环地址访问。',btn('刷新状态','reload','','lite'))+
 `<div class="cols"><div class="stack">${card('本机资料',statusRow('会议记录',count(c.total),`${count(c.asr)} 场有转写 · ${count(c.summary_only)} 场仅摘要 · ${count(c.empty)} 场无正文`)+
 statusRow('专题引文',count(H.citations),`${count(H.topics.length)} 篇 · ${count(H.terms.length)} 个词条`)+
 statusRow('手记与对话摘记',count(c.notes))+
 statusRow('在线听记',H.online?'已启用':'关闭',z.minutes.online_checked?'上次检查 '+fmt(z.minutes.online_checked):'尚未检查')+
 `<details><summary>查看 ${count(H.gaps.length)} 场资料缺口</summary>${H.gaps.map(docRow).join('')||empty('未发现缺口。')}</details>`)}</div>
 <div class="stack">${card('维护',`<p class="mono">${clean(H.version)}</p><p class="small">当前索引 · ${fmt(H.built)}</p>
 <div class="tags gap">${H.online?btn('增量同步','run','refresh','dark'):''}${btn('重建索引','run','sync','lite')}${btn('校验资料','run','verify','lite')}</div>
 <p class="muted sub">${H.online?'增量同步会访问已授权的数据源。':''}重建只读取本机的听记与手记。校验检查专题引文和索引是否一致。</p><p id="progress" role="status" class="small gap">${busy?'后台操作进行中…':H.verification?.version===H.version?'校验通过 · '+fmt(H.verification.checked)+' · '+count(H.verification.verified)+' 条原段':'当前版本尚无校验记录'}</p>`)}
 ${card('版本记录',v.map(r=>`<div class="listrow"><div class="mono">${clean(r.version)}</div><p>${fmt(r.built)} · ${r.topics} 篇 · ${count(r.citations)} 处引用</p></div>`).join('')||empty('暂无版本记录。'))}
 ${card('结束本次访问','<p class="muted">关闭服务后仍可在本机打开离线阅读页。</p>',btn('关闭服务','exit','','lite'))}</div></div>`
}
function label(k,text,v='',max=150,rows=0,required=false,type='text'){
 const attr=`name="${k}" maxlength="${max}" ${required?'required':''}`
 return `<label>${clean(text)}${rows?`<textarea ${attr} rows="${rows}">${clean(v)}</textarea>`:`<input type="${type}" ${attr} value="${clean(v)}">`}</label>`
}
function show(title,body,action='',save='保存'){
 modal.innerHTML=`<h2 class="back" id="dialogTitle">${clean(title)}</h2><form data-form="${action}" data-version="${clean(H.version)}">${body}
 <div class="actions">${btn(action?'取消':'关闭','close','','lite')}${action?`<button class="dark">${clean(save)}</button>`:''}</div><p class="error" role="alert"></p></form>`
 modal.showModal()
}
function editor(mode,id=''){
 const hide=(k,v)=>`<input name="${k}" value="${clean(v)}" type="hidden">`
 if(mode==='note')return show('记一笔',label('title','标题','',100,0,true)+label('day','记录日期',H.todays,10,0,true,'date')+label('text','原意与出处','',12000,7,true),mode)
 if(mode==='task'){
  const t=H.tasks.find(x=>x.id===id)||{}
  if(['done','cancelled'].includes(t.state))return log(id)
  show(id?'处理事项':'新建事项',hide('id',id)+hide('expect',t.event)+`<label>当前判断<select name="state">${[['review','待核对'],['open','确认由我负责'],...(id?[['done','已完成'],['cancelled','已取消']]:[])].map(([k,v])=>option(k,v,t.state)).join('')}</select></label>`+
   label('title','标题',t.title,180,0,true)+label('text','补充说明',t.note,1200,3)+label('day','到期日（可选）',t.due,10,0,false,'date')+label('reason','变更依据，关闭事项时必填','',300,2),mode)
  const update=()=>{const f=$('#dialog form').elements,close=['done','cancelled'].includes(f.state.value)
   for(const k of ['title','text','day'])f[k].closest('label').hidden=f[k].disabled=close||k==='day'&&f.state.value!=='open'
   f.reason.required=close}
  $('#dialog select').onchange=update;update();return
 }
 const t=H.topics.find(x=>x.id===id)||{}
 show(id?'补充新证据':'新建专题',(id?hide('id',id):label('id','专题编号（小写英文、数字或连字符）','',60,0,true))+label('title','专题名称',t.title,150,0,true)+label('summary','当前判断',t.summary,600,2,true)+label('heading','新增小节标题','',150,0,true)+label('text','新证据带来了什么变化','',5000,5,true)+label('refs','引文编号（从原段复制，多个用空格分隔）','',1200,2,true),mode)
}
async function log(id){
 const rows=await call('task-history',{id})
 show('事项变更记录',rows.reverse().map(r=>`<div class="listrow">${tag(({review:'待核对',open:'本人负责',done:'已完成',cancelled:'已取消'})[r.state])} ${fmt(r.recorded)}<h3>${clean(r.title)}</h3><p>${clean(r.reason||r.note)}</p><small>${clean(r.due||'')} ${clean(r.event)}</small></div>`).join('')||empty('暂无记录。'))
}
async function display(y=0,focus=false){
 const e=++epoch
 drawRail()
 const wait=setTimeout(()=>{if(epoch===e)root.innerHTML='<div class="loading">正在查阅资料…</div>'},320)
 try{
  const fn=({home:renderHome,ask:answer,prep:answer,tasks,topics,topic,terms:glossary,lookup,docs:library,context,system})[page]
  const html=await fn(page)
  if(e!==epoch)return
  root.innerHTML=html
  root.focus({preventScroll:true})
  if(focus)$('#content input[type=search]')?.focus()
  window.scrollTo(0,y)
  if(!y&&$('.hit'))$('.hit').scrollIntoView({block:'center'})
 }catch(ex){
  if(e===epoch)root.innerHTML=card('暂时无法打开',`<p class="error">${clean(ex.message)}</p>${btn('返回','back','','lite')}`)
 }finally{clearTimeout(wait)}
}
function navTo(next,arg={},push=true,focus=false){
 if(push)stack=[...stack.slice(-29),[page,state,window.scrollY]]
 page=next;state=arg;return display(0,focus)
}
function back(){let y;[page,state,y]=stack.pop()||['home',{},0];return display(y)}
async function reload(){H=await call('home');await display(window.scrollY)}
async function pollJob(job,expected=job.id){
 const end=job.state!=='running'
 busy=!end
 let msg=(ops[job.action]||'操作')+({running:'进行中，请稍候…',failed:'未成功。'+(job.error||''),partial:'部分完成，请检查数据源。',done:'已完成。'})[job.state]
 if(job.id!==expected)msg='已有其他操作，请刷新核实。'
 if(end){await reload();say(msg,job.state==='failed'?18000:6000)}
 else{say(msg,0);clearTimeout(timer);timer=setTimeout(async()=>{try{await pollJob(await call('job'),expected)}catch(e){busy=false;say(e.message)}},1200)}
 if($('#progress'))$('#progress').textContent=msg
}
async function run(action,data={}){
 if(busy)throw Error('已有操作进行中。')
 busy=true
 try{
  const job=await call(action,{version:H.version,...data})
  if(modal.open)modal.close()
  await pollJob(job)
 }catch(e){busy=false;throw e}
}
async function act(k,v){
 if(['task','revise','note'].includes(k))return editor(k,v)
 if(['topic','ref'].includes(k))return navTo(k==='ref'?'context':k,{id:v})
 if(['ask','prep','lookup'].includes(k))return navTo(k,{q:v})
 if(k==='close')return modal.close()
 if(k==='back')return back()
 if(k==='tasklog')return log(v)
 if(k==='term')return navTo('topics',{term:v})
 if(k==='kind')return navTo('context',{id:state.id.split('.')[0],kind:v})
 if(k==='offset')return navTo(page,{...state,offset:Number(v)})
 if(k==='filter')return navTo(page,{...state,[k]:v,offset:0})
 if(k==='copy'){await navigator.clipboard.writeText(v);return say('已复制。')}
 if(k==='mark')return run('mark',{id:v})
 if(k==='reload')return reload()
 if(k==='run'){
  const cautions={refresh:'将按配置访问已授权的数据源，同步到本机。'}
  if(cautions[v])return show(ops[v],`<p>${cautions[v]}</p>`,v,'确定')
  return run(v)
 }
 if(k==='exit')return show('关闭管理台','<p>下次使用请重新打开本机管理台。</p>','exit','确认关闭')
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('button[data-go],button[data-do]')
 if(!b||!H)return
 try{
  if(b.dataset.go)return await navTo(b.dataset.go,{},true,b.id==='find')
  await act(b.dataset.do,b.dataset.value)
 }catch(ex){say(ex.message)}
})
document.addEventListener('submit',async e=>{
 e.preventDefault()
 const f=e.target,k=f.dataset.form,data=Object.fromEntries(new FormData(f))
 try{
  if(modal.open){
   if(k==='exit'){
    if(busy)throw Error('请等当前操作完成。')
    await call('exit');modal.close();sessionStorage.removeItem('wf')
    document.body.innerHTML='<main>管理台服务已关闭，可以关闭本页。</main>';H=null;return
   }
   return await run(k,{...data,version:f.dataset.version})
  }
  for(const name of ['time','title','literal'])if(data[name])data[name]=true
  if(data.q!=null)data.q=data.q.trim()
  if(k==='docs')data.filter=state.filter
  await navTo(k,data)
 }catch(ex){if(modal.open)$('#dialog .error').textContent=ex.message;else say(ex.message)}
})
document.addEventListener('keydown',e=>{
 if(!H||modal.open||e.ctrlKey||e.metaKey||e.altKey||e.target.matches('input,textarea,select'))return
 if(e.key==='/'){e.preventDefault();navTo('lookup',{},true,true)}
 if(e.key==='Escape'&&stack.length)back()
})
$('.skip').onclick=e=>{e.preventDefault();root.focus()}
async function init(){
 try{
  await reload()
  const j=await call('job')
  if(j.state==='running')await pollJob(j)
 }catch(e){root.innerHTML=empty('暂时无法连接，请从本机重新打开管理台。')}
}
init()
