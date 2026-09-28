(() => {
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
  if (errorIndex >= 0) panels[errorIndex].querySelector('textarea').focus();
  document.getElementById('ticket-form').addEventListener('invalid', event => {
    const index = panels.findIndex(panel => panel.contains(event.target));
    if (index >= 0) select(index);
  }, true);
})();
