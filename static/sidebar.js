(() => {
  const button = document.getElementById('sidebar-toggle');
  const sidebar = document.getElementById('portal-sidebar');
  const shell = document.getElementById('portal-shell');
  if (!button || !sidebar || !shell) return;
  const waiting = document.getElementById('waiting-navigation');
  if (waiting) {
    try { waiting.open = localStorage.getItem('support-waiting-open') === 'true'; } catch (_) {}
    waiting.addEventListener('toggle', () => {
      try { localStorage.setItem('support-waiting-open', String(waiting.open)); } catch (_) {}
    });
  }
  const key = 'support-sidebar-hidden';
  const setCollapsed = collapsed => {
    if (collapsed && waiting) waiting.open = false;
    sidebar.hidden = false; sidebar.inert = false; sidebar.removeAttribute('aria-hidden');
    shell.classList.toggle('sidebar-hidden', collapsed);
    button.hidden = false;
    button.setAttribute('aria-expanded', String(!collapsed));
    button.setAttribute('aria-label', collapsed ? 'Expand sidebar' : 'Collapse sidebar');
    button.title = collapsed ? 'Expand sidebar' : 'Collapse sidebar';
  };
  const narrow = matchMedia('(max-width: 640px)');
  let desktopCollapsed = false;
  try { desktopCollapsed = localStorage.getItem(key) === 'true'; } catch (_) {}
  setCollapsed(narrow.matches || desktopCollapsed);
  narrow.addEventListener('change', () => setCollapsed(narrow.matches || desktopCollapsed));
  requestAnimationFrame(() => requestAnimationFrame(() => shell.classList.add('sidebar-ready')));
  button.addEventListener('click', () => {
    const next = !shell.classList.contains('sidebar-hidden'); setCollapsed(next);
    if (!narrow.matches) {
      desktopCollapsed = next;
      try { localStorage.setItem(key, String(next)); } catch (_) {}
    }
  });
})();
