(() => {
  const form = document.getElementById('ticket-form');
  const requester = document.getElementById('id_requester');
  if (requester) {
    const people = JSON.parse(document.getElementById('requester-details').textContent);
    const update = () => {
      const person = people[requester.value];
      document.getElementById('id_requester_name').value = person?.name || '';
      document.getElementById('id_company_name').value = person?.company || '';
    };
    requester.addEventListener('change', update);
  }
  document.querySelectorAll('[data-edit-field]').forEach(button => {
    const input = document.getElementById(button.dataset.editField);
    input.readOnly = true; button.hidden = false;
    button.addEventListener('click', () => { input.readOnly = false; input.focus(); input.select(); });
    input.addEventListener('blur', () => { input.readOnly = true; });
  });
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
