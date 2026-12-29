/* Copy only the requested read-only field, after an explicit click.
   If the browser blocks the clipboard, select the text for Ctrl+C. */
document.querySelectorAll('[data-copy-target]').forEach(button => {
  button.addEventListener('click', async () => {
    const field = document.getElementById(button.dataset.copyTarget);
    const feedback = document.querySelector('[data-copy-status]');
    if (!field || !feedback) return;
    let copied = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(field.value);
        copied = true;
      }
    } catch (_) { /* Continue with local fallback. */ }
    if (!copied) {
      // Some browsers block copying directly from a masked password input.
      const buffer = document.createElement('textarea');
      buffer.value = field.value;
      buffer.readOnly = true;
      buffer.style.cssText = 'position:fixed;left:-9999px;top:0;';
      document.body.appendChild(buffer);
      buffer.select();
      try { copied = document.execCommand('copy'); } catch (_) { copied = false; }
      buffer.remove();
      if (!copied) {
        if (field.type === 'password') field.type = 'text';
        field.focus();
        field.select();
      }
    }
    feedback.textContent = copied ? 'Copiado com sucesso.' : 'Texto selecionado. Pressione Ctrl+C para copiar.';
  });
});
