(() => {
  const quick = document.querySelector('.case-quick-actions');
  if (quick) {
    quick.hidden = false;
    quick.addEventListener('click', event => {
      const button = event.target.closest('[data-status-choice]');
      if (!button) return;
      const controls = document.querySelector('.status-controls');
      controls.open = true;
      controls.querySelector('select').value = button.dataset.statusChoice;
      controls.querySelector('textarea').focus();
    });
  }
  const composer = document.getElementById('case-composer');
  if (!composer) return;
  const tabs = [...composer.querySelectorAll('[role=tab]')];
  function select(tab) {
    for (const item of tabs) {
      const active = item === tab;
      item.setAttribute('aria-selected', String(active));
      item.tabIndex = active ? 0 : -1;
      document.getElementById(item.getAttribute('aria-controls')).hidden = !active;
    }
    composer.classList.toggle('internal-mode', tab.id === 'internal-tab');
  }
  for (const tab of tabs) {
    const panel = document.getElementById(tab.getAttribute('aria-controls'));
    panel.setAttribute('role', 'tabpanel');
    panel.setAttribute('aria-labelledby', tab.id);
    panel.querySelector('h3').hidden = true;
    tab.addEventListener('click', () => select(tab));
    tab.addEventListener('keydown', event => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const index = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (tabs.indexOf(tab) + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
      select(tabs[index]); tabs[index].focus();
    });
  }
  composer.querySelector('[role=tablist]').hidden = false;
  select(tabs.find(tab => document.getElementById(tab.getAttribute('aria-controls')).querySelector('.errorlist')) || tabs[0]);
})();
