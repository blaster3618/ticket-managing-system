(() => {
  const fontPreference = document.getElementById('id_font_family');
  fontPreference?.addEventListener('change', () => { document.body.dataset.font = fontPreference.value || 'system'; });
  const sizePreference = document.getElementById('id_font_size');
  sizePreference?.addEventListener('change', () => { document.documentElement.dataset.textSize = sizePreference.value || '16'; });
  const fonts = ['Arial', 'Verdana', 'Georgia', 'Tahoma', 'Times New Roman', 'Segoe UI'];
  const sizes = {'1':'8pt', '2':'10pt', '3':'12pt', '4':'14pt', '5':'18pt', '6':'24pt', '7':'36pt'};
  const allowed = new Set(['P','DIV','BR','B','STRONG','I','EM','U','UL','OL','LI','SPAN','FONT']);
  const safeStyle = element => {
    const styles = element.style, kept = [];
    for (const key of ['font-family','font-size','text-align','color','background-color']) {
      let value = styles.getPropertyValue(key).trim().replace(/^["']|["']$/g, '');
      if (key === 'font-family') value = fonts.find(font => font.toLowerCase() === value.toLowerCase()) || '';
      else if (key === 'font-size' && ![...Object.values(sizes),'10px','12px','14px','16px','18px','24px','32px'].includes(value)) value = '';
      else if (key === 'text-align' && !['left','center','right','justify'].includes(value)) value = '';
      else if (['color','background-color'].includes(key) && !/^(#[0-9a-f]{3}([0-9a-f]{3})?|rgb\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*\))$/i.test(value)) value = '';
      if (value) kept.push(key + ':' + value);
    }
    return kept.join(';');
  };
  const sanitize = html => {
    const template = document.createElement('template'); template.innerHTML = html;
    for (let element of template.content.querySelectorAll('*')) {
      if (['SCRIPT','STYLE','IFRAME','OBJECT'].includes(element.tagName)) { element.remove(); continue; }
      if (!allowed.has(element.tagName)) { element.replaceWith(...element.childNodes); continue; }
      if (element.tagName === 'FONT') {
        const span = document.createElement('span'); span.style.cssText = element.style.cssText;
        if (element.hasAttribute('face')) span.style.fontFamily = element.getAttribute('face');
        if (element.hasAttribute('size')) span.style.fontSize = sizes[element.getAttribute('size')] || '';
        if (element.hasAttribute('color')) span.style.color = element.getAttribute('color');
        span.append(...element.childNodes); element.replaceWith(span); element = span;
      }
      if (element.hasAttribute('align')) element.style.textAlign = element.getAttribute('align');
      const style = safeStyle(element);
      for (const attr of [...element.attributes]) element.removeAttribute(attr.name);
      if (style) element.setAttribute('style', style);
    }
    return template.innerHTML;
  };
  const icons = {
    insertUnorderedList:'<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="3" cy="6" r="1"/><circle cx="3" cy="12" r="1"/><circle cx="3" cy="18" r="1"/>',
    insertOrderedList:'<path d="M9 6h12M9 12h12M9 18h12M3 4h1v5M3 9h3M3 14c3-3 4 0 1 2l-1 2h3"/>',
    justifyLeft:'<path d="M3 5h18M3 10h12M3 15h18M3 20h12"/>',
    justifyCenter:'<path d="M3 5h18M6 10h12M3 15h18M6 20h12"/>',
    justifyRight:'<path d="M3 5h18M9 10h12M3 15h18M9 20h12"/>',
    justifyFull:'<path d="M3 5h18M3 10h18M3 15h18M3 20h18"/>',
    undo:'<path d="m8 4-5 5 5 5M3 9h11a6 6 0 0 1 0 12"/>',
    redo:'<path d="m16 4 5 5-5 5m5-5H10a6 6 0 0 0 0 12"/>'
  };
  const forms = new Map();
  for (const textarea of document.querySelectorAll('textarea[data-rich-editor]')) {
    const form = textarea.form, format = form.elements[textarea.dataset.richEditor];
    if (!format) continue;
    if (!forms.has(form)) forms.set(form, {editors:[], format, html:format.value === 'html'});
    const group = forms.get(form), required = textarea.required;
    const label = form.querySelector('label[for="' + textarea.id + '"]');
    const editor = document.createElement('div'); editor.id = textarea.id + '-editor'; editor.className = 'rich-editor';
    editor.contentEditable = 'true'; editor.setAttribute('role', 'textbox'); editor.setAttribute('aria-multiline', 'true'); editor.setAttribute('aria-required', String(required));
    if (label) { label.id = textarea.id + '-label'; editor.setAttribute('aria-labelledby', label.id); label.htmlFor = editor.id; label.addEventListener('click', () => editor.focus()); }
    else editor.setAttribute('aria-label', 'Message');
    if (group.html) editor.innerHTML = sanitize(textarea.value); else editor.textContent = textarea.value;
    const toolbar = document.createElement('div'); toolbar.className = 'editor-toolbar'; toolbar.setAttribute('role', 'group'); toolbar.setAttribute('aria-label', (label?.textContent || 'Message') + ' formatting');
    const error = document.createElement('p'); error.className = 'editor-error'; error.id = textarea.id + '-error'; error.setAttribute('aria-live', 'polite'); editor.setAttribute('aria-describedby', error.id);
    let selection;
    const buttons = [];
    const remember = () => {
      const current = window.getSelection();
      if (current.rangeCount && editor.contains(current.anchorNode)) selection = current.getRangeAt(0).cloneRange();
      for (const [button, command] of buttons) button.setAttribute('aria-pressed', String(document.queryCommandState(command)));
    };
    const sync = () => { textarea.value = sanitize(editor.innerHTML); error.textContent = ''; editor.removeAttribute('aria-invalid'); remember(); };
    const execute = (command, value = null) => {
      editor.focus();
      if (selection && editor.contains(selection.commonAncestorContainer)) { const current = window.getSelection(); current.removeAllRanges(); current.addRange(selection); }
      // ponytail: native commands preserve undo; use an editor library if supported browsers drop execCommand.
      document.execCommand('styleWithCSS', false, false); document.execCommand(command, false, value); sync();
    };
    const tools = () => { const section = document.createElement('span'); section.className = 'editor-tool-group'; toolbar.append(section); return section; };
    for (const commands of [
      [['bold','Bold','B'],['italic','Italic','I'],['underline','Underline','U']],
      [['insertUnorderedList','Bulleted list'],['insertOrderedList','Numbered list']],
      [['justifyLeft','Align left'],['justifyCenter','Align centre'],['justifyRight','Align right'],['justifyFull','Justify']]
    ]) {
      const section = tools();
      for (const [command,name,symbol] of commands) {
        const button = document.createElement('button'); button.type = 'button'; button.className = 'editor-' + command; button.title = name; button.setAttribute('aria-label',name); button.setAttribute('aria-pressed','false');
        if (symbol) button.textContent = symbol;
        else button.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true">' + icons[command] + '</svg>';
        button.addEventListener('mousedown',e=>e.preventDefault()); button.addEventListener('click',()=>execute(command)); section.append(button); buttons.push([button,command]);
      }
    }
    const typography = tools();
    for (const [name,command,options] of [['Font','fontName',fonts.map(font=>[font,font])],['Font size','fontSize',Object.entries(sizes)]]) {
      const select = document.createElement('select'); select.setAttribute('aria-label',name); select.title = name;
      select.add(new Option(name === 'Font size' ? 'Size' : name, '')); for (const [value,text] of options) select.add(new Option(text,value));
      select.addEventListener('change',()=>{if(select.value) execute(command,select.value);}); typography.append(select);
    }
    const colors = tools();
    for (const [name,command,symbol,value] of [['Text colour','foreColor','A','#172b4d'],['Highlight colour','hiliteColor','▰','#fff2a8']]) {
      const label = document.createElement('label'); label.className = 'editor-color'; label.title = name;
      const caption = document.createElement('span'); caption.textContent = symbol;
      const input = document.createElement('input'); input.type='color'; input.value=value; input.setAttribute('aria-label',name);
      caption.style.borderBottomColor = value;
      input.addEventListener('input',()=>{caption.style.borderBottomColor=input.value;execute(command,input.value);}); label.append(caption,input); colors.append(label);
    }
    const history = tools();
    for(const [command,name] of [['undo','Undo'],['redo','Redo']]) {
      const button=document.createElement('button');button.type='button';button.title=name;button.setAttribute('aria-label',name);
      button.innerHTML='<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" aria-hidden="true">'+icons[command]+'</svg>';
      button.addEventListener('mousedown',e=>e.preventDefault());button.addEventListener('click',()=>execute(command));history.append(button);
    }
    editor.addEventListener('input',sync);editor.addEventListener('keyup',remember);editor.addEventListener('mouseup',remember);editor.addEventListener('blur',remember);
    editor.addEventListener('paste',event=>{event.preventDefault();const html=event.clipboardData.getData('text/html');if(html)document.execCommand('insertHTML',false,sanitize(html));else document.execCommand('insertText',false,event.clipboardData.getData('text/plain'));sync();});
    editor.addEventListener('drop',event=>{event.preventDefault();editor.focus();document.execCommand('insertText',false,event.dataTransfer.getData('text/plain'));sync();});
    textarea.required=false;textarea.hidden=true;textarea.after(toolbar,editor,error);group.editors.push({editor,textarea,error,required});
  }
  for (const [form,{editors,format}] of forms) {
    format.value='html';
    form.addEventListener('submit',event=>{
      let first;
      for(const item of editors){const {editor,textarea,error,required}=item;textarea.value=sanitize(editor.innerHTML);error.textContent=required&&!editor.textContent.trim()?'Enter some text before submitting.':textarea.value.length>10000?'Use no more than 10,000 characters, including formatting.':'';if(error.textContent){editor.setAttribute('aria-invalid','true');first ||= item;}}
      if(first){event.preventDefault();first.editor.dispatchEvent(new CustomEvent('editor-invalid',{bubbles:true}));first.editor.focus();}
    });
  }
})();
