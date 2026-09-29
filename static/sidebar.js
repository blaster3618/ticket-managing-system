(() => {
  const buttons = [...document.querySelectorAll('[data-sidebar-toggle]')];
  const sidebar = document.getElementById('portal-sidebar');
  const shell = document.getElementById('portal-shell');
  if (!buttons.length || !sidebar || !shell) return;
  const key = 'support-sidebar-hidden';
  function setHidden(hidden, moveFocus = false) {
    sidebar.hidden = false;
    sidebar.inert = hidden;
    sidebar.setAttribute("aria-hidden", String(hidden));
    shell.classList.toggle('sidebar-hidden', hidden);
    for (const button of buttons) {
      const restore = button.classList.contains('sidebar-restore');
      button.hidden = restore ? !hidden : hidden;
      button.setAttribute('aria-expanded', String(!hidden));
      if (moveFocus && !button.hidden) button.focus();
    }
  }
  let hidden = matchMedia('(max-width: 640px)').matches;
  try { const saved = localStorage.getItem(key); if (saved !== null) hidden = saved === 'true'; } catch (_) {}
  setHidden(hidden);
  requestAnimationFrame(() => requestAnimationFrame(() => shell.classList.add("sidebar-ready")));
  for (const button of buttons) button.addEventListener('click', () => {
    const next = !shell.classList.contains("sidebar-hidden");
    setHidden(next, true);
    try { localStorage.setItem(key, String(next)); } catch (_) {}
  });
})();
