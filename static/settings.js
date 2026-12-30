(() => {
  const input = document.getElementById('settings-search');
  const nav = document.querySelector('.settings-sections');
  const picker = document.querySelector('.settings-picker');
  const status = document.querySelector('.settings-result');
  const groups = [...document.querySelectorAll('.settings-group')];
  for (const group of groups) {
    const heading = group.querySelector('h2');
    const link = document.createElement('a');
    link.href = '#' + heading.id.replace(/-heading$/, '');
    link.textContent = heading.textContent;
    nav.append(link);
  }
  for (const link of nav.children) picker.add(new Option(link.textContent, link.hash));

  function showSettings() {
    const query = input.value.trim().toLowerCase();
    const selected = [...nav.children].find(link => link.hash === location.hash);
    const current = query || !selected ? nav.firstElementChild : selected;
    picker.value = current.hash;
    let count = 0;
    for (const link of nav.children) {
      if (link === current) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    }
    for (const group of groups) {
      const heading = group.querySelector('h2');
      const inSection = current.hash === '#all' || heading.id === current.hash.slice(1) + '-heading';
      const matchesGroup = heading.textContent.toLowerCase().includes(query);
      let visible = 0;
      for (const option of group.querySelectorAll('.settings-option')) {
        option.hidden = !inSection || !(matchesGroup || option.textContent.toLowerCase().includes(query));
        if (!option.hidden) visible++;
      }
      group.hidden = !visible;
      count += visible;
    }
    status.textContent = !query ? '' : count === 0 ? 'No settings found. Try another search.'
      : count === 1 ? '1 setting found' : count + ' settings found';
  }

  input.closest('.settings-search').hidden = nav.hidden = picker.hidden = false;
  input.addEventListener('input', showSettings);
  picker.addEventListener('change', () => {
    input.value = '';
    location.hash = picker.value;
    showSettings();
  });
  nav.addEventListener('click', event => {
    if (event.target.closest('a') && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
      input.value = '';
      showSettings();
    }
  });
  window.addEventListener('hashchange', showSettings);
  showSettings();
})();
