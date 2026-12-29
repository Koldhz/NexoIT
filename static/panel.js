// O menu tem rolagem própria. Guardamos sua posição por aba para que a troca
// de página reinicie apenas o conteúdo, sem perder o ponto do menu.
(() => {
  const sidebar = document.getElementById('main-sidebar');
  if (!sidebar) return;
  const desktop = window.matchMedia('(min-width: 801px)');
  const positionKey = 'nexoit.sidebar.scrollTop';
  const navigationKey = 'nexoit.sidebar.navigation';
  const read = (key) => {
    try { return sessionStorage.getItem(key); } catch (_) { return null; }
  };
  const write = (key, value) => {
    try { sessionStorage.setItem(key, value); } catch (_) { /* storage may be blocked */ }
  };
  const savePosition = () => {
    if (desktop.matches) write(positionKey, String(sidebar.scrollTop));
  };
  const restorePosition = () => {
    if (!desktop.matches) return;
    const saved = Number(read(positionKey));
    if (Number.isFinite(saved) && saved >= 0) sidebar.scrollTop = saved;
  };

  // O script é deferido: a barra já existe e pode ser posicionada antes do primeiro uso.
  restorePosition();
  sidebar.addEventListener('scroll', savePosition, { passive: true });
  sidebar.addEventListener('click', (event) => {
    const link = event.target.closest('a[href]');
    if (!desktop.matches || !link || event.button !== 0 || event.ctrlKey || event.metaKey ||
        event.shiftKey || event.altKey || event.defaultPrevented || link.target === '_blank') return;
    if (link.origin !== window.location.origin) return;
    savePosition();
    write(navigationKey, '1');
  });
  window.addEventListener('pagehide', savePosition);
  window.addEventListener('pageshow', () => {
    restorePosition();
    if (read(navigationKey) === '1') {
      write(navigationKey, '0');
      // Preserve o comportamento de voltar/avançar, exceto ao clicar no próprio menu.
      if (!window.location.hash) window.scrollTo(0, 0);
    }
  });
  desktop.addEventListener('change', restorePosition);
})();

document.querySelectorAll('[data-routine-workspace]').forEach((workspace) => {
  const list = workspace.querySelector('.routine-frequency-list');
  const tabs = [...list.querySelectorAll('.routine-frequency')];
  const panels = tabs.map((tab) => document.getElementById(tab.hash.slice(1)));
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let selected = tabs.findIndex((tab) => tab.hash === window.location.hash);
  if (selected < 0) selected = 0;
  let revision = 0;
  let animation;
  const filterForm = workspace.querySelector('[data-routine-filters]');
  const search = filterForm.querySelector('#routine-search');
  const pendingOnly = filterForm.querySelector('#routine-pending-only');
  const filterStatus = filterForm.querySelector('[data-routine-filter-status]');
  const normalize = (value) => value.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('pt-BR');
  const rows = [...workspace.querySelectorAll('[data-routine-row]')];
  const titles = new Map(rows.map((row) => [row, normalize(row.querySelector('strong').textContent)]));
  const applyFilters = () => {
    const query = normalize(search.value.trim());
    rows.forEach((row) => {
      row.hidden = !titles.get(row).includes(query) || (pendingOnly.checked && row.dataset.pending !== 'true');
    });
    panels.forEach((panel) => {
      const count = panel.querySelectorAll('[data-routine-row]:not([hidden])').length;
      panel.querySelector('[data-routine-no-results]').hidden = count > 0 || !panel.querySelector('[data-routine-row]');
    });
    const shown = panels[selected].querySelectorAll('[data-routine-row]:not([hidden])').length;
    filterStatus.textContent = `${shown} rotinas exibidas em ${tabs[selected].querySelector('span').textContent}`;
  };
  filterForm.hidden = false;
  pendingOnly.checked = new URLSearchParams(window.location.search).get('pending') === '1';
  filterForm.addEventListener('submit', (event) => event.preventDefault());
  search.addEventListener('input', applyFilters);
  pendingOnly.addEventListener('change', applyFilters);
  filterForm.addEventListener('reset', () => setTimeout(applyFilters, 0));
  list.setAttribute('role', 'tablist');
  list.setAttribute('aria-orientation', 'vertical');
  const updateTabs = () => tabs.forEach((tab, index) => {
    tab.setAttribute('aria-selected', String(index === selected));
    tab.tabIndex = index === selected ? 0 : -1;
  });
  tabs.forEach((tab, index) => {
    tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-controls', panels[index].id);
    panels[index].setAttribute('role', 'tabpanel');
    panels[index].setAttribute('aria-labelledby', tab.id);
    panels[index].tabIndex = 0;
    panels[index].hidden = index !== selected;
  });
  updateTabs();
  applyFilters();
  const animate = async (panel, opening) => {
    if (reducedMotion.matches || !panel.animate) return;
    animation = panel.animate([
      { opacity: opening ? 0 : 1, transform: opening ? 'translateX(12px)' : 'translateX(0)' },
      { opacity: opening ? 1 : 0, transform: opening ? 'translateX(0)' : 'translateX(-12px)' },
    ], { duration: opening ? 200 : 130, easing: 'ease-out' });
    await animation.finished.catch(() => {});
  };
  const select = async (index) => {
    if (index === selected) return;
    const currentRevision = ++revision;
    animation?.cancel();
    selected = index;
    updateTabs();
    applyFilters();
    window.history.replaceState(null, '', tabs[index].hash);
    const visible = panels.find((panel) => !panel.hidden);
    if (visible) {
      visible.inert = true;
      await animate(visible, false);
    }
    if (currentRevision !== revision) return;
    panels.forEach((panel) => { panel.hidden = true; panel.inert = false; });
    panels[index].hidden = false;
    await animate(panels[index], true);
  };
  tabs.forEach((tab, index) => {
    tab.addEventListener('click', (event) => {
      event.preventDefault();
      select(index);
    });
    tab.addEventListener('keydown', (event) => {
      let next;
      if (event.key === 'ArrowDown') next = (index + 1) % tabs.length;
      if (event.key === 'ArrowUp') next = (index + tabs.length - 1) % tabs.length;
      if (event.key === 'Home') next = 0;
      if (event.key === 'End') next = tabs.length - 1;
      if (next === undefined) return;
      event.preventDefault();
      tabs[next].focus();
      select(next);
    });
  });
});

