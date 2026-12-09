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
    if (hasApi('app_version')) Promise.resolve(api().app_version()).then(v => { const el = $('app-version'); if (el && v) el.textContent = 'Versión ' + v; });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
