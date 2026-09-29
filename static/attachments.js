document.querySelectorAll('.upload-picker').forEach(picker => {
  const input = picker.querySelector('input'), list = picker.querySelector('ul');
  const render = () => {
    list.replaceChildren();
    [...input.files].forEach((file,index) => {
      const row = document.createElement('li'), remove = document.createElement('button');
      row.append(document.createTextNode(`${file.name} · ${(file.size/1024).toFixed(1)} KiB · Pending upload `));
      remove.type='button'; remove.className='secondary'; remove.textContent='Remove';
      remove.setAttribute('aria-label',`Remove ${file.name}`);
      remove.addEventListener('click',()=>{const next=new DataTransfer();[...input.files].forEach((f,i)=>{if(i!==index)next.items.add(f);});input.files=next.files;render();});
      row.append(remove);list.append(row);
    });
  };
  input.addEventListener('change',render);
});
