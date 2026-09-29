(() => {
  const form = document.getElementById('ticket-form');
  const requester = document.getElementById('id_requester');
  if (requester) {
    const people = JSON.parse(document.getElementById('requester-details').textContent);
    const update = () => {
      const person = people[requester.value];
      document.getElementById('requester-name').textContent = person?.name || 'Choose a customer';
      document.getElementById('requester-company').textContent = person?.company || 'Company not configured';
    };
    requester.addEventListener('change', update); update();
  }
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
  const format = document.getElementById('id_issue_format');
  const existingHTML = format.value === 'html';
  const allowed = new Set(['P', 'DIV', 'BR', 'B', 'STRONG', 'I', 'EM', 'U', 'UL', 'OL', 'LI']);
  const sanitize = html => {
    const template = document.createElement('template'); template.innerHTML = html;
    for (const element of template.content.querySelectorAll('*')) {
      if (['SCRIPT', 'STYLE', 'IFRAME', 'OBJECT'].includes(element.tagName)) element.remove();
      else if (!allowed.has(element.tagName)) element.replaceWith(...element.childNodes);
      else for (const attr of [...element.attributes]) element.removeAttribute(attr.name);
    }
    return template.innerHTML;
  };
  const editors = panels.map((panel, index) => {
    const textarea = panel.querySelector('textarea');
    const label = panel.querySelector('label');
    const editor = document.createElement('div');
    editor.id = textarea.id + '-editor'; editor.className = 'rich-editor';
    editor.contentEditable = 'true'; editor.setAttribute('role', 'textbox');
    editor.setAttribute('aria-multiline', 'true'); editor.setAttribute('aria-required', String(index === 0));
    label.id = textarea.id + '-label'; editor.setAttribute('aria-labelledby', label.id);
    label.htmlFor = editor.id; label.addEventListener('click', () => editor.focus());
    if (existingHTML) editor.innerHTML = sanitize(textarea.value); else editor.textContent = textarea.value;
    const toolbar = document.createElement('div'); toolbar.className = 'editor-toolbar';
    toolbar.setAttribute('role', 'group'); toolbar.setAttribute('aria-label', label.textContent + ' formatting');
    const error = document.createElement('p'); error.className = 'editor-error'; error.id = textarea.id + '-error';
    error.setAttribute('aria-live', 'polite'); editor.setAttribute('aria-describedby', error.id);
    let selection;
    const buttons = [];
    const remember = () => {
      const current = window.getSelection();
      if (current.rangeCount && editor.contains(current.anchorNode)) selection = current.getRangeAt(0).cloneRange();
      for (const [button, command] of buttons) button.setAttribute('aria-pressed', String(document.queryCommandState(command)));
    };
    const sync = () => { textarea.value = sanitize(editor.innerHTML); error.textContent = ''; editor.removeAttribute('aria-invalid'); remember(); };
    for (const [command, name, symbol] of [['bold', 'Bold', 'B'], ['italic', 'Italic', 'I'], ['underline', 'Underline', 'U'], ['insertUnorderedList', 'Bulleted list', '• List'], ['insertOrderedList', 'Numbered list', '1. List']]) {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'editor-' + command;
      button.textContent = symbol; button.title = name; button.setAttribute('aria-label', name); button.setAttribute('aria-pressed', 'false');
      button.addEventListener('mousedown', event => event.preventDefault());
      button.addEventListener('click', () => {
        editor.focus();
        if (selection) { const current = window.getSelection(); current.removeAllRanges(); current.addRange(selection); }
        // ponytail: native commands preserve undo; replace with an editor if supported browsers drop execCommand.
        document.execCommand(command, false); sync();
      });
      toolbar.append(button); buttons.push([button, command]);
    }
    editor.addEventListener('input', sync);
    editor.addEventListener('keyup', remember); editor.addEventListener('mouseup', remember);
    editor.addEventListener('paste', event => {
      event.preventDefault();
      const html = event.clipboardData.getData('text/html');
      if (html) document.execCommand('insertHTML', false, sanitize(html));
      else document.execCommand('insertText', false, event.clipboardData.getData('text/plain'));
      sync();
    });
    editor.addEventListener('drop', event => { event.preventDefault(); editor.focus(); document.execCommand('insertText', false, event.dataTransfer.getData('text/plain')); sync(); });
    textarea.required = false; textarea.hidden = true;
    textarea.after(toolbar, editor, error);
    return {editor, textarea, error};
  });
  format.value = 'html';
  form.addEventListener('submit', event => {
    let firstInvalid = -1;
    editors.forEach(({editor, textarea, error}, index) => {
      textarea.value = sanitize(editor.innerHTML);
      const text = editor.textContent.trim();
      error.textContent = index === 0 && !text ? 'Describe the scenario before submitting.' : textarea.value.length > 10000 ? 'Use no more than 10,000 characters, including formatting.' : '';
      if (error.textContent) { editor.setAttribute('aria-invalid', 'true'); if (firstInvalid < 0) firstInvalid = index; }
    });
    if (firstInvalid >= 0) { event.preventDefault(); select(firstInvalid); editors[firstInvalid].editor.focus(); }
  });
  if (errorIndex >= 0) editors[errorIndex].editor.focus();
})();
