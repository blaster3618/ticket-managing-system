/* THROWAWAY: compare queue, split inbox, and board layouts. Sample staff session; no authentication or persistence. */
'use strict';
const YOU = 'Alya Rahman';
const CUSTOMER = 'Amir Hassan';
const TEAM = [YOU, 'Daniel Lim', 'Sarah Tan'];
const CATEGORIES = ['Technical issue', 'Account/access', 'Billing/payment', 'General enquiry', 'Other'];
const VARIANTS = { A: 'Queue workspace', B: 'Conversation inbox', C: 'Case board' };
const sampleRows = [
  [1048, 'Unable to access the reporting dashboard', 'Amir Hassan', 'Customer', 'Technical issue', 'High', 'In progress', YOU, '42m', true],
  [1047, 'Invoice total does not match our subscription', 'Mei Chen', 'Customer', 'Billing/payment', 'High', 'New', null, '1h 12m', true],
  [1046, 'New starter needs access to the team workspace', 'Nur Aisyah', 'Employee', 'Account/access', 'Normal', 'New', null, '18m', true],
  [1045, 'Exported report is missing September entries', 'Jason Wong', 'Customer', 'Technical issue', 'Urgent', 'In progress', 'Daniel Lim', '2h 06m', true],
  [1044, 'Update the billing contact for our account', 'Priya Nair', 'Customer', 'Billing/payment', 'Normal', 'Waiting for requester', 'Sarah Tan', '3h', false],
  [1043, 'Password reset link has expired', 'Adam Lee', 'Employee', 'Account/access', 'Normal', 'In progress', YOU, '26m', true],
  [1042, 'Connection to the payment provider is delayed', 'Siti Aminah', 'Customer', 'Technical issue', 'High', 'Waiting for third party', 'Daniel Lim', '5h', false],
  [1041, 'How do I invite a colleague to our account?', 'Rachel Ng', 'Customer', 'General enquiry', 'Low', 'New', null, '9m', true],
  [1040, 'Request to correct our company address', 'Farid Ismail', 'Customer', 'Billing/payment', 'Low', 'Waiting for requester', YOU, '1d', false],
  [1039, 'Unable to sign in after changing my email', 'Lina Tan', 'Employee', 'Account/access', 'Normal', 'Resolved', 'Sarah Tan', '1d', false],
  [1038, 'Monthly statement is available again', 'Arun Kumar', 'Customer', 'Technical issue', 'Normal', 'Closed', 'Daniel Lim', '2d', false],
];
function makeTickets() {
  return sampleRows.map(([id,title,requester,type,category,priority,status,owner,age,needsResponse]) => ({id,title,requester,type,category,priority,status,owner,age,needsResponse,
    messages:[{author:requester,visibility:'public',time:'09:12',body:id === 1048 ? 'Hi team, I can sign in to my account, but the reporting dashboard keeps showing “Access denied”. The rest of the workspace is working as usual.\n\nCould you help me check this? We need the monthly report for our meeting this afternoon.' : `Hi support, could you help me with this issue? ${title}. Please let me know if you need any more details.`}],
    events:[], createdBy:requester
  }));
}
const tickets = makeTickets();
tickets[0].messages.push({author:YOU,visibility:'internal',time:'09:24',body:'Account is active. This appears to be related to the reporting permission after the workspace update. Checking the access settings with Daniel.'});
tickets[0].events.push('Alya Rahman claimed this case · 09:20');
// Several stages for the same fictional customer make the portal reviewable.
[1044,1041,1038].forEach(id=>{const t=tickets.find(t=>t.id===id);t.requester=CUSTOMER;t.createdBy=CUSTOMER;t.messages[0].author=CUSTOMER;});
tickets.find(t=>t.id===1044).messages.push({author:'Sarah Tan',visibility:'public',time:'10:05',body:'Please confirm the new billing contact name so we can update your account.'});
tickets.find(t=>t.id===1038).status='Resolved';
tickets.find(t=>t.id===1038).messages.push({author:'Daniel Lim',visibility:'public',time:'Yesterday',body:'Your monthly statement is available again. Please check the download and confirm that this resolves the issue.'});
function customerTickets(items) { return items.filter(t=>t.requester===CUSTOMER); }
function customerMessages(t) { return t.messages.filter(m=>m.visibility==='public'); }
function customerReply(t,body) {
  if(t.requester!==CUSTOMER || !body.trim()) throw new Error('Choose your ticket and write a message.');
  t.messages.push({author:CUSTOMER,body:body.trim(),visibility:'public',time:'Now'});
  t.needsResponse=true;
  if(t.status==='Waiting for requester') t.status=t.owner?'In progress':'New';
}
function customerTransition(t,target,reason) {
  if(t.requester!==CUSTOMER || !reason.trim()) throw new Error('Choose your ticket and add an explanation.');
  if(!((target==='Closed' && t.status==='Resolved') || (target==='In progress' && ['Resolved','Closed'].includes(t.status)))) throw new Error('This action is unavailable for this ticket.');
  customerReply(t,reason);
  t.status=target==='In progress'&&!t.owner?'New':target;
  t.needsResponse=target!=='Closed';
  t.events.push(`${CUSTOMER}: ${t.status} · just now`);
}
function isActive(t) { return !['Resolved','Closed'].includes(t.status); }
function filterTickets(items, {view='All tickets',query='',category='',priority=''}={}) {
  return items.filter(t => (view === 'Completed' ? !isActive(t) : isActive(t)) &&
    (view !== 'My cases' || t.owner === YOU) && (view !== 'Unassigned' || !t.owner) &&
    (view !== 'Needs response' || t.needsResponse) && (view !== 'Waiting' || t.status.startsWith('Waiting')) &&
    (!category || t.category === category) && (!priority || t.priority === priority) &&
    `${t.id} ${t.title} ${t.requester}`.toLowerCase().includes(query.toLowerCase()));
}
function claimCase(t) {
  if (t.owner || !isActive(t)) throw new Error('This case cannot be claimed.');
  t.owner=YOU; if(t.status==='New') t.status='In progress';
  t.events.push(`${YOU} claimed this case · just now`);
}
function reassignCase(t,owner,note) {
  if (t.owner !== YOU) throw new Error('Only the current owner can hand over this case.');
  if (!TEAM.includes(owner) || owner===t.owner || !note.trim()) throw new Error('Choose another teammate and add a handover note.');
  t.events.push(`${YOU} reassigned this case to ${owner} · just now`);
  t.messages.push({author:YOU,visibility:'internal',time:'Now',body:`Handover to ${owner}: ${note.trim()}`}); t.owner=owner;
}
function addReply(t,body,visibility) {
  if (!body.trim()) throw new Error('Write a message first.');
  if (!['public','internal'].includes(visibility)) throw new Error('Choose a message audience.');
  t.messages.push({author:YOU,body:body.trim(),visibility,time:'Now'});
  if(visibility==='public') t.needsResponse=false;
}
function changeStatus(t,status,reason) {
  if (!reason.trim()) throw new Error('Add a short explanation.');
  if(status==='Resolved' && (!t.owner || !isActive(t))) throw new Error('Claim an active case before resolving it.');
  if(status==='Closed' && t.status!=='Resolved') throw new Error('Resolve the case before closing it.');
  if(status==='In progress' && isActive(t)) throw new Error('This case is already active.');
  if(status.startsWith('Waiting') && (!isActive(t) || !t.owner)) throw new Error('Claim an active case before putting it on hold.');
  if(!['Resolved','Closed','In progress','Waiting for requester','Waiting for third party'].includes(status)) throw new Error('Unknown status.');
  const before=t.status;
  t.status=status==='In progress' && !t.owner ? 'New' : status;
  const visibility=status==='Waiting for third party' ? 'internal' : 'public';
  addReply(t,reason,visibility);
  if(status==='In progress') t.needsResponse=true;
  t.events.push(`${YOU}: ${before} → ${t.status} · just now`);
}
if (typeof module !== 'undefined') module.exports={makeTickets,filterTickets,claimCase,reassignCase,addReply,changeStatus,YOU,CUSTOMER,customerTickets,customerMessages,customerReply,customerTransition};
if (typeof document !== 'undefined') {
  const paths={
    mark:'M4 6h16v12H4z M4 6l8 6 8-6', inbox:'M4 4h16v16H4z M4 14h5l2 3h2l2-3h5',
    person:'M8 7a4 4 0 1 0 8 0 4 4 0 1 0-8 0 M4 21v-2a8 8 0 0 1 16 0v2',
    clock:'M12 8v5l3 2 M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0',
    check:'M5 12l4 4L19 6',search:'M10 3a7 7 0 1 0 0 14 7 7 0 1 0 0-14 M15 15l6 6',
    plus:'M12 5v14 M5 12h14', chevron:'M9 5l7 7-7 7',left:'M15 5l-7 7 7 7',
    down:'M6 9l6 6 6-6',close:'M6 6l12 12 M18 6L6 18',lock:'M6 11h12v10H6z M8 11V7a4 4 0 0 1 8 0v4',
    flag:'M5 21V3 M5 3h13l-3 5 3 5H5',transfer:'M4 7h15 M15 3l4 4-4 4 M20 17H5 M9 13l-4 4 4 4',
    message:'M3 4h18v13H8l-5 4z',info:'M12 11v6 M12 7h.01 M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0',
    folder:'M3 5h7l2 3h9v12H3z', spark:'M12 3v4 M12 17v4 M3 12h4 M17 12h4 M6 6l3 3 M15 15l3 3',
  };
  const icon=n=>`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[n]||paths.inbox}"/></svg>`;
  const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const initials=name=>name.split(' ').map(x=>x[0]).slice(0,2).join('');
  const avatar=(name,tone='')=>`<span class="avatar ${tone}" aria-hidden="true">${esc(initials(name))}</span>`;
  const owner=t=>t.owner ? `<span class="owner-cell">${avatar(t.owner,t.owner===YOU?'blue':'green')}<span>${t.owner===YOU?'You':esc(t.owner.split(' ')[0])}</span></span>` : `<span class="owner-cell muted"><span class="unassigned">${icon('person')}</span>Unassigned</span>`;
  const stateClass=t=>t.status==='New'?'new':t.status==='In progress'?'progress':t.status.startsWith('Waiting')?'waiting':'resolved';
  const status=t=>`<span class="status ${stateClass(t)}">${esc(t.status)}</span>`;
  const priority=t=>`<span class="priority ${t.priority.toLowerCase()}">${icon('flag')}${esc(t.priority)}</span>`;
  const ref=t=>`TKT-${t.id}`;
  const draft={};
  const ui={variant:'A',role:'support',view:'All tickets',query:'',category:'',priority:'',selected:1048,composer:'public',dialogTicket:null};
  const app=document.querySelector('#app'), caseDialog=document.querySelector('#case-dialog'), formDialog=document.querySelector('#form-dialog');
  let toastTimer;
  function toast(text) { const el=document.querySelector('#toast'); el.textContent=text; el.classList.add('visible'); clearTimeout(toastTimer); toastTimer=setTimeout(()=>el.classList.remove('visible'),3500); }
  function navigation() {
    return `<nav class="nav" aria-label="Ticket views">${[['All tickets','inbox'],['My cases','person'],['Unassigned','folder'],['Needs response','message'],['Waiting','clock'],['Completed','check']].map(([name,ico])=>`<button data-view="${name}" class="${ui.view===name?'active':''}" ${ui.view===name?'aria-current="page"':''}>${icon(ico)}${name}<span class="count">${filterTickets(tickets,{view:name}).length}</span></button>`).join('')}</nav>`;
  }
  const brand=()=>`<div class="brand"><span class="brand-icon">${icon('mark')}</span>support<span style="color:var(--blue)">.</span></div>`;
  const identity=()=>`<label class="preview-role">Preview as <select aria-label="Preview role" id="preview-role"><option value="support" ${ui.role==='support'?'selected':''}>Support staff</option><option value="customer" ${ui.role==='customer'?'selected':''}>Customer</option></select></label>${avatar(ui.role==='customer'?CUSTOMER:YOU,'blue')}`;
  const newButton=()=>`<button class="btn primary" data-action="new">${icon('plus')}New ticket</button>`;
  function topNav(){return `<header class="topnav">${brand()}${navigation()}<div class="topbar-right">${identity()}</div></header>`;}
  function toolbar() {return `<div class="toolbar"><label class="search">${icon('search')}<input id="search" aria-label="Search tickets" placeholder="Search tickets or requesters…" value="${esc(ui.query)}"></label><select id="category" aria-label="Filter by category"><option value="">All categories</option>${CATEGORIES.map(x=>`<option ${ui.category===x?'selected':''}>${x}</option>`).join('')}</select><select id="priority" aria-label="Filter by priority"><option value="">All priorities</option>${['Urgent','High','Normal','Low'].map(x=>`<option ${ui.priority===x?'selected':''}>${x}</option>`).join('')}</select><span class="result-count">${filterTickets(tickets,ui).length} tickets</span></div>`;}
  function title() {return `<div class="row between"><div><div class="row"><h1>${ui.view}</h1><span class="title-count">${filterTickets(tickets,{view:ui.view}).length}</span></div><p class="subtitle">One team. Every request accounted for.</p></div>${newButton()}</div>`;}
  function empty(){return `<div class="empty">${icon('search')}No tickets match this view.<br><button class="btn compact outline" style="margin-top:15px" data-action="clear">Clear filters</button></div>`;}
  function VariantA() {
    const items=filterTickets(tickets,ui);
    return `<div class="workspace"><aside class="sidebar">${brand()}<div class="workspace-name row between"><div class="row">${avatar('Support team','gray')}<span>Support workspace</span></div>${icon('down')}</div><p class="label nav-title">Workspace</p>${navigation()}<div class="sidebar-bottom"><div class="team-label"><span class="online"></span>3 support teammates</div><div class="profile row">${avatar(YOU,'blue')}<div><strong class="small">${YOU}</strong><div class="muted small" style="margin-top:3px">Support specialist</div></div></div></div></aside><div><header class="topbar"><div class="breadcrumb"><span>Workspace</span>${icon('chevron')}<strong>Support queue</strong></div><div class="topbar-right"><span class="small muted">Monday, 28 September</span>${identity()}</div></header><main id="main" class="page">${title()}<div class="metrics"><div class="metric"><span>Open cases</span><strong>${tickets.filter(isActive).length}<small>across the team</small></strong></div><div class="metric"><span>Needs a response</span><strong>${filterTickets(tickets,{view:'Needs response'}).length}<small>ready for your help</small></strong></div><div class="metric"><span>Unassigned</span><strong>${filterTickets(tickets,{view:'Unassigned'}).length}<small>available to claim</small></strong></div></div>${toolbar()}${items.length?`<div class="table-wrap"><table><thead><tr><th>Ticket</th><th class="status-col">Status</th><th class="priority-col">Priority</th><th class="owner-col">Owner</th><th class="optional-col">Category</th><th>Waiting</th></tr></thead><tbody>${items.map(t=>`<tr><td><button class="ticket-title" data-open="${t.id}">${esc(t.title)}</button><div class="ticket-sub"><span class="mono">${ref(t)}</span><span>·</span>${esc(t.requester)}<span>·</span>${t.type}</div></td><td class="status-col">${status(t)}</td><td class="priority-col">${priority(t)}</td><td class="owner-col">${owner(t)}</td><td class="optional-col muted">${t.category}</td><td><span class="${t.needsResponse?'awaiting':'muted'}">${t.needsResponse?t.age:'—'}</span></td></tr>`).join('')}</tbody></table></div>`:empty()}<div class="table-foot"><span class="demo-note">${icon('info')}Sample cases · Changes reset on reload</span><div class="row"><span>${items.length} of ${items.length} tickets</span><span class="page-number">1</span></div></div></main></div></div>`;
  }
  function caseDetail(t,modal=false) {
    if(ui.role==='customer') return customerDetail(t,modal);
    const key=`${t.id}-${ui.composer}`;
    return `<article class="case"><header class="case-heading"><div class="row between"><div class="row"><span class="mono muted">${ref(t)}</span>${status(t)}</div>${modal?`<button class="icon-btn" data-action="close-case" aria-label="Close ticket details">${icon('close')}</button>`:`<span class="small muted">Saved in this preview</span>`}</div><h2>${esc(t.title)}</h2><div class="ticket-sub">${esc(t.requester)}<span>·</span>${t.type}<span>·</span>Created today at 09:12</div></header><div class="case-grid"><section class="conversation"><div class="conversation-title"><strong>Conversation <span>${t.messages.length}</span></strong><span>All activity</span></div><div class="day-separator">TODAY, 28 SEPTEMBER</div>${t.messages.map(m=>`<div class="message ${m.visibility==='internal'?'internal':''}">${avatar(m.author,m.author===YOU?'blue':'sand')}<div class="message-content"><div class="message-head"><strong>${esc(m.author)}</strong>${m.visibility==='internal'?`<span class="internal-label">${icon('lock')}Internal note</span>`:`<span class="muted">${TEAM.includes(m.author)?'Support':'Requester'}</span>`}<time>${esc(m.time)}</time></div><p>${esc(m.body)}</p></div></div>`).join('')}${t.events.map(e=>`<div class="event">${icon('transfer')}${esc(e)}</div>`).join('')}<form class="composer ${ui.composer==='internal'?'internal-mode':''}" data-reply="${t.id}"><div class="composer-tabs" role="group" aria-label="Message audience"><button type="button" data-composer="public" aria-pressed="${ui.composer==='public'}" class="${ui.composer==='public'?'active':''}">${icon('message')}Public reply</button><button type="button" data-composer="internal" aria-pressed="${ui.composer==='internal'}" class="${ui.composer==='internal'?'active':''}">${icon('lock')}Internal note</button></div><textarea name="body" aria-label="${ui.composer==='public'?'Public reply':'Internal note'}" placeholder="${ui.composer==='public'?`Reply to ${esc(t.requester.split(' ')[0])}…`:'Share context with your support team…'}" required data-draft="${key}">${esc(draft[key]||'')}</textarea><div class="composer-footer"><span class="muted">${ui.composer==='public'?'Visible to the requester and support':'Visible only to the support team'}</span><button class="btn primary compact">${ui.composer==='public'?'Send reply':'Add note'}${icon('chevron')}</button></div></form></section><aside class="metadata"><h3>Case details</h3><dl><div class="field"><dt>Assigned to</dt><dd>${owner(t)}${!t.owner&&isActive(t)?`<button class="btn compact outline" data-claim="${t.id}">Claim case</button>`:t.owner===YOU?`<button class="btn compact outline" data-handover="${t.id}">${icon('transfer')}Reassign</button>`:''}</dd></div><div class="field"><dt>Priority</dt><dd>${priority(t)}</dd></div><div class="field"><dt>Category</dt><dd>${esc(t.category)}</dd></div><div class="field extra-field"><dt>Requester</dt><dd>${esc(t.requester)}<div class="small muted" style="margin-top:5px">${t.type}</div></dd></div><div class="field extra-field"><dt>Public response</dt><dd class="${t.needsResponse?'awaiting':'muted'}">${t.needsResponse?`${t.age} awaiting reply`:'Up to date'}</dd></div></dl><div class="rule"></div>${isActive(t)?`<button class="btn outline compact full" data-status="Resolved" data-id="${t.id}" ${!t.owner?'disabled title="Claim this case first"':''}>${icon('check')}Mark resolved</button><button class="btn compact full" style="margin-top:8px" data-wait="${t.id}" ${!t.owner?'disabled':''}>${icon('clock')}Set waiting</button>`:`${t.status==='Resolved'?`<button class="btn outline compact full" data-status="Closed" data-id="${t.id}">${icon('check')}Close case</button>`:''}<button class="btn compact full" style="margin-top:8px" data-status="In progress" data-id="${t.id}">Reopen case</button>`}<p class="collaboration-note">${icon('info')} Everyone on the support team can contribute, even when a case has an owner.</p></aside></div></article>`;
  }
  function VariantB() {
    const items=filterTickets(tickets,ui); const selected=items.find(t=>t.id===ui.selected)||items[0]; if(selected)ui.selected=selected.id;
    return `${topNav()}<main id="main"><div class="inbox-heading">${title()}${toolbar()}</div><div class="inbox"><section class="ticket-list" aria-label="Ticket list"><div class="list-caption"><span>${items.length} tickets</span><span>Shared team inbox</span></div>${items.map(t=>`<button class="list-ticket ${selected?.id===t.id?'selected':''}" data-select="${t.id}" ${selected?.id===t.id?'aria-current="true"':''}><div class="row between"><span class="mono muted">${ref(t)}</span><span class="small ${t.needsResponse?'awaiting':'muted'}">${t.age}</span></div><p class="subject">${esc(t.title)}</p><p class="excerpt">${esc(t.requester)} · ${t.category}</p><div class="row between">${status(t)}${t.owner?avatar(t.owner,t.owner===YOU?'blue':'green'):`<span class="unassigned">${icon('person')}</span>`}</div></button>`).join('')||empty()}</section>${selected?caseDetail(selected):empty()}</div></main>`;
  }
  function VariantC() {
    const items=filterTickets(tickets,ui);
    return `${topNav()}<main id="main" class="board-page">${title()}${toolbar()}<div class="board">${['New','In progress','Waiting','Completed'].map(lane=>{const cards=items.filter(t=>lane==='Waiting'?t.status.startsWith('Waiting'):lane==='Completed'?!isActive(t):t.status===lane);return `<section class="lane"><div class="lane-title"><h2>${lane}</h2><span>${cards.length}</span></div>${cards.map(t=>`<button class="board-card" data-open="${t.id}"><div class="row between"><span class="mono muted">${ref(t)}</span>${priority(t)}</div><h3>${esc(t.title)}</h3><div class="category">${esc(t.category)}</div><div class="ticket-sub">${esc(t.requester)} · ${t.type}</div><div class="card-footer">${owner(t)}<span class="small ${t.needsResponse?'awaiting':'muted'}">${t.needsResponse?'↗ '+t.age:t.status==='Resolved'?'Resolved':t.status==='Closed'?'Closed':'On hold'}</span></div></button>`).join('')||`<div class="empty">No matching cases</div>`}</section>`;}).join('')}</div><p class="small muted">Sample cases · Open a card to reply, claim, or hand over. Changes reset on reload.</p></main>`;
  }
  function customerDetail(t,modal=false) {
    if(t.requester!==CUSTOMER)return empty();
    const messages=customerMessages(t);
    return `<article class="case customer-case"><header class="case-heading"><div class="row between"><div class="row"><span class="mono muted">${ref(t)}</span>${status(t)}</div>${modal?`<button class="icon-btn" data-action="close-case" aria-label="Close ticket details">${icon('close')}</button>`:''}</div><h2>${esc(t.title)}</h2><p class="subtitle">${esc(t.category)} · Submitted by you</p></header><div class="case-grid"><section class="conversation"><div class="conversation-title"><strong>Conversation <span>${messages.length}</span></strong><span>You and the support team</span></div>${t.status==='Waiting for requester'?'<div class="customer-prompt">Your reply is needed to continue with this ticket.</div>':''}${messages.map(m=>`<div class="message">${avatar(m.author,m.author===CUSTOMER?'sand':'blue')}<div class="message-content"><div class="message-head"><strong>${m.author===CUSTOMER?'You':esc(m.author)}</strong><span class="muted">${m.author===CUSTOMER?'Customer':'Support'}</span><time>${esc(m.time)}</time></div><p>${esc(m.body)}</p></div></div>`).join('')}<form class="composer" data-reply="${t.id}"><div class="composer-tabs"><strong>Reply to support</strong></div><textarea aria-label="Reply to support" name="body" required placeholder="Add a message or share more details…" data-draft="customer-${t.id}">${esc(draft[`customer-${t.id}`]||'')}</textarea><div class="composer-footer"><span class="muted">Visible to you and the support team</span><button class="btn primary compact">Send reply ${icon('chevron')}</button></div></form></section><aside class="metadata"><h3>Your ticket</h3><dl><div class="field"><dt>Support contact</dt><dd>${esc(t.owner||'Awaiting assignment')}</dd></div><div class="field"><dt>Category</dt><dd>${esc(t.category)}</dd></div><div class="field"><dt>Next step</dt><dd>${t.status==='Resolved'?'Check the solution and confirm.':t.status==='Closed'?'Completed. Reopen if the issue returns.':t.status==='Waiting for requester'?'Please reply to our question.':'Our team is working on your request.'}</dd></div></dl>${t.status==='Resolved'?`<button class="btn primary compact full" data-status="Closed" data-id="${t.id}">Confirm resolved</button>`:''}${!isActive(t)?`<button class="btn outline compact full" style="margin-top:10px" data-status="In progress" data-id="${t.id}">Reopen ticket</button>`:''}</aside></div></article>`;
  }
  function customerPage() {
    const all=customerTickets(tickets);
    const items=all.filter(t=>(ui.view!=='Active'||isActive(t))&&(ui.view!=='Completed'||!isActive(t))&&(ui.view!=='Needs your reply'||t.status==='Waiting for requester')&&(!ui.category||t.category===ui.category)&&`${t.id} ${t.title}`.toLowerCase().includes(ui.query.toLowerCase()));
    const nav=`<nav class="nav" aria-label="Your ticket views">${['My tickets','Active','Needs your reply','Completed'].map(v=>`<button data-view="${v}" class="${ui.view===v?'active':''}" ${ui.view===v?'aria-current="page"':''}>${icon(v==='Completed'?'check':v==='Needs your reply'?'message':'inbox')}${v}</button>`).join('')}</nav>`;
    const header=`<header class="topnav">${brand()}${ui.variant==='A'?'':nav}<div class="topbar-right">${identity()}</div></header>`;
    const heading=`<div class="row between"><div><h1>${ui.view==='All tickets'?'My tickets':esc(ui.view)}</h1><p class="subtitle">Track your requests and keep the conversation in one place.</p></div>${newButton()}</div>`;
    const filters=`<div class="toolbar"><label class="search">${icon('search')}<input id="search" aria-label="Search your tickets" placeholder="Search your tickets…" value="${esc(ui.query)}"></label><select id="category" aria-label="Filter by category"><option value="">All categories</option>${CATEGORIES.map(c=>`<option ${ui.category===c?'selected':''}>${c}</option>`).join('')}</select><span class="result-count">${items.length} tickets</span></div>`;
    const card=t=>`<button class="board-card customer-card" data-open="${t.id}"><div class="row between"><span class="mono muted">${ref(t)}</span>${status(t)}</div><h3>${esc(t.title)}</h3><p class="muted small">${esc(t.category)}</p><div class="card-footer"><span>${t.status==='Waiting for requester'?'Your reply is needed':t.status==='Resolved'?'Ready for your confirmation':t.status==='Closed'?'Completed':'With our support team'}</span>${icon('chevron')}</div></button>`;
    if(ui.variant==='A')return `<div class="workspace"><aside class="sidebar">${brand()}<p class="label nav-title">Customer portal</p>${nav}<div class="sidebar-bottom"><div class="profile row">${avatar(CUSTOMER,'sand')}<div><strong>${CUSTOMER}</strong><p class="muted small">Customer account</p></div></div></aside><div>${header}<main id="main" class="page">${heading}<div class="metrics"><div class="metric"><span>Active requests</span><strong>${all.filter(isActive).length}</strong></div><div class="metric"><span>Needs your reply</span><strong>${all.filter(t=>t.status==='Waiting for requester').length}</strong></div><div class="metric"><span>Completed</span><strong>${all.filter(t=>!isActive(t)).length}</strong></div></div>${filters}<div class="table-wrap"><table><thead><tr><th>Request</th><th>Status</th><th>Next step</th><th></th></tr></thead><tbody>${items.map(t=>`<tr><td><button class="ticket-title" data-open="${t.id}">${esc(t.title)}</button><div class="ticket-sub"><span class="mono">${ref(t)}</span> · ${esc(t.category)}</div></td><td>${status(t)}</td><td class="small muted">${t.status==='Waiting for requester'?'Reply to support':t.status==='Resolved'?'Confirm the solution':t.status==='Closed'?'Completed':'Await support response'}</td><td><button class="icon-btn" aria-label="Open ${ref(t)}" data-open="${t.id}">${icon('chevron')}</button></td></tr>`).join('')}</tbody></table></div>${!items.length?empty():''}<p class="small muted">Only your tickets appear here.</p></main></div></div>`;
    if(ui.variant==='B'){
      const selected=items.find(t=>t.id===ui.selected)||items[0];if(selected)ui.selected=selected.id;
      return `${header}<main id="main"><div class="inbox-heading">${heading}${filters}</div><div class="inbox"><section class="ticket-list" aria-label="Your tickets">${items.map(t=>`<button class="list-ticket ${selected?.id===t.id?'selected':''}" data-select="${t.id}"><span class="mono muted">${ref(t)}</span><p class="subject">${esc(t.title)}</p>${status(t)}</button>`).join('')||empty()}</section>${selected?customerDetail(selected):empty()}</div></main>`;
    }
    return `${header}<main id="main" class="board-page">${heading}${filters}<div class="customer-groups">${[['Needs your attention',t=>['Waiting for requester','Resolved'].includes(t.status)],['With support',t=>isActive(t)&&t.status!=='Waiting for requester'],['Completed',t=>t.status==='Closed']].map(([name,match])=>`<section><h2 class="group-title">${name}<span class="title-count">${items.filter(match).length}</span></h2>${items.filter(match).map(card).join('')||'<p class="muted small">Nothing here right now.</p>'}</section>`).join('')}</div></main>`;
  }
  function render(){
    app.innerHTML=ui.role==='customer'?customerPage():({A:VariantA,B:VariantB,C:VariantC}[ui.variant])();
    document.querySelector('#switcher').innerHTML=`<button class="icon-btn" data-cycle="-1" aria-label="Previous layout">${icon('left')}</button><span class="variant-label"><small>Layout study · ${Object.keys(VARIANTS).indexOf(ui.variant)+1} of 3</small>${ui.variant} — ${VARIANTS[ui.variant]}</span><button class="icon-btn" data-cycle="1" aria-label="Next layout">${icon('chevron')}</button><div class="variant-dots">${Object.keys(VARIANTS).map(v=>`<button data-variant="${v}" aria-label="Layout ${v}: ${VARIANTS[v]}" aria-pressed="${v===ui.variant}" class="${v===ui.variant?'active':''}">${v}</button>`).join('')}</div>`;
    document.body.dataset.variant=ui.variant;
    document.body.dataset.role=ui.role;
    if(caseDialog.open && ui.dialogTicket) caseDialog.innerHTML=caseDetail(tickets.find(t=>t.id===ui.dialogTicket),true);
  }
  function setVariant(v){ui.variant=VARIANTS[v]?v:'A'; const url=new URL(location.href); url.searchParams.set('variant',ui.variant);url.searchParams.set('role',ui.role); history.replaceState({},'',url); if(caseDialog.open)caseDialog.close(); render();}
  function openCase(id){ui.dialogTicket=id;ui.selected=id;caseDialog.innerHTML=caseDetail(tickets.find(t=>t.id===id),true);caseDialog.showModal();}
  function formShell(title,fields,action,label='Save change') {
    formDialog.innerHTML=`<form id="action-form" data-kind="${action}"><div class="form-heading"><h2 id="form-title">${title}</h2><button type="button" class="icon-btn" data-action="close-form" aria-label="Close form">${icon('close')}</button></div>${fields}<p class="form-error" role="alert"></p><div class="form-actions"><button type="button" class="btn outline" data-action="close-form">Cancel</button><button class="btn primary">${label}</button></div></form>`;
    formDialog.showModal();
  }
  function formField(label,input){return `<div class="form-field"><label for="${input.match(/id="([^"]+)/)[1]}">${label}</label>${input}</div>`;}
  function actionTicket(id){return `<input type="hidden" name="ticket" value="${id}">`;}
  function newForm(){formShell('Create a ticket',`${ui.role==='customer'?`<p class="muted small">Submitting as ${CUSTOMER}. Describe the issue and our support team will help.</p>`:`<p class="muted small">Record a request for a customer or employee.</p>${formField('Requester name','<input id="requester" name="requester" required maxlength="80" placeholder="e.g. Amir Hassan">')}${formField('Requester type','<select id="requester-type" name="type"><option>Customer</option><option>Employee</option></select>')}`}${formField('Subject','<input id="subject" name="title" required maxlength="140" placeholder="A brief description of the issue">')}${formField('Category',`<select id="new-category" name="category">${CATEGORIES.map(c=>`<option>${c}</option>`).join('')}</select>`)}${formField('Description','<textarea id="description" name="description" required placeholder="What happened, and what help is needed?"></textarea>')}`,'new','Create ticket');}
  function handoverForm(id){formShell('Hand over this case',`${actionTicket(id)}<p class="muted small">Keep the context with the case. Your teammate becomes its owner.</p>${formField('New owner',`<select id="owner" name="owner">${TEAM.filter(x=>x!==YOU).map(n=>`<option>${n}</option>`).join('')}</select>`)}${formField('Handover note','<textarea id="handover-note" name="reason" required placeholder="What is done, and what should happen next?"></textarea>')}`,'handover','Reassign case');}
  function statusForm(id,statusValue){const waiting=statusValue==='waiting';formShell(waiting?'Set case to waiting':statusValue==='In progress'?'Reopen case':statusValue==='Closed'?'Close case':'Resolve case',`${actionTicket(id)}${waiting?formField('Waiting for','<select id="wait-status" name="status"><option>Waiting for requester</option><option>Waiting for third party</option></select>'):`<input type="hidden" name="status" value="${statusValue}">`}<p class="muted small">${waiting?'A requester question is public. Third-party context is an internal note.':'This explanation will be visible to the requester.'}</p>${formField('Explanation','<textarea id="reason" name="reason" required placeholder="Record the next step or the solution…"></textarea>')}`,'status');}
  document.addEventListener('click',e=>{
    const b=e.target.closest('button');if(!b)return;
    try {
      if(b.dataset.view){ui.view=b.dataset.view;render();}
      else if(b.dataset.variant)setVariant(b.dataset.variant);
      else if(b.dataset.cycle){const keys=Object.keys(VARIANTS);setVariant(keys[(keys.indexOf(ui.variant)+Number(b.dataset.cycle)+3)%3]);}
      else if(b.dataset.open)openCase(Number(b.dataset.open));
      else if(b.dataset.select){ui.selected=Number(b.dataset.select);render();}
      else if(b.dataset.composer){ui.composer=b.dataset.composer;render();}
      else if(b.dataset.claim){claimCase(tickets.find(t=>t.id===Number(b.dataset.claim)));render();toast('Case claimed. You are now the owner.');}
      else if(b.dataset.handover)handoverForm(Number(b.dataset.handover));
      else if(b.dataset.status)statusForm(Number(b.dataset.id),b.dataset.status);
      else if(b.dataset.wait)statusForm(Number(b.dataset.wait),'waiting');
      else if(b.dataset.action==='new')newForm();
      else if(b.dataset.action==='close-case')caseDialog.close();
      else if(b.dataset.action==='close-form')formDialog.close();
      else if(b.dataset.action==='clear'){ui.query='';ui.category='';ui.priority='';ui.view='All tickets';render();}
    }catch(err){toast(err.message);}
  });
  document.addEventListener('input',e=>{
    if(e.target.dataset.draft)draft[e.target.dataset.draft]=e.target.value;
    if(e.target.id==='search'){const caret=e.target.selectionStart;ui.query=e.target.value;render();const input=document.querySelector('#search');input.focus();input.setSelectionRange(caret,caret);}
  });
  document.addEventListener('change',e=>{
    if(e.target.id==='preview-role'){
      clearTimeout(toastTimer);document.querySelector('#toast').textContent='';document.querySelector('#toast').classList.remove('visible');
      ui.role=e.target.value;ui.view=ui.role==='customer'?'My tickets':'All tickets';ui.query='';ui.category='';ui.priority='';ui.composer='public';ui.dialogTicket=null;
      if(caseDialog.open)caseDialog.close();if(formDialog.open)formDialog.close();
      setVariant(ui.variant);
    }
    if(['category','priority'].includes(e.target.id)){ui[e.target.id]=e.target.value;render();}
  });
  document.addEventListener('submit',e=>{
    e.preventDefault();const f=e.target,values=Object.fromEntries(new FormData(f));
    try {
      if(f.dataset.reply){const t=tickets.find(t=>t.id===Number(f.dataset.reply));if(ui.role==='customer')customerReply(t,values.body);else addReply(t,values.body,ui.composer);draft[ui.role==='customer'?`customer-${t.id}`:`${t.id}-${ui.composer}`]='';render();toast(ui.composer==='internal'?'Internal note added.':'Public reply added to this preview.');return;}
      const t=tickets.find(t=>t.id===Number(values.ticket));
      if(f.dataset.kind==='new'){
        if(ui.role==='customer'){values.requester=CUSTOMER;values.type='Customer';}
        if(!values.title.trim()||!values.requester.trim()||!values.description.trim())throw new Error('Complete all required fields.');
        const id=Math.max(...tickets.map(t=>t.id))+1;
        tickets.unshift({id,title:values.title.trim(),requester:values.requester.trim(),type:values.type,category:values.category,priority:'Normal',status:'New',owner:null,age:'Just now',needsResponse:true,createdBy:ui.role==='customer'?CUSTOMER:YOU,messages:[{author:values.requester.trim(),body:values.description.trim(),visibility:'public',time:'Now'}],events:[`${ui.role==='customer'?CUSTOMER:YOU} created this case · just now`]});
        ui.view=ui.role==='customer'?'My tickets':'All tickets';ui.query='';ui.category='';ui.priority='';ui.selected=id;
      }else if(f.dataset.kind==='handover')reassignCase(t,values.owner,values.reason);
      else if(f.dataset.kind==='status'){if(ui.role==='customer')customerTransition(t,values.status,values.reason);else changeStatus(t,values.status,values.reason);}
      formDialog.close();render();toast(f.dataset.kind==='new'?'Ticket created in this preview.':'Case updated in this preview.');
    }catch(err){const alert=f.querySelector('.form-error');if(alert)alert.textContent=err.message;else toast(err.message);}
  });
  document.addEventListener('keydown',e=>{
    if(caseDialog.open||formDialog.open||e.altKey||e.ctrlKey||e.metaKey||e.target.closest('input,textarea,select,[contenteditable]'))return;
    if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();const keys=Object.keys(VARIANTS);setVariant(keys[(keys.indexOf(ui.variant)+(e.key==='ArrowRight'?1:2))%3]);}
  });
  window.addEventListener('popstate',()=>{const params=new URL(location.href).searchParams;ui.variant=VARIANTS[params.get('variant')]?params.get('variant'):'A';ui.role=params.get('role')==='customer'?'customer':'support';ui.view=ui.role==='customer'?'My tickets':'All tickets';ui.composer='public';if(caseDialog.open)caseDialog.close();render();});
  ui.role=new URL(location.href).searchParams.get('role')==='customer'?'customer':'support';
  ui.view=ui.role==='customer'?'My tickets':'All tickets';
  setVariant(new URL(location.href).searchParams.get('variant')||'A');
}
