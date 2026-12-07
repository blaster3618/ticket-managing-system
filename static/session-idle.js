(() => {
  const script = document.getElementById('session-idle');
  const form = document.querySelector('.sign-out')?.form;
  if (!script || !form) return;
  let timeout = Number(script.dataset.timeout) * 1000;
  const key = `support-activity-${script.dataset.user}`;
  let lastActivity = Date.now(), lastSync = Date.now(), lastWrite = 0, timer, leaving = false;
  const readActivity = () => {
    try { lastActivity = Math.max(lastActivity, Number(localStorage.getItem(key)) || 0); } catch (_) {}
    return lastActivity;
  };
  const signOut = () => {
    if (leaving) return;
    leaving = true;
    form.target = '_top';
    form.submit();
  };
  const schedule = () => {
    clearTimeout(timer);
    const remaining = timeout - (Date.now() - readActivity());
    if (remaining <= 0) signOut();
    else timer = setTimeout(schedule, remaining);
  };
  const activity = () => {
    const now = Date.now();
    if (now - readActivity() >= timeout) return signOut();
    lastActivity = now;
    if (now - lastWrite >= 1000) {
      try { localStorage.setItem(key, String(now)); } catch (_) {}
      lastWrite = now;
    }
    // Renew only after real interaction; an unattended tab must not keep a session alive.
    if (now - lastSync >= 60000) {
      lastSync = now;
      fetch(script.dataset.activityUrl, {credentials: 'same-origin', cache: 'no-store'})
        .then(response => {
          if (response.status === 401) return signOut();
          const seconds = Number(response.headers.get('X-Session-Idle-Seconds'));
          if (seconds > 0) { timeout = seconds * 1000; schedule(); }
        })
        .catch(() => {});
    }
    schedule();
  };
  try { localStorage.setItem(key, String(lastActivity)); } catch (_) {}
  for (const name of ['pointerdown', 'pointermove', 'keydown', 'input', 'scroll']) {
    document.addEventListener(name, activity, {passive: true, capture: true});
  }
  window.addEventListener('storage', event => { if (event.key === key) schedule(); });
  window.addEventListener('focus', schedule);
  document.addEventListener('visibilitychange', schedule);
  schedule();
})();
