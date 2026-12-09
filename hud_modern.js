/* ==========================================================================
   Private-assist-Jarvis · panel de módulos con estado real y aviso de actualización.
   Depende de hud.html: api(), escHtml(), openModal(), switchMainView().
   ========================================================================== */
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const hasApi = fn => { try { return !!(api() && api()[fn]); } catch (e) { return false; } };

  const MODULE_ACTIONS = {
    moodle: () => openModal('accounts'),
    mail: () => openModal('mail'),
    phone: () => switchMainView('comms'),
    agenda: () => { if (hasApi('open_desktop_agenda')) api().open_desktop_agenda(); },
    ai: () => openModal('settings'),
    games: () => switchMainView('games'),
  };

  /** Llamado por el backend (evento modules_state) cada minuto y tras cada cambio de cuenta. */
  window.renderModules = function (list) {
    const box = $('modules-list');
    if (!box || !Array.isArray(list)) return;
    box.innerHTML = list.map(m =>
      `<button type="button" class="mod-row" data-id="${escHtml(m.id)}" data-state="${escHtml(m.state)}" title="${escHtml(m.label)}: ${escHtml(m.detail)}">` +
      `<span class="mod-dot" aria-hidden="true"></span><span>${escHtml(m.label)}</span>` +
      `<span class="mod-detail">${escHtml(m.detail)}</span></button>`).join('');
    const active = list.filter(m => m.state === 'on').length;
    const cnt = $('mod-count');
    if (cnt) cnt.textContent = `${active} de ${list.length} activos`;
  };

  /* ------------------------- aviso de actualización ------------------------- */
  window.showUpdateBanner = function (info) {
    if (!info || !info.available) return;
    let el = $('update-banner');
    if (!el) {
      el = document.createElement('div');
      el.id = 'update-banner';
      el.setAttribute('role', 'status');
      document.body.appendChild(el);
    }
    const notes = (info.notes || []).slice(0, 4).map(n => `<li>${escHtml(n)}</li>`).join('');
    el.innerHTML =
      `<b>Nueva versión ${escHtml(info.latest)} disponible</b>` +
      `<span>Tienes la ${escHtml(info.current)}. La actualización conserva tu configuración, agenda y voces.</span>` +
      (notes ? `<ul style="margin:0 0 0 16px;color:var(--sub);font-size:var(--fs-xs)">${notes}</ul>` : '') +
      `<span id="update-msg" class="acc-status"></span>` +
      `<div class="f-row"><button class="mini-btn" id="update-later">Más tarde</button>` +
      `<button class="qa-btn primary" style="width:auto" id="update-now">Actualizar ahora</button></div>`;
    el.classList.add('show');
    $('update-later').onclick = () => el.classList.remove('show');
    $('update-now').onclick = () => {
      if (!hasApi('apply_update')) return;
      const btn = $('update-now');
      btn.disabled = true;
      const msg = $('update-msg');
      msg.className = 'acc-status busy';
      msg.textContent = 'Descargando e instalando la actualización…';
      Promise.resolve(api().apply_update()).then(r => {
        btn.disabled = false;
        msg.className = 'acc-status ' + (r && r.ok ? 'ok' : 'err');
        msg.textContent = r ? r.message : 'No hay respuesta de JARVIS.';
      });
    };
  };

  window.checkUpdatesNow = function (btn) {
    const msg = $('update-check-msg');
    if (!hasApi('check_update')) { msg.textContent = 'Solo disponible en la aplicación de escritorio.'; return; }
    btn.disabled = true;
    msg.className = 'sp-msg';
    msg.textContent = 'Comprobando…';
    Promise.resolve(api().check_update()).then(r => {
      btn.disabled = false;
      if (!r) return;
      if (r.error) { msg.className = 'sp-msg err'; msg.textContent = r.error; }
      else if (r.available) { msg.className = 'sp-msg ok'; msg.textContent = `Hay una versión nueva: ${r.latest}.`; window.showUpdateBanner(r); }
      else { msg.className = 'sp-msg ok'; msg.textContent = `Tienes la última versión (${r.current}).`; }
    });
  };


  /* ----------------------------- Modelo de IA ----------------------------- */
  let aiState = null;
  let editingId = '';

  function apiStatus(text, kind) {
    const el = $('api-status');
    if (!el) return;
    el.textContent = text || '';
    el.className = 'acc-status' + (kind ? ' ' + kind : '');
  }

  function renderAiState(st) {
    if (!st) return;
    aiState = st;
    highlightProvider(st.provider);
    const sel = $('api-preset');
    if (sel && !sel.options.length) {
      sel.innerHTML = Object.entries(st.presets).map(([k, p]) => `<option value="${escHtml(k)}">${escHtml(p.label)}</option>`).join('');
      onApiPreset(sel.value);
    }
    const active = st.profiles.find(p => p.id === st.active);
    const cur = $('ai-current');
    if (cur) {
      cur.textContent = st.provider === 'api' && active ? `${active.name} · ${active.model}`
        : st.provider === 'local' ? `Local · ${st.local_model}`
        : st.provider === 'auto' ? 'Automático' : 'Web · ' + st.provider;
    }
    const list = $('api-list');
    if (list) {
      list.innerHTML = st.profiles.length ? st.profiles.map(p =>
        `<div class="api-item ${p.id === st.active ? 'active' : ''}">` +
        `<input type="radio" name="api-active" aria-label="Usar ${escHtml(p.name)}" data-act="use" data-id="${escHtml(p.id)}" ${p.id === st.active ? 'checked' : ''}>` +
        `<div><b>${escHtml(p.name)}</b><small>${escHtml(p.model)}${p.has_key ? '' : ' · sin clave'}</small></div>` +
        `<div class="f-row"><button type="button" class="mini-btn" data-act="edit" data-id="${escHtml(p.id)}">Editar</button>` +
        `<button type="button" class="mini-btn danger" data-act="del" data-id="${escHtml(p.id)}">Quitar</button></div></div>`).join('')
        : '<div class="empty-hint">Aún no has añadido ninguna API. Rellena el formulario de abajo.</div>';
    }
  }

  window.refreshGeneral = function () {
    if (hasApi('get_ai_state')) Promise.resolve(api().get_ai_state()).then(renderAiState);
    if (hasApi('get_modules_status')) Promise.resolve(api().get_modules_status()).then(window.renderModules);
  };

  window.setAiMode = function (mode) {
    if (mode === 'api' && aiState && !aiState.profiles.length) {
      apiStatus('Primero añade una API con el formulario de abajo.', 'err');
      $('api-key') && $('api-key').focus();
      return;
    }
    highlightProvider(mode);
    if (hasApi('set_ai_provider_mode')) Promise.resolve(api().set_ai_provider_mode(mode)).then(renderAiState);
  };

  window.onApiPreset = function (key) {
    if (!aiState) return;
    const p = aiState.presets[key] || {};
    $('api-base').value = p.base_url || '';
    if (!editingId) $('api-name').value = '';
    $('api-name').placeholder = p.label || 'Mi API';
    const link = $('api-key-link');
    if (p.key_url) { link.textContent = 'Conseguir una clave'; link.href = p.key_url; link.hidden = false; }
    else { link.hidden = true; }
    $('api-key').placeholder = p.needs_key ? 'Pega aquí tu clave' : 'Opcional';
    if (key === 'custom') $('api-base').closest('details').open = true;
    $('api-models').innerHTML = '';
  };

  function formData() {
    return { id: editingId || '', preset: $('api-preset').value, name: $('api-name').value.trim(),
      base_url: $('api-base').value.trim(), model: $('api-model').value.trim() };
  }

  function clearApiErrors() {
    ['api-key', 'api-model', 'api-base'].forEach(id => { $(id).removeAttribute('aria-invalid'); $(id + '-err').textContent = ''; });
  }

  function showApiError(r) {
    const map = { api_key: 'api-key', model: 'api-model', base_url: 'api-base' };
    const id = map[r.field];
    if (id) {
      $(id).setAttribute('aria-invalid', 'true');
      $(id + '-err').textContent = r.message;
      if (id === 'api-base') $('api-base').closest('details').open = true;
      apiStatus('Revisa el campo marcado en rojo.', 'err');   // el detalle ya está bajo el campo
      return;
    }
    apiStatus(r.message, 'err');
  }

  window.loadApiModels = function (btn) {
    if (!hasApi('list_api_models')) return;
    clearApiErrors();
    btn.disabled = true;
    apiStatus('Cargando modelos…', 'busy');
    Promise.resolve(api().list_api_models(formData(), $('api-key').value.trim())).then(r => {
      btn.disabled = false;
      if (!r || !r.ok) { showApiError(r || { message: 'Sin respuesta.' }); return; }
      $('api-models').innerHTML = r.models.map(m => `<option value="${escHtml(m)}">`).join('');
      apiStatus(`${r.models.length} modelos disponibles: escribe o elige uno en el campo «Modelo».`, 'ok');
      $('api-model').focus();
    });
  };

  window.saveApi = function (verify) {
    if (!hasApi('save_ai_api')) { apiStatus('Solo disponible en la aplicación de escritorio.', 'err'); return; }
    clearApiErrors();
    const btn = $('api-save');
    btn.disabled = true;
    apiStatus('Probando la API…', 'busy');
    Promise.resolve(api().save_ai_api(formData(), $('api-key').value.trim(), !!verify)).then(r => {
      btn.disabled = false;
      if (!r) return;
      if (r.state) renderAiState(r.state);
      if (!r.ok) { showApiError(r); return; }
      apiStatus(r.message, 'ok');
      resetApiForm(true);
    });
  };

  window.resetApiForm = function (keepStatus) {
    editingId = '';
    $('api-form-title').textContent = 'Añadir una API';
    $('api-key').value = ''; $('api-model').value = ''; $('api-name').value = '';
    $('api-save').textContent = 'Probar y guardar';
    clearApiErrors();
    if (!keepStatus) apiStatus('');
    onApiPreset($('api-preset').value);
  };

  function editApi(id) {
    const p = aiState.profiles.find(x => x.id === id);
    if (!p) return;
    editingId = id;
    $('api-form-title').textContent = 'Editar ' + p.name;
    $('api-preset').value = p.preset;
    onApiPreset(p.preset);
    $('api-name').value = p.name; $('api-model').value = p.model; $('api-base').value = p.base_url;
    $('api-key').value = '';
    $('api-key').placeholder = p.has_key ? '•••••• guardada (déjala vacía para no cambiarla)' : 'Pega aquí tu clave';
    $('api-save').textContent = 'Probar y guardar cambios';
    $('api-name').focus();
  }

  const armedDel = {};
  function onApiListClick(e) {
    const el = e.target.closest('[data-act]');
    if (!el) return;
    const id = el.dataset.id;
    if (el.dataset.act === 'use') {
      if (hasApi('set_active_ai_api')) Promise.resolve(api().set_active_ai_api(id)).then(renderAiState);
    } else if (el.dataset.act === 'edit') {
      editApi(id);
    } else if (el.dataset.act === 'del') {
      if (!armedDel[id]) {
        armedDel[id] = setTimeout(() => { delete armedDel[id]; el.textContent = 'Quitar'; }, 3000);
        el.textContent = '¿Seguro?';
        return;
      }
      clearTimeout(armedDel[id]); delete armedDel[id];
      if (hasApi('delete_ai_api')) Promise.resolve(api().delete_ai_api(id)).then(st => { renderAiState(st); if (editingId === id) resetApiForm(); });
    }
  }

  /* Brillo: el filtro solo se aplica si el usuario lo cambia (rendimiento). */
  function syncBrightness() {
    const v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--hud-brightness')) || 1;
    document.body.classList.toggle('dimmed', Math.abs(v - 1) > 0.01);
  }

  function init() {
    // Estado inicial mientras llega el real del backend.
    window.renderModules([
      { id: 'moodle', label: 'Moodle', state: 'off', detail: '…' },
      { id: 'mail', label: 'Correo', state: 'off', detail: '…' },
      { id: 'phone', label: 'Teléfono y puente móvil', state: 'off', detail: '…' },
      { id: 'agenda', label: 'Agenda', state: 'off', detail: '…' },
      { id: 'ai', label: 'IA local (Ollama)', state: 'off', detail: '…' },
      { id: 'games', label: 'Steam / Epic Games', state: 'off', detail: '…' },
    ]);
    $('modules-list').addEventListener('click', e => {
      const row = e.target.closest('.mod-row');
      if (row && MODULE_ACTIONS[row.dataset.id]) MODULE_ACTIONS[row.dataset.id]();
    });
    if (hasApi('get_modules_status')) Promise.resolve(api().get_modules_status()).then(window.renderModules);
    document.querySelectorAll('.ai-mode').forEach(b => b.addEventListener('click', () => setAiMode(b.dataset.mode)));
    const al = $('api-list');
    if (al) { al.addEventListener('click', onApiListClick); al.addEventListener('change', onApiListClick); }
    if (hasApi('get_ai_state')) Promise.resolve(api().get_ai_state()).then(renderAiState);
    syncBrightness();
    new MutationObserver(syncBrightness).observe(document.documentElement, { attributes: true, attributeFilter: ['style'] });
    if (hasApi('app_version')) Promise.resolve(api().app_version()).then(v => { const el = $('app-version'); if (el && v) el.textContent = 'Versión ' + v; });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
