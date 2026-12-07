(() => {
  const pageSize = document.getElementById('entries-per-page');
  if (pageSize) {
    const originalValue = pageSize.value;
    pageSize.addEventListener('change', () => {
      if (pageSize.value !== originalValue && pageSize.reportValidity()) pageSize.form.requestSubmit();
    });
  }
  const form = document.getElementById('case-filters');
  if (!form) return;
  // Enter submits search; selects apply immediately. The submit button stays usable without JS.
  form.querySelector('.filter-submit').classList.add('sr-only');
  for (const select of form.querySelectorAll(':scope > select')) {
    select.addEventListener('change', () => form.requestSubmit());
  }
  form.querySelector('[type=search]').addEventListener('search', () => form.requestSubmit());
})();
