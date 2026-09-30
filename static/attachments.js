document.querySelectorAll('.upload-picker').forEach(picker => {
  const input = picker.querySelector('input'), list = picker.querySelector('ul');
  const render = () => {
    list.replaceChildren();
    [...input.files].forEach((file,index) => {
      const row = document.createElement('li'), remove = document.createElement('button');
      row.append(document.createTextNode(`${file.name} · ${(file.size/1000000).toFixed(2)} MB · Ready to upload `));
      remove.type='button'; remove.className='secondary'; remove.textContent='Remove';
      remove.setAttribute('aria-label',`Remove ${file.name}`);
      remove.addEventListener('click',()=>{const next=new DataTransfer();[...input.files].forEach((f,i)=>{if(i!==index)next.items.add(f);});input.files=next.files;render();});
      row.append(remove);list.append(row);
    });
  };
  input.addEventListener('change',render);
  for (const name of ['dragenter','dragover']) picker.addEventListener(name, event => {
    if (!event.dataTransfer.types.includes('Files')) return;
    event.preventDefault(); picker.classList.add('drag-over');
  });
  picker.addEventListener('dragleave', event => { if (!picker.contains(event.relatedTarget)) picker.classList.remove('drag-over'); });
  picker.addEventListener('drop', event => {
    event.preventDefault(); picker.classList.remove('drag-over');
    if (input.form.dataset.uploading) return;
    const next = new DataTransfer();
    for (const file of [...input.files, ...event.dataTransfer.files]) next.items.add(file);
    input.files = next.files; render();
  });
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
  const show = (message, value) => pickers.forEach(picker => {
    const details = picker.closest('details'); if(details) details.open = true;
    picker.querySelector('.upload-progress').hidden = false;
    const progress = picker.querySelector('progress');
    if (value == null) progress.removeAttribute('value'); else progress.value = value;
    picker.querySelector('.upload-status').textContent = message;
  });
  const restore = message => {
    delete form.dataset.uploading; form.removeAttribute('aria-busy'); controls.forEach(e => e.disabled = false);
    show(message,0);
  };
  const xhr = new XMLHttpRequest();
  xhr.open('POST', form.action); xhr.setRequestHeader('X-Requested-With','XMLHttpRequest');
  xhr.upload.addEventListener('progress', event => {
    if (event.lengthComputable) { const percent = Math.round(event.loaded/event.total*100); show(percent === 100 ? 'Uploaded. Scanning and saving…' : `Uploading ${percent}%`,percent); }
  });
  xhr.upload.addEventListener('load', () => show('Uploaded. Scanning and saving…',null));
  xhr.addEventListener('load', () => {
    if (xhr.status === 200 && xhr.getResponseHeader('Content-Type')?.includes('application/json')) {
      try { const target = new URL(JSON.parse(xhr.responseText).redirect, location.href); if(target.origin !== location.origin) throw new Error(); location.assign(target.href); return; } catch (_) { /* Keep the draft if the response is unexpected. */ }
    }
    const page = new DOMParser().parseFromString(xhr.responseText,'text/html');
    const errors = [...page.querySelectorAll('.errorlist')].map(e=>e.textContent.trim()).join(' ');
    restore(errors || 'Unable to finish. Your draft is kept. Check the case before retrying; it may already be saved.');
  });
  xhr.addEventListener('error', () => restore('Connection interrupted. Your draft is kept. Check the case before retrying; it may already be saved.'));
  xhr.addEventListener('abort', () => restore('Upload interrupted. Check the case before retrying.'));
  show('Starting upload…',0); xhr.send(data);
});
