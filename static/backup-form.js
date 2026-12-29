/* Deixamos visíveis apenas os campos relevantes à periodicidade escolhida.
 * O backend valida todos os valores; esta lógica serve somente à interface. */
(function () {
  const form = document.querySelector('#backup-job-form');
  if (!form) return;
  const auto = form.querySelector('#id_auto_snapshot');
  const mode = form.querySelector('#id_schedule_mode');
  const fields = form.querySelectorAll('[data-backup-field]');
  function refresh() {
    const active = auto.checked;
    for (const field of fields) {
      const key = field.dataset.backupField;
      const show = {
        schedule_mode: active,
        schedule_time: active && mode.value !== 'interval',
        schedule_weekdays: active && mode.value === 'weekly',
        schedule_anchor: active && mode.value === 'fortnightly',
        schedule_monthday: active && mode.value === 'monthly',
        frequency_hours: !active || mode.value === 'interval',
        retention_days: active
      };
      if (key in show) field.hidden = !show[key];
    }
  }
  auto.addEventListener('change', refresh);
  mode.addEventListener('change', refresh);
  refresh();
})();
