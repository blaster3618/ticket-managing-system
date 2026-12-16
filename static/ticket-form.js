(() => {
  const form = document.getElementById('ticket-form');
  const requester = document.getElementById('id_requester');
  const people = JSON.parse(document.getElementById('requester-details').textContent);
  const company = document.getElementById('id_company');
  const entity = document.getElementById('id_entity');
  const person = () => people[requester ? requester.value : form.dataset.requesterId];
  const updateEntity = (reset = false) => {
    const selectedCompany = person()?.companies.find(item => String(item.id) === company.value);
    const selected = reset ? '' : entity.value;
    const options = selectedCompany?.entities || [];
    entity.replaceChildren(...(options.length ? [] : [new Option('Select a group first', '')]), ...options.map(item => new Option(item.name, String(item.id))));
    entity.value = options.some(item => String(item.id) === selected) ? selected : String(options.find(item => item.parent)?.id ?? '');
    entity.required = true;
    document.getElementById('case-entity-field').hidden = false;
  };
  const updateCompany = (reset = false) => {
    const selected = reset ? String(person()?.company_id || '') : company.value;
    const options = person()?.companies || [];
    company.replaceChildren(new Option('Select a group', ''), ...options.map(item => new Option(item.name, String(item.id))));
    company.value = options.some(item => String(item.id) === selected) ? selected : options.length === 1 ? String(options[0].id) : '';
    company.required = !company.disabled;
    updateEntity(reset);
  };
  updateCompany();
  company.addEventListener('change', () => updateEntity(true));
  if (requester) {
    const update = () => {
      const person = people[requester.value];
      document.getElementById('id_requester_name').value = person?.name || '';
      for (const key of ['email','phone','position','department']) document.getElementById('id_'+key).value = person?.[key] || '';
      document.getElementById('id_additional_emails').value = '';
      updateCompany(true);
      updateSummary();
    };
    requester.addEventListener('change', update);
    const search = document.createElement('input');
    search.type='search';search.id='requester-search';search.required=true;
    search.placeholder='Search requester…';search.autocomplete='off';
    search.title='Search by name, username or group';
    const choices = [...requester.options].filter(option=>option.value);
    search.value=choices.find(option=>option.value===requester.value)?.text || '';
    const searchControl=document.createElement('div');searchControl.className='requester-search-control';
    const icon='<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true" focusable="false"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/></svg>';
    searchControl.innerHTML=icon;
    const clear=document.createElement('button');clear.type='button';clear.className='requester-search-clear';clear.textContent='×';clear.setAttribute('aria-label','Clear requester');
    const suggestions=document.createElement('div');suggestions.id='requester-suggestions';suggestions.setAttribute('role','listbox');suggestions.setAttribute('aria-label','Requesters');suggestions.hidden=true;
    const empty=document.createElement('div');empty.className='requester-search-empty';empty.setAttribute('role','status');empty.hidden=true;empty.textContent='No matching requesters';
    search.setAttribute('role','combobox');search.setAttribute('aria-autocomplete','list');search.setAttribute('aria-controls',suggestions.id);search.setAttribute('aria-expanded','false');
    searchControl.append(search,clear,suggestions,empty);requester.before(searchControl);
    document.querySelector('label[for="id_requester"]').htmlFor=search.id;
    requester.hidden=true;requester.required=false;
    clear.hidden=!search.value;
    let matches=[],active=-1;
    const closeSearch=()=>{suggestions.hidden=true;empty.hidden=true;search.setAttribute('aria-expanded','false');search.removeAttribute('aria-activedescendant');searchControl.classList.remove('is-open');};
    const syncRequester=()=>{
      const match=choices.find(option=>option.text===search.value);
      search.setCustomValidity(match || !search.value ? '' : 'Select a requester from the search results.');
      const selected=match?.value || '';
      if(requester.value!==selected){requester.value=selected;update();}
      clear.hidden=!search.value;
    };
    const choose=option=>{search.value=option.text;syncRequester();closeSearch();search.focus();closeSearch();};
    const highlight=index=>{
      active=index;
      [...suggestions.children].forEach((row,i)=>row.setAttribute('aria-selected',String(i===index)));
      const row=suggestions.children[index];
      if(row){search.setAttribute('aria-activedescendant',row.id);row.scrollIntoView({block:'nearest'});}
    };
    const showSearch=()=>{
      const query=search.value.trim().toLocaleLowerCase();
      matches=choices.filter(option=>option.text.toLocaleLowerCase().includes(query));active=-1;
      search.removeAttribute('aria-activedescendant');suggestions.replaceChildren();
      matches.forEach((option,index)=>{
        const row=document.createElement('div');row.id='requester-option-'+index;row.className='requester-search-option';row.setAttribute('role','option');row.setAttribute('aria-selected','false');row.innerHTML=icon;
        const text=document.createElement('span'),offset=option.text.toLocaleLowerCase().indexOf(query);
        if(query){const bold=document.createElement('strong');bold.textContent=option.text.slice(offset,offset+query.length);text.append(option.text.slice(0,offset),bold,option.text.slice(offset+query.length));}else{text.textContent=option.text;}
        row.append(text);row.addEventListener('mousedown',event=>event.preventDefault());row.addEventListener('click',()=>choose(option));row.addEventListener('mouseenter',()=>highlight(index));suggestions.append(row);
      });
      suggestions.hidden=false;empty.hidden=matches.length!==0;search.setAttribute('aria-expanded','true');searchControl.classList.add('is-open');
    };
    search.addEventListener('input',()=>{syncRequester();showSearch();});
    search.addEventListener('focus',showSearch);
    search.addEventListener('click',showSearch);
    search.addEventListener('keydown',event=>{
      if(event.key==='Escape'){event.preventDefault();closeSearch();}
      else if(event.key==='Tab'){closeSearch();}
      else if(event.key==='ArrowDown'||event.key==='ArrowUp'){
        event.preventDefault();if(suggestions.hidden)showSearch();
        if(matches.length)highlight((active+(event.key==='ArrowDown'?1:active<0?0:-1)+matches.length)%matches.length);
      }else if(event.key==='Enter'&&!suggestions.hidden){event.preventDefault();if(matches.length)choose(matches[active<0?0:active]);}
    });
    searchControl.addEventListener('focusout',event=>{if(!searchControl.contains(event.relatedTarget))closeSearch();});
    clear.addEventListener('click',()=>{search.value='';syncRequester();search.focus();showSearch();});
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
  let snapshot=[],applied=false,opener=edit;
  function updateSummary(){
    summary.querySelectorAll('[data-contact-summary]').forEach(item=>{
      const value=document.getElementById('id_'+item.dataset.contactSummary).value;
      item.textContent=value || 'Not provided';
    });
  }
  const open = (trigger=edit) => { if(dialog.open)return; opener=trigger;snapshot=inputs.map(input=>input.value);applied=false;dialog.showModal(); };
  edit.addEventListener('click',()=>open(edit));
  summary.querySelectorAll('[data-contact-summary]').forEach(item=>{
    const input=document.getElementById('id_'+item.dataset.contactSummary);
    item.tabIndex=0;
    item.title='Double-click or press Enter to edit';
    item.setAttribute('aria-haspopup','dialog');
    item.setAttribute('aria-controls',dialog.id);
    const editField=()=>{open(item);input.focus();input.select();};
    item.addEventListener('dblclick',editField);
    item.addEventListener('keydown',event=>{
      if(event.key==='Enter'){event.preventDefault();editField();}
    });
  });
  cancel.addEventListener('click',()=>dialog.close());
  dialog.addEventListener('close',()=>{if(!applied)inputs.forEach((input,i)=>input.value=snapshot[i]);updateSummary();opener.focus();});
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
