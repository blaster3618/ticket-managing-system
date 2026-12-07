document.querySelectorAll('.upload-picker').forEach(picker => {
  const input = picker.querySelector('input[type=file]'), list = picker.querySelector('ul');
  const form = input.form, parent = form.parentElement;
  const target = parent.matches('details') && parent.querySelectorAll('form').length === 1 ? parent : form;
  const isFileDrag = event => [...(event.dataTransfer?.types || [])].includes('Files');
  const reveal = () => { const details = picker.closest('details'); if (details) details.open = true; };
  const sizeLabel = size => size >= 1000000 ? `${(size/1000000).toFixed(2)} MB` : size >= 1000 ? `${(size/1000).toFixed(1)} KB` : `${size} B`;
  const render = () => {
    list.replaceChildren();
    picker.querySelector('.upload-progress').hidden = !input.files.length;
    picker.querySelector('progress').value = 0;
    picker.querySelector('.upload-status').textContent = input.files.length ? 'Files will upload when you submit.' : '';
    [...input.files].forEach((file,index) => {
      const row = document.createElement('li'), remove = document.createElement('button');
      row.append(document.createTextNode(`${file.name} · ${sizeLabel(file.size)} · Ready to upload `));
      remove.type='button'; remove.className='secondary'; remove.textContent='Remove';
      remove.setAttribute('aria-label',`Remove ${file.name}`);
      remove.addEventListener('click',()=>{const next=new DataTransfer();[...input.files].forEach((f,i)=>{if(i!==index)next.items.add(f);});input.files=next.files;input.dispatchEvent(new Event('change', {bubbles:true}));});
      row.append(remove);list.append(row);
    });
  };
  input.addEventListener('change', () => {
    const files = [...input.files], allowed = input.accept.split(',');
    const error = files.length > Number(picker.dataset.maxFiles) ? 'Too many files. Remove some before uploading.' :
      files.reduce((sum, file) => sum + file.size, 0) > Number(picker.dataset.maxBatchMb)*1000000 ? 'The selected files exceed the batch limit.' :
      files.some(file => !file.size || file.size > Number(picker.dataset.maxFileMb)*1000000) ? 'A file is empty or exceeds the per-file size limit.' :
      files.some(file => !allowed.some(ext => file.name.toLowerCase().endsWith(ext))) ? 'A selected file type is not allowed.' : '';
    input.setCustomValidity(error); render();
    if (error) picker.querySelector('.upload-status').textContent = error;
  });
  const appendFiles = files => {
    if (form.dataset.uploading) return;
    const next = new DataTransfer();
    for (const file of [...input.files, ...files]) next.items.add(file);
    input.files = next.files; reveal(); input.dispatchEvent(new Event('change', {bubbles:true}));
  };
  form.addEventListener('paste', event => {
    if (!event.target.closest('.rich-editor, textarea[data-rich-editor]')) return;
    const files = [...(event.clipboardData?.files || [])];
    if (!files.length) return;
    // Capture binary content before the rich-text editor handles pasted text.
    event.preventDefault(); event.stopPropagation();
    appendFiles(files);
  }, true);
  for (const name of ['dragenter','dragover']) target.addEventListener(name, event => {
    if (!isFileDrag(event) || form.dataset.uploading) return;
    event.preventDefault(); event.dataTransfer.dropEffect = 'copy'; reveal(); picker.classList.add('drag-over');
  });
  target.addEventListener('dragleave', event => { if (!target.contains(event.relatedTarget)) picker.classList.remove('drag-over'); });
  target.addEventListener('drop', event => {
    if (!isFileDrag(event)) return;
    // Handle files before the rich-text editor's text-only drop handler.
    event.preventDefault(); event.stopPropagation(); picker.classList.remove('drag-over');
    appendFiles(event.dataTransfer.files);
  }, true);
});
// Run after the form's rich-text validation has synchronized its fields.
document.addEventListener('submit', event => {
  const form = event.target;
  if (event.defaultPrevented || !form.matches('form')) return;
  const pickers = [...form.querySelectorAll('.upload-picker')].filter(p => p.querySelector('input').files.length);
  if (!pickers.length) return;
  event.preventDefault();
  if (form.dataset.uploading) return;
  const data = new FormData(form);
  if (event.submitter?.name) data.append(event.submitter.name, event.submitter.value);
  form.dataset.uploading = 'true'; form.setAttribute('aria-busy','true');
  const controls = [...form.querySelectorAll('button,input[type=file]')].filter(e => !e.disabled);
  controls.forEach(e => e.disabled = true);
  const editors = [...form.querySelectorAll('.rich-editor[contenteditable=true]')];
  editors.forEach(editor => editor.contentEditable='false');
  const show = (message, value) => pickers.forEach(picker => {
    const details = picker.closest('details'); if(details) details.open = true;
    picker.querySelector('.upload-progress').hidden = false;
    const progress = picker.querySelector('progress');
    if (value == null) progress.removeAttribute('value'); else progress.value = value;
    picker.querySelector('.upload-status').textContent = message;
  });
  const restore = message => {
    delete form.dataset.uploading; form.removeAttribute('aria-busy'); controls.forEach(e => e.disabled = false);
    if (!form.dataset.filesOnly) editors.forEach(editor => editor.contentEditable='true');
    show(message,0);
  };
  const xhr = new XMLHttpRequest();
  xhr.open('POST', form.action); xhr.setRequestHeader('X-Requested-With','XMLHttpRequest');
  xhr.upload.addEventListener('progress', event => {
    if (event.lengthComputable) { const percent = Math.round(event.loaded/event.total*100); show(percent === 100 ? 'Uploaded. Saving…' : `Uploading ${percent}%`,percent); }
  });
  xhr.timeout = 300000;
  xhr.addEventListener('timeout', () => restore('Upload timed out. Check the case before retrying; your text has been retained.'));
  xhr.upload.addEventListener('load', () => show('Uploaded. Saving…',null));
  xhr.addEventListener('load', () => {
    if (xhr.status === 200 && xhr.getResponseHeader('Content-Type')?.includes('application/json')) {
      try {
        const result = JSON.parse(xhr.responseText), target = new URL(result.redirect, location.href);
        if(target.origin !== location.origin) throw new Error();
        if (result.upload_errors?.length) {
          const retry = new URL(result.retry_url, location.href);
          if (retry.origin !== location.origin) throw new Error();
          form.action = retry.href; form.dataset.filesOnly = 'true';
          let parent = form.querySelector('[name=message_id]');
          if (!parent) { parent = document.createElement('input'); parent.type='hidden'; parent.name='message_id'; form.append(parent); }
          parent.value = result.message_id || '';
          let retryToken = form.querySelector('[name=retry_token]');
          if (!retryToken) { retryToken = document.createElement('input'); retryToken.type='hidden'; retryToken.name='retry_token'; form.append(retryToken); }
          retryToken.value = result.retry_token;
          pickers.forEach(picker => {
            const input = picker.querySelector('input[type=file]'), remaining = new DataTransfer();
            [...input.files].forEach((file,index) => { if (result.failed_indexes.includes(index)) remaining.items.add(file); });
            input.files=remaining.files; input.dispatchEvent(new Event('change', {bubbles:true}));
          });
          form.querySelectorAll('.rich-editor').forEach(editor => editor.contentEditable='false');
          if (event.submitter) event.submitter.textContent = 'Retry failed files';
          restore('Your submission was saved. Retry only the remaining files. ' + [...new Set(result.upload_errors)].join(' '));
          let link = form.querySelector('.upload-saved-link');
          if (!link) { link = document.createElement('a'); link.className='upload-saved-link'; link.textContent='View saved case'; form.append(link); }
          link.href=target.href;
          return;
        }
        location.assign(target.href); return;
      } catch (_) { /* Keep the draft if the response is unexpected. */ }
    }
    const page = new DOMParser().parseFromString(xhr.responseText,'text/html');
    const errors = [...page.querySelectorAll('.errorlist')].map(e=>e.textContent.trim()).join(' ');
    restore(errors || 'Unable to complete the upload. Your draft has been retained. Check the case before retrying; it may already be saved.');
  });
  xhr.addEventListener('error', () => restore('Connection interrupted. Your draft has been retained. Check the case before retrying; it may already be saved.'));
  xhr.addEventListener('abort', () => restore('Upload interrupted. Check the case before retrying.'));
  show('Starting upload…',0); xhr.send(data);
});