document.querySelectorAll('input[type="password"]').forEach((input) => {
  const wrap = document.createElement('div');
  wrap.className = 'password-wrap';
  input.parentNode.insertBefore(wrap, input);
  wrap.appendChild(input);
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'password-eye';
  button.setAttribute('aria-label', 'Mostrar senha');
  button.setAttribute('aria-pressed', 'false');
  button.title = 'Mostrar senha';
  button.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/><path class="password-eye-slash" d="m3 3 18 18" stroke-linecap="round"/></svg>';
  button.addEventListener('click', () => {
    const showing = input.type === 'password';
    input.type = showing ? 'text' : 'password';
    button.setAttribute('aria-pressed', String(showing));
    button.setAttribute('aria-label', showing ? 'Ocultar senha' : 'Mostrar senha');
    button.title = showing ? 'Ocultar senha' : 'Mostrar senha';
  });
  wrap.appendChild(button);
});

const confirmationDialog = document.querySelector('#confirmation-dialog');
const confirmedForms = new WeakSet();
let pendingForm = null;
document.addEventListener('submit', (event) => {
    const form = event.target;
    if (!form.matches('[data-confirm]')) return;
    if (confirmedForms.has(form)) {
      confirmedForms.delete(form);
      return;
    }
    event.preventDefault();
    pendingForm = form;
    document.querySelector('#confirmation-message').textContent = form.dataset.confirm;
    confirmationDialog.showModal();
});
document.querySelector('#confirmation-cancel').addEventListener('click', () => confirmationDialog.close());
confirmationDialog.addEventListener('close', () => { pendingForm = null; });
document.querySelector('#confirmation-accept').addEventListener('click', () => {
  const form = pendingForm;
  if (!form) return;
  pendingForm = null;
  confirmationDialog.close();
  confirmedForms.add(form);
  form.requestSubmit();
});

function renderBars(root = document) {
  root.querySelectorAll('.bar-fill').forEach((bar) => {
    const percent = Math.max(0, Math.min(100, Number(bar.dataset.percent) || 0));
    bar.style.width = `${percent}%`;
  });
}
renderBars();

document.querySelectorAll('[data-open-dialog]').forEach((button) => {
  const dialog = document.getElementById(button.dataset.openDialog);
  button.addEventListener('click', () => dialog.showModal());
  dialog.querySelector('[data-close-dialog]').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => button.focus());
  dialog.addEventListener('click', (event) => {
    const rect = dialog.getBoundingClientRect();
    if (event.target === dialog && (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom)) dialog.close();
  });
});

