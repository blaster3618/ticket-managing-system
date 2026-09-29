(() => {
  if (window.frameElement?.hasAttribute('data-case-frame')) {
    document.documentElement.classList.add('case-embedded');
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape') { e.preventDefault(); window.frameElement.closest('dialog').close(); }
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
  frame.addEventListener('load', () => { loads++; });
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    document.body.classList.remove('case-dialog-open');
    frame.removeAttribute('src'); opener?.focus();
    if (loads > 1) location.reload();
  });
  for (const link of links) link.addEventListener('click', e => {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
    e.preventDefault(); opener = link; loads = 0;
    frame.src = link.href; dialog.showModal(); document.body.classList.add('case-dialog-open'); close.focus();
  });
})();
