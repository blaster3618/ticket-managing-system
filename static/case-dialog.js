(() => {
  if (window.frameElement?.hasAttribute('data-case-frame')) {
    document.documentElement.classList.add('case-embedded');
    const host = window.frameElement.closest('dialog');
    if (document.querySelector('.queue-page')) return;
    const creating = !!document.querySelector('.ticket-create');
    const newTab = document.querySelector('.new-tab-link');
    if (newTab) newTab.hidden = false;
    host.classList.toggle('ticket-create-dialog', creating);
    host.setAttribute('aria-label', creating ? 'Create a ticket' : 'Support case');
    window.frameElement.title = creating ? 'Create a ticket' : 'Case conversation and details';
    document.querySelectorAll('[data-close-dialog]').forEach(link => link.addEventListener('click', e => { e.preventDefault(); host.close(); }));
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && !document.querySelector('dialog[open]')) { e.preventDefault(); window.frameElement.closest('dialog').close(); }
    });
    return;
  }
  const links = document.querySelectorAll('[data-case-link]');
  if (!links.length) return;
  const dialog = document.createElement('dialog');
  dialog.className = 'case-dialog';
  dialog.setAttribute('aria-label', 'Support case');
  const close = document.createElement('button');
  close.className = 'case-dialog-close'; close.type = 'button';
  close.setAttribute('aria-label', 'Close case'); close.textContent = '×';
  const frame = document.createElement('iframe');
  frame.title = 'Case conversation and details'; frame.setAttribute('data-case-frame', '');
  dialog.append(close, frame); document.body.append(dialog);
  let opener, loads = 0;
  frame.addEventListener('load', () => {
    if (!frame.hasAttribute('src')) return;
    loads++;
    // The parent owns navigation completion; child load events can already have fired.
    if (frame.contentDocument?.querySelector('.queue-page')) {
      loads = Math.max(loads, 2);
      dialog.close();
    }
  });
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    document.body.classList.remove('case-dialog-open');
    frame.removeAttribute('src'); opener?.focus();
    if (loads > 1) location.reload();
  });
  for (const link of links) link.addEventListener('click', e => {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    e.preventDefault(); opener = link; loads = 0;
    dialog.classList.toggle('ticket-create-dialog', link.hasAttribute('data-create-ticket'));
    dialog.setAttribute('aria-label', link.hasAttribute('data-create-ticket') ? 'Create a ticket' : 'Support case');
    frame.src = link.href; dialog.showModal(); document.body.classList.add('case-dialog-open'); close.focus();
  });
})();
