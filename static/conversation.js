(() => {
  const policy = document.querySelector('.case-upload-policy');
  if (policy) {
    const reopen = policy.open;
    const trigger = document.createElement('button');
    trigger.type = 'button'; trigger.className = 'case-policy-trigger';
    trigger.textContent = policy.querySelector('summary').textContent;
    trigger.setAttribute('aria-label', trigger.textContent);
    trigger.setAttribute('aria-haspopup', 'dialog'); trigger.setAttribute('aria-controls', 'case-policy-dialog');
    const dialog = document.createElement('dialog');
    dialog.id = 'case-policy-dialog'; dialog.className = 'case-policy-dialog';
    dialog.setAttribute('aria-labelledby', 'case-policy-title');
    const header = document.createElement('header'), title = document.createElement('h2');
    title.id = 'case-policy-title'; title.textContent = trigger.textContent;
    const close = document.createElement('button');
    close.type = 'button'; close.className = 'secondary'; close.textContent = 'Close';
    close.setAttribute('aria-label', 'Close upload policies');
    header.append(title, close); dialog.append(header);
    const body = document.createElement('div'); body.className = 'policy-dialog-body';
    body.append(...[...policy.children].filter(element => element.tagName !== 'SUMMARY'));
    dialog.append(body); policy.replaceWith(trigger); document.body.append(dialog);
    trigger.addEventListener('click', () => dialog.showModal());
    close.addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => trigger.focus());
    if (reopen) dialog.showModal();
  }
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
