(() => {
  const button = document.getElementById('sidebar-toggle');
  const sidebar = document.getElementById('portal-sidebar');
  const shell = document.getElementById('portal-shell');
  if (!button || !sidebar || !shell) return;
  const key = 'support-sidebar-hidden';
  const setCollapsed = collapsed => {
    sidebar.hidden = false; sidebar.inert = false; sidebar.removeAttribute('aria-hidden');
    shell.classList.toggle('sidebar-hidden', collapsed);
    button.hidden = false;
    button.setAttribute('aria-expanded', String(!collapsed));
    button.setAttribute('aria-label', collapsed ? 'Expand sidebar' : 'Collapse sidebar');
    button.title = collapsed ? 'Expand sidebar' : 'Collapse sidebar';
  };
  let collapsed = matchMedia('(max-width: 640px)').matches;
  try { const saved = localStorage.getItem(key); if (saved !== null) collapsed = saved === 'true'; } catch (_) {}
  setCollapsed(collapsed);
  requestAnimationFrame(() => requestAnimationFrame(() => shell.classList.add('sidebar-ready')));
  button.addEventListener('click', () => {
    const next = !shell.classList.contains('sidebar-hidden'); setCollapsed(next);
    try { localStorage.setItem(key, String(next)); } catch (_) {}
  });
})();
