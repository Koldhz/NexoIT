(() => {
  const host = document.querySelector('#server-access-alerts');
  if (!host) return;
  const storageKey = `server-access-cursor:${host.dataset.user}`;
  let cursor = null;
  try { const saved = sessionStorage.getItem(storageKey); if (/^\d+$/.test(saved || '')) cursor = saved; } catch (_) {}
  let stopped = false;
  const indicator = document.querySelector('#server-access-feed-state');
  const help = document.querySelector('#server-access-feed-help');
  const announcement = document.querySelector('#server-access-feed-announcement');
  const connectionStates = {
    connecting: {label: 'Notificações de acesso: conectando', detail: 'Conectando às notificações de acesso aos servidores. Aguarde a confirmação.'},
    online: {label: 'Notificações de acesso: conectadas', detail: 'Conectado às notificações de acesso aos servidores. Este indicador mostra a conexão do painel com os avisos, não a disponibilidade dos servidores.'},
    offline: {label: 'Notificações de acesso: sem conexão', detail: 'Sem conexão com as notificações de acesso aos servidores. O painel tentará novamente automaticamente.'}
  };
  const setConnection = (value, detail) => {
    const state = connectionStates[value];
    if (indicator) {
      const changed = indicator.dataset.state !== value;
      indicator.dataset.state = value;
      indicator.setAttribute('aria-label', state.label);
      if (changed && announcement) announcement.textContent = state.label;
    }
    if (help) help.textContent = detail || state.detail;
  };
  setConnection('connecting');
  if (indicator && help) {
    indicator.addEventListener('focus', () => { help.hidden = false; });
    indicator.addEventListener('pointerenter', () => { help.hidden = false; });
    indicator.addEventListener('keydown', (event) => { if (event.key === 'Escape') help.hidden = true; });
  }

  const show = (event) => {
    if (!event.notify || !['logon', 'reconnect', 'failure'].includes(event.kind)) return;
    const occurred = new Date(event.occurred_at);
    if (!Number.isFinite(occurred.getTime()) || Date.now() - occurred.getTime() > 120000) return;
    const alert = document.createElement('section');
    alert.className = `access-alert access-${event.kind}`;
    alert.setAttribute('role', event.kind === 'failure' ? 'alert' : 'status');
    const title = document.createElement('strong');
    title.textContent = `${event.server} · ${event.label}`;
    const detail = document.createElement('p');
    detail.textContent = `${event.account} · IP: ${event.ip} · ${occurred.toLocaleString('pt-BR')}`;
    const link = document.createElement('a');
    link.href = host.dataset.history;
    link.textContent = 'Ver histórico';
    const close = document.createElement('button');
    close.type = 'button';
    close.className = 'text-button';
    close.textContent = 'Fechar';
    close.setAttribute('aria-label', 'Fechar aviso de acesso');
    close.addEventListener('click', () => alert.remove());
    alert.append(title, detail, link, close);
    host.appendChild(alert);
    while (host.childElementCount > 6) host.firstElementChild.remove();
  };
  const poll = async () => {
    let delay = 5000;
    try {
      const url = new URL(host.dataset.endpoint, window.location.origin);
      if (cursor !== null) url.searchParams.set('after', cursor);
      const response = await fetch(url, {credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(10000)});
      if ([401, 403].includes(response.status)) { setConnection('offline', 'Sessão expirada ou sem permissão para receber notificações. Entre novamente com uma conta de administrador.'); stopped = true; return; }
      if (!response.ok) throw new Error('feed_unavailable');
      const data = await response.json();
      if (!Number.isSafeInteger(data.cursor) || data.cursor < 0 || !Array.isArray(data.events)) throw new Error('invalid_feed');
      for (const event of data.events) show(event);
      if (data.events.length) {
        const update = document.querySelector('#access-history-update');
        if (update) update.hidden = false;
      }
      cursor = String(data.cursor);
      try { sessionStorage.setItem(storageKey, cursor); } catch (_) {}
      if (data.more) delay = 250;
      setConnection('online');
    } catch (_) {
      setConnection('offline');
    } finally {
      if (!stopped) window.setTimeout(poll, delay);
    }
  };
  poll();
})();
