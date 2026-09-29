(() => {
  const button = document.getElementById('sidebar-toggle');
  const sidebar = document.getElementById('portal-sidebar');
  const shell = document.getElementById('portal-shell');
  if (!button || !sidebar || !shell) return;
  const key = 'support-sidebar-hidden';
  function setHidden(hidden) {
    sidebar.hidden = hidden;
    shell.classList.toggle('sidebar-hidden', hidden);
    button.setAttribute('aria-expanded', String(!hidden));
    button.querySelector('span').textContent = hidden ? 'Show sidebar' : 'Hide sidebar';
  }
  let hidden = matchMedia('(max-width: 640px)').matches;
  try { const saved = localStorage.getItem(key); if (saved !== null) hidden = saved === 'true'; } catch (_) {}
  setHidden(hidden);
  button.hidden = false;
  button.addEventListener('click', () => {
    const next = !sidebar.hidden;
    setHidden(next);
    try { localStorage.setItem(key, String(next)); } catch (_) {}
  });
})();