function initializeComponents(widget) {
  if (widget.dataset.ready) return;
  widget.dataset.ready = 'true';
  const processorCatalog = document.getElementById('pc-processor-catalog');
  const {models = {}, clocks = {}} = processorCatalog ? JSON.parse(processorCatalog.textContent) : {};
  const processors = Object.entries(models).flatMap(([family, entries]) =>
    entries.map(model => ({family, model})));
  const formatGHz = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 2 });
  const cpuKey = model => model.toLowerCase().replace(/\((?:r|tm)\)|[®™]/g, '')
    .replace(/[‐‑–—]/g, '-').trim().replace(/\s+/g, ' ')
    .replace(/^(?:intel|amd)\s+/, '').replace(/^core\s+(?=i[3579]\b)/, '')
    .replace(/\s+(?:cpu|processor)\b(?:\s*@.*)?$|\s*@.*$/, '').replace(/^(i[3579])\s+(?=\d)/, '$1-');
  const rows = widget.querySelector('[data-component-rows]');
  let nextIndex = rows.children.length;
  const updateRow = (row, changed = false) => {
    const typeField = row.querySelector('[data-component-type]');
    const type = typeField.value;
    const model = row.querySelector('[data-component-model]').value.trim();
    const summary = row.querySelector('[data-component-summary]');
    if (summary) {
      const label = typeField.selectedOptions[0]?.textContent.trim();
      summary.textContent = type ? [label, model].filter(Boolean).join(' · ') : 'Nova peça';
    }
    const family = row.querySelector('[data-component-family]');
    const resolution = row.querySelector('[data-component-resolution]');
    resolution.hidden = type !== 'monitor';
    if (changed && resolution.hidden) resolution.querySelector('select').value = '';
    if (changed) family.value = '';
    [...family.options].forEach(option => {
      option.hidden = Boolean(option.dataset.kind && option.dataset.kind !== type);
      option.disabled = option.hidden;
    });
    family.parentElement.hidden = type === 'monitor';
    const capacity = row.querySelector('input[name$="_capacity"]');
    capacity.parentElement.hidden = type === 'cpu' || (type === 'monitor' && !capacity.value);
    if (changed && type === 'cpu') capacity.value = '';
    const list = row.querySelector('[data-component-models]');
    if ((list.dataset.cpu === 'true') !== (type === 'cpu')) {
      const options = type === 'cpu' ? processors.map(({family, model}) => {
        const option = document.createElement('option');
        option.value = model;
        option.label = family;
        return option;
      }) : [];
      list.replaceChildren(...options);
      list.dataset.cpu = String(type === 'cpu');
    }
    const clock = row.querySelector('[data-cpu-clock]');
    clock.hidden = type !== 'cpu' || !model;
    if (!clock.hidden) {
      const [base, boost] = clocks[cpuKey(model)] || [];
      const labels = [];
      if (base) labels.push(formatGHz.format(base) + ' GHz base');
      if (boost && boost !== base) labels.push('até ' + formatGHz.format(boost) + ' GHz');
      const explicit = model.match(/@\s*(\d+(?:[.,]\d+)?)\s*GHz\b/i);
      if (!labels.length && explicit) labels.push(explicit[1].replace('.', ',') + ' GHz informado');
      clock.textContent = labels.join(' · ') || 'Frequência sem registro no catálogo';
    }
    row.querySelector('[data-remove-component]').hidden = false;
  };
  [...rows.children].forEach(row => updateRow(row));
  widget.querySelector('[data-add-component]').hidden = false;
  widget.addEventListener('change', event => {
    const row = event.target.closest('[data-component-row]');
    if (row && event.target.matches('[data-component-type], [data-component-family], [data-component-model]')) {
      updateRow(row, event.target.matches('[data-component-type]'));
    }
  });
  widget.addEventListener('invalid', event => {
    const row = event.target.closest('details[data-component-row]');
    if (row) row.open = true;
  }, true);
  widget.addEventListener('click', event => {
    if (widget.closest('.marked-for-deletion')) return;
    const status = widget.querySelector('[data-component-status]');
    if (event.target.closest('[data-add-component]')) {
      if (rows.children.length >= Number(widget.dataset.maxComponents)) {
        status.textContent = `Limite de ${widget.dataset.maxComponents} peças por PC.`;
        return;
      }
      const template = widget.querySelector('[data-component-template]');
      const fragment = document.createElement('template');
      fragment.innerHTML = template.innerHTML.replaceAll('__component__', String(nextIndex++));
      const row = fragment.content.firstElementChild;
      rows.appendChild(row); updateRow(row);
      row.querySelector('select').focus();
      status.textContent = 'Peça adicionada.';
    }
    if (event.target.closest('[data-remove-component]')) {
      event.target.closest('[data-component-row]').remove();
      widget.querySelector('[data-add-component]').focus();
      status.textContent = 'Peça removida. Salve o cadastro para confirmar.';
    }
  });
}

