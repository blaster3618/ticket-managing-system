(() => {
  const form = document.getElementById('ticket-form');
  const requester = document.getElementById('id_requester');
  if (requester) {
    const people = JSON.parse(document.getElementById('requester-details').textContent);
    const update = () => {
      const person = people[requester.value];
      document.getElementById('id_requester_name').value = person?.name || '';
      document.getElementById('id_company_name').value = person?.company || '';
      for (const key of ['email','phone','position','department']) document.getElementById('id_'+key).value = person?.[key] || '';
      updateSummary();
    };
    requester.addEventListener('change', update);
  }
  const fields = document.getElementById('create-contact-fields');
  const inputs = [...fields.querySelectorAll('input')];
  const summary = document.querySelector('.create-identity-summary');
  const edit = document.getElementById('edit-create-details');
  const dialog = document.createElement('dialog');
  dialog.id='create-details-dialog'; dialog.className='case-policy-dialog'; dialog.setAttribute('aria-labelledby','create-details-title');
  const header=document.createElement('header'), title=document.createElement('h2');
  title.id='create-details-title';title.textContent='Requester details';
  const cancel=document.createElement('button');cancel.type='button';cancel.className='secondary';cancel.textContent='Cancel';
  header.append(title,cancel);
  const body=document.createElement('div');body.className='policy-dialog-body';
  fields.querySelector('h3').hidden=true;body.append(fields);
  const done=document.createElement('button');done.type='button';done.textContent='Apply details';
  const actions=document.createElement('div');actions.className='actions';actions.append(done);body.append(actions);
  dialog.append(header,body);form.append(dialog);summary.hidden=false;
  let snapshot=[],applied=false;
  function updateSummary(){
    summary.querySelectorAll('[data-contact-summary]').forEach(item=>{item.textContent=document.getElementById('id_'+item.dataset.contactSummary).value || 'Not provided';});
  }
  const open = () => { if(dialog.open)return; snapshot=inputs.map(input=>input.value);applied=false;dialog.showModal(); };
  edit.addEventListener('click',open);
  cancel.addEventListener('click',()=>dialog.close());
  dialog.addEventListener('close',()=>{if(!applied)inputs.forEach((input,i)=>input.value=snapshot[i]);updateSummary();edit.focus();});
  done.addEventListener('click',()=>{const invalid=inputs.find(input=>!input.checkValidity());if(invalid){invalid.reportValidity();return;}applied=true;dialog.close();});
  inputs.forEach(input=>input.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();done.click();}}));
  form.addEventListener('invalid',event=>{if(fields.contains(event.target))open();},true);
  updateSummary();
  if(fields.querySelector('.errorlist'))open();
  const bar = document.getElementById('description-tabs');
  if (!bar) return;
  const tabs = [...bar.querySelectorAll('[role="tab"]')];
  const panels = tabs.map(tab => document.getElementById(tab.getAttribute('aria-controls')));
  const select = (index, focus = false) => {
    tabs.forEach((tab, i) => {
      tab.setAttribute('aria-selected', String(i === index));
      tab.tabIndex = i === index ? 0 : -1;
      panels[i].hidden = i !== index;
    });
    if (focus) tabs[index].focus();
  };
  tabs.forEach((tab, i) => {
    panels[i].setAttribute('role', 'tabpanel');
    panels[i].setAttribute('aria-labelledby', tab.id);
    tab.addEventListener('click', () => select(i));
    tab.addEventListener('keydown', event => {
      const indices = {ArrowRight: (i + 1) % tabs.length, ArrowLeft: (i + tabs.length - 1) % tabs.length, Home: 0, End: tabs.length - 1};
      if (event.key in indices) { event.preventDefault(); select(indices[event.key], true); }
    });
  });
  bar.hidden = false;
  const errorIndex = panels.findIndex(panel => panel.querySelector('.errorlist'));
  select(errorIndex < 0 ? 0 : errorIndex);

  form.addEventListener('invalid', event => {
    const index = panels.findIndex(panel => panel.contains(event.target));
    if (index >= 0) select(index);
  }, true);
  document.addEventListener('editor-invalid', event => {
    const index = panels.findIndex(panel => panel.contains(event.target));
    if (index >= 0) select(index);
  });
})();
