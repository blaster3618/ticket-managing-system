document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('case-policy-form');
    const daysInput = document.getElementById('id_solution_timeout_days');
    const hoursInput = document.getElementById('id_solution_timeout_hours');
    const timeEl = document.getElementById('expected-closure-time');
    const summaryEl = document.getElementById('expected-closure-summary');
    if (!form || !daysInput || !hoursInput || !timeEl || !summaryEl) return;

    const formatDays = (hours) => {
        if (hours % 24 === 0) return String(hours / 24);
        return String(Number((hours / 24).toFixed(6)));
    };

    const formatExpectedDate = (date) => {
        const tz = form.dataset.timezone || undefined;
        try {
            const parts = new Intl.DateTimeFormat('en-GB', {
                timeZone: tz,
                day: '2-digit',
                month: 'short',
                year: 'numeric',
                hour: '2-digit',
                minute: '2-digit',
                hour12: false,
            }).formatToParts(date);
            const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
            return `${map.day} ${map.month} ${map.year}, ${map.hour}:${map.minute}`;
        } catch {
            return date.toLocaleString();
        }
    };

    const updateExpectedDisplay = (hoursValue) => {
        if (hoursValue === null) {
            timeEl.textContent = 'Automatic closure disabled';
            summaryEl.textContent = 'Enter a period to preview the closure time.';
            return;
        }
        if (!Number.isInteger(hoursValue) || hoursValue < 1 || hoursValue > 87600) {
            timeEl.textContent = 'Invalid period';
            summaryEl.textContent = 'Enter a whole number of hours between 1 and 87,600 (up to 3,650 calendar days).';
            return;
        }
        const expectedDate = new Date(Date.now() + hoursValue * 3600 * 1000);
        const timezoneLabel = form.dataset.timezone ? ` (${form.dataset.timezone})` : '';
        timeEl.textContent = formatExpectedDate(expectedDate) + timezoneLabel;
        summaryEl.textContent = 'For a solution proposed now. Existing cases use their original proposal time.';
    };

    daysInput.addEventListener('input', () => {
        const raw = daysInput.value.trim();
        if (!raw) {
            hoursInput.value = '';
            updateExpectedDisplay(null);
            return;
        }
        const days = Number(raw);
        if (!Number.isFinite(days) || days <= 0) {
            hoursInput.value = '';
            updateExpectedDisplay(NaN);
            return;
        }
        const exactHours = days * 24;
        const roundedHours = Math.round(exactHours);
        if (Math.abs(exactHours - roundedHours) >= 0.001) {
            hoursInput.value = '';
            updateExpectedDisplay(NaN);
            return;
        }
        hoursInput.value = String(roundedHours);
        updateExpectedDisplay(roundedHours);
    });

    hoursInput.addEventListener('input', () => {
        const raw = hoursInput.value.trim();
        if (!raw) {
            daysInput.value = '';
            updateExpectedDisplay(null);
            return;
        }
        const hours = Number(raw);
        if (!Number.isInteger(hours) || hours <= 0) {
            daysInput.value = '';
            updateExpectedDisplay(NaN);
            return;
        }
        daysInput.value = formatDays(hours);
        updateExpectedDisplay(hours);
    });

    if (hoursInput.value.trim()) {
        const initialHours = Number(hoursInput.value.trim());
        if (Number.isInteger(initialHours) && initialHours >= 1) {
            if (!daysInput.value.trim()) daysInput.value = formatDays(initialHours);
            updateExpectedDisplay(initialHours);
        }
    }
});
