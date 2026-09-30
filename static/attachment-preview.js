(() => {
  const links = document.querySelectorAll('[data-attachment-preview]');
  if (!links.length) return;
  const dialog = document.createElement('dialog');
  dialog.className = 'attachment-preview';
  dialog.setAttribute('aria-labelledby', 'preview-title');
  const header = document.createElement('header'), title = document.createElement('h2');
  title.id = 'preview-title';
  const close = document.createElement('button');
  close.type = 'button'; close.className = 'secondary'; close.textContent = 'Close preview';
  const body = document.createElement('div'); body.className = 'preview-body';
  header.append(title, close); dialog.append(header, body); document.body.append(dialog);
  let opener, controller;
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => { controller?.abort(); body.replaceChildren(); opener?.focus(); });
  for (const link of links) link.addEventListener('click', async event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault(); opener = link; title.textContent = link.dataset.name;
    body.textContent = 'Loading preview…'; dialog.showModal(); close.focus();
    controller = new AbortController();
    if (link.dataset.type === 'text/plain') {
      try {
        const response = await fetch(link.href, {signal:controller.signal});
        if (!response.ok || !response.headers.get('content-type')?.startsWith('text/plain')) throw new Error();
        const pre = document.createElement('pre'); pre.textContent = await response.text(); body.replaceChildren(pre);
      } catch (error) { if (error.name !== 'AbortError') body.textContent = 'Preview unavailable. Close and try downloading the file.'; }
    } else if (['image/png','image/jpeg','image/gif','image/webp','image/bmp','application/pdf'].includes(link.dataset.type)) {
      const media = document.createElement(link.dataset.type.startsWith('image/') ? 'img' : 'iframe');
      if (media.tagName === 'IMG') { media.alt = link.dataset.name; media.addEventListener('error', () => { body.textContent = 'Preview unavailable. Close and try downloading the file.'; }); }
      else media.title = link.dataset.name;
      media.src = link.href; body.replaceChildren(media);
      if (media.tagName === 'IFRAME') { const fallback = document.createElement('a'); fallback.href = link.href; fallback.target = '_blank'; fallback.rel = 'noopener'; fallback.textContent = 'Open PDF in a new tab'; body.append(fallback); }
    } else {
      body.textContent = 'Download this file to view it in its application.';
      const download = document.createElement('a'); download.href = link.dataset.download;
      download.className = 'button secondary'; download.textContent = 'Download file'; body.append(download);
    }
  });
})();