function updateEquipmentEditor(editor) {
  const kind = editor.querySelector('[name="kind"], [name$="-kind"]');
  const pc = kind.value === 'pc';
  const specs = editor.querySelector('[data-equipment-field="components"]');
  const hasComponents = [...specs.querySelectorAll('[data-component-type]')].some(field => field.value);
  specs.hidden = !pc && !hasComponents && !specs.querySelector('.pc-legacy');
  initializeComponents(specs.querySelector('[data-pc-components]'));
  editor.querySelector('[data-equipment-field="resolution"]').hidden = kind.value !== 'monitor';
  for (const field of ['computer_type', 'hostname', 'operating_system']) {
    const wrapper = editor.querySelector('[data-equipment-field="' + field + '"]');
    if (wrapper) wrapper.hidden = !pc;
  }
  editor.classList.toggle('is-pc', pc);
}
document.querySelectorAll('[data-equipment-editor]').forEach(updateEquipmentEditor);
document.addEventListener('change', (event) => {
  if (event.target.matches('[name="kind"], [name$="-kind"]')) {
    const editor = event.target.closest('[data-equipment-editor]');
    if (editor) updateEquipmentEditor(editor);
  }
});

const inventoryEditor = document.querySelector('#inventory-editor');
if (inventoryEditor) {
  let openedFrom;
  let activeRequest;
  let editorUrl;

  const showEditor = async (url, options = {}) => {
    activeRequest?.abort();
    const controller = new AbortController();
    activeRequest = controller;
    const fragment = new URL(url, window.location.href);
    fragment.searchParams.set('popup', '1');
    const response = await fetch(fragment, { ...options, signal: controller.signal });
    if (response.redirected) {
      const destination = new URL(response.url);
      if (destination.searchParams.get('popup') === '1') {
        destination.searchParams.delete('popup');
        url = destination;
      } else if (destination.pathname.endsWith('/computador/novo/')) {
        await showEditor(destination);
        return;
      } else {
        window.location.assign(destination);
        return;
      }
    }
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    const content = page.querySelector('[data-editor-content]');
    if (!response.ok || !content) throw new Error('Editor indisponível');
    editorUrl = url;
    inventoryEditor.replaceChildren(content);
    if (!inventoryEditor.open) inventoryEditor.showModal();
    inventoryEditor.querySelectorAll('[data-equipment-editor]').forEach(updateEquipmentEditor);
    inventoryEditor.querySelector('[data-editor-close]')?.focus();
    return response.redirected;
  };

  document.addEventListener('click', async (event) => {
    if (event.target.closest('[data-editor-close]') && inventoryEditor.open) {
      inventoryEditor.close();
      return;
    }
    const link = event.target.closest('a[data-inventory-editor]');
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (!inventoryEditor.open) openedFrom = link;
    try {
      await showEditor(link.href);
    } catch (error) {
      if (error.name !== 'AbortError') window.location.assign(link.href);
    }
  });

  inventoryEditor.addEventListener('submit', async (event) => {
    const form = event.target;
    if (!form.matches('[data-editor-form]')) return;
    event.preventDefault();
    if (form.dataset.saving) return;
    form.dataset.saving = 'true';
    try {
      if (await showEditor(editorUrl, { method: 'POST', body: new FormData(form, event.submitter) })) {
        inventoryEditor.dataset.changed = 'true';
      }
    } catch (error) {
      if (error.name === 'AbortError') return;
      let notice = form.querySelector('[data-editor-error]');
      if (!notice) {
        notice = document.createElement('p');
        notice.dataset.editorError = '';
        notice.className = 'notice error';
        notice.setAttribute('role', 'alert');
        form.prepend(notice);
      }
      notice.textContent = 'Não foi possível salvar. Confira a conexão e tente novamente.';
    } finally {
      delete form.dataset.saving;
    }
  });
  inventoryEditor.addEventListener('close', () => {
    activeRequest?.abort();
    if (inventoryEditor.dataset.changed) {
      window.location.reload();
      return;
    }
    inventoryEditor.replaceChildren();
    openedFrom?.focus();
  });
}

