document.addEventListener('DOMContentLoaded', () => {
    const region = document.querySelector('.notifications');
    if (!region) return;
    const updateSummary = () => {
        const items = [...region.querySelectorAll('.notification')];
        const attention = items.filter(item => ['error', 'warning'].includes(item.dataset.level));
        region.toggleAttribute('data-attention', attention.length > 0);
        region.querySelector('.notification-count').textContent = `${items.length} notification${items.length === 1 ? '' : 's'}${attention.length ? ` · ${attention.length} alert${attention.length === 1 ? '' : 's'}` : ''}`;
        region.querySelector('.notification-preview').textContent = (attention[0] || items[0])?.querySelector('span').textContent || '';
    };
    updateSummary();
    region.querySelectorAll('button').forEach(button => { button.hidden = false; });
    region.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button || !region.contains(button)) return;
        event.preventDefault();
        if (button.hasAttribute('data-dismiss-notification')) {
            const item = button.closest('.notification');
            const next = item.nextElementSibling || item.previousElementSibling;
            item.remove();
            if (next) next.querySelector('button').focus({preventScroll: true});
        } else if (button.hasAttribute('data-dismiss-notifications')) {
            region.querySelectorAll('.notification').forEach(item => item.remove());
        } else return;
        const count = region.querySelectorAll('.notification').length;
        if (count) {
            updateSummary();
        } else {
            region.remove();
            const main = document.getElementById('main');
            if (main) {
                main.setAttribute('tabindex', '-1');
                main.focus({preventScroll: true});
            }
        }
    });
});