// Replace read-only regions, preserving forms, focus and scroll position.
if (document.querySelector('[data-auto-refresh]')) {
  const refreshInterval = Math.max(5000, Number(document.querySelector('[data-auto-refresh]').dataset.refreshInterval) || 60000);
  let refreshing = false;
  const status = document.querySelector('[data-refresh-status]');
  window.setInterval(async () => {
    const regions = [...document.querySelectorAll('[data-live-region]')];
    if (refreshing || document.hidden || !regions.length || document.querySelector('dialog[open]')) return;
    const focused = document.activeElement;
    if (focused?.matches('input,select,textarea') || regions.some((region) => region.contains(focused))) return;
    refreshing = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    const currentUrl = window.location.href;
    try {
      const response = await fetch(currentUrl, { credentials: 'same-origin', cache: 'no-store', signal: controller.signal });
      if (response.redirected || response.status === 401 || response.status === 403) {
        status.textContent = 'Não foi possível renovar os dados. Recarregue a página para verificar sua sessão.';
        return;
      }
      if (!response.ok) throw new Error('Refresh failed');
      const next = new DOMParser().parseFromString(await response.text(), 'text/html');
      const replacements = regions.map((region) => next.querySelector(`[data-live-region="${region.dataset.liveRegion}"]`));
      if (replacements.some((region) => !region)) throw new Error('Incomplete response');
      // Recheck after the request: the user may have started interacting meanwhile.
      if (window.location.href !== currentUrl || document.hidden || document.querySelector('dialog[open]') ||
          document.activeElement?.matches('input,select,textarea') ||
          regions.some((region) => region.contains(document.activeElement))) return;
      const scrollY = window.scrollY;
      regions.forEach((region, index) => {
        region.replaceChildren(...replacements[index].childNodes);
        renderBars(region);
      });
      window.scrollTo({ top: scrollY, behavior: 'instant' });
      status.textContent = `Exibição atualizada às ${new Date().toLocaleTimeString('pt-BR')}.`;
    } catch (error) {
      status.textContent = 'Falha ao atualizar. Os dados anteriores foram mantidos; nova tentativa automática.';
    } finally {
      clearTimeout(timeout);
      refreshing = false;
    }
  }, refreshInterval);
}

// Progressive enhancement: the full navigation remains available without JavaScript.
{
  const toggle = document.querySelector('.mobile-menu-toggle');
  const sidebar = document.querySelector('#main-sidebar');
  if (toggle && sidebar) {
    const mobile = window.matchMedia('(max-width: 800px)');
    const updateMenu = (open = false) => {
      if (!mobile.matches && document.activeElement === toggle) sidebar.querySelector('a')?.focus();
      if (mobile.matches && !open && sidebar.contains(document.activeElement)) toggle.focus();
      toggle.hidden = !mobile.matches;
      sidebar.hidden = mobile.matches && !open;
      toggle.setAttribute('aria-expanded', String(mobile.matches && open));
      toggle.textContent = open ? 'Fechar menu' : 'Menu';
    };
    toggle.addEventListener('click', () => updateMenu(toggle.getAttribute('aria-expanded') !== 'true'));
    sidebar.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && mobile.matches) { updateMenu(false); toggle.focus(); }
    });
    mobile.addEventListener('change', () => updateMenu());
    updateMenu();
  }
}

// Show the schedule fields that apply to the selected frequency.
{
  const frequency = document.querySelector('#id_frequency');
  const weekday = document.querySelector('#id_scheduled_weekday');
  const day = document.querySelector('#id_scheduled_day');
  const month = document.querySelector('#id_scheduled_month');
  if (frequency && weekday && day && month) {
    const updateRoutineSchedule = () => {
      const fields = [[weekday, ['weekly']], [day, ['monthly', 'annual']], [month, ['annual']]];
      for (const [field, frequencies] of fields) {
        const applies = frequencies.includes(frequency.value);
        field.closest('.field').hidden = !applies;
        field.disabled = !applies;
      }
    };
    frequency.addEventListener('change', updateRoutineSchedule);
    updateRoutineSchedule();
  }
}
