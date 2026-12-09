/* ==========================================================================
   Cuentas de JARVIS: Moodle, correo y teléfono + indicador de estado de voz.
   Las contraseñas NUNCA llegan a esta página: el backend solo dice si hay una guardada.
   Depende de hud.html: api(), escHtml(), openModal(), closeModals().
   ========================================================================== */
(function () {
  'use strict';

  const $ = id => document.getElementById(id);
  const hasApi = fn => { try { return !!(api() && api()[fn]); } catch (e) { return false; } };
  const EYE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  const EYE_OFF = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 19c-6.4 0-10-7-10-7a18.5 18.5 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c6.4 0 10 7 10 7a18.5 18.5 0 0 1-2.16 3.19"/><path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/><path d="M1 1l22 22"/></svg>';
  const DESKTOP_ONLY = 'Solo disponible en la aplicación de escritorio de JARVIS.';
  let mailCfg = null;
  let moodleCfg = null;
  const armed = {};

  /* --------------------------- utilidades --------------------------- */
  window.toggleEye = function (inputId, btn) {
    const inp = $(inputId);
    if (!inp) return;
    const show = inp.type === 'password';
    inp.type = show ? 'text' : 'password';
    btn.innerHTML = show ? EYE_OFF : EYE;
    btn.setAttribute('aria-pressed', String(show));
    btn.setAttribute('aria-label', show ? 'Ocultar contraseña' : 'Mostrar contraseña');
  };

  function status(id, text, kind) {
    const el = $(id);
    if (!el) return;
    el.textContent = text || '';
    el.className = 'acc-status' + (kind ? ' ' + kind : '');
  }

  function clearErrors(form) {
    form.querySelectorAll('[aria-invalid]').forEach(el => el.removeAttribute('aria-invalid'));
    form.querySelectorAll('.acc-err').forEach(el => { el.textContent = ''; });
  }

  function fieldError(inputId, errId, msg) {
    const inp = $(inputId);
    const err = $(errId);
    if (inp) { inp.setAttribute('aria-invalid', 'true'); inp.focus(); }
    if (err) err.textContent = msg;
  }

  function twoClick(btn, key, label, fn) {
    if (armed[key]) { clearTimeout(armed[key].t); btn.textContent = armed[key].orig; btn.classList.remove('armed'); delete armed[key]; fn(); return; }
    armed[key] = { orig: btn.textContent, t: setTimeout(() => { if (armed[key]) { btn.textContent = armed[key].orig; btn.classList.remove('armed'); delete armed[key]; } }, 3000) };
    btn.textContent = label; btn.classList.add('armed');
  }

  function busy(btn, on) {
    if (!btn) return;
    btn.disabled = !!on;
    btn.setAttribute('aria-busy', on ? 'true' : 'false');
  }

  function fmtDate(iso) {
    if (!iso) return 'sin fecha';
    const d = new Date(iso + 'T00:00:00');
    return isNaN(d) ? iso : d.toLocaleDateString('es-ES', { weekday: 'short', day: 'numeric', month: 'short' });
  }

  function fmtAgo(ts) {
    if (!ts) return 'Nunca sincronizado';
    const mins = Math.round((Date.now() / 1000 - ts) / 60);
    return mins < 1 ? 'Sincronizado ahora' : mins < 60 ? `Hace ${mins} min` : `Hace ${Math.round(mins / 60)} h`;
  }

  /* ------------------------------ Moodle ------------------------------ */
  function renderMoodleCfg(c) {
    if (!c) return;
    moodleCfg = c;
    const typing = document.activeElement && document.activeElement.closest && document.activeElement.closest('#mdl-form');
    if (!typing) {
      $('mdl-url').value = c.moodle_url || '';
      $('mdl-user').value = c.moodle_user || '';
      $('mdl-pass').value = '';
    }
    $('mdl-pass').placeholder = c.has_moodle_password ? '•••••••• guardada (déjala vacía para no cambiarla)' : 'Contraseña de Moodle';
    $('mdl-pass-hint').textContent = c.has_moodle_password ? 'Hay una contraseña guardada de forma segura.' : '';
    $('mdl-forget').classList.toggle('sp-hidden', !c.has_moodle_password);
    if (c.secret_backend) $('mdl-backend').textContent = c.secret_backend.toLowerCase();
    const badge = $('mdl-badge');
    const ls = c.last_sync || {};
    if (!c.moodle_url) { badge.textContent = 'Sin vincular'; badge.className = 'acc-badge'; }
    else if (ls.ok === false) { badge.textContent = 'Error'; badge.className = 'acc-badge warn'; }
    else { badge.textContent = 'Vinculada'; badge.className = 'acc-badge ok'; }
    $('mdl-last-sync').textContent = ls.ts ? fmtAgo(ls.ts) + (ls.ok === false ? ' · con error' : '') : '';
    const hb = $('st-moodle');
    if (hb) { hb.textContent = c.moodle_url ? (ls.ok === false ? 'Error ●' : 'Linked ●') : 'Setup ●'; hb.className = c.moodle_url && ls.ok !== false ? 'badge-on' : 'badge-off'; }
  }

  function renderMoodleOverview(ov) {
    if (!ov) return;
    const tasks = ov.tasks || [];
    $('mdl-tasks').innerHTML = tasks.length ? tasks.map((t, i) => {
      const d = t.days_left;
      const cls = d === null || d === undefined ? '' : d < 0 ? 'late' : d <= 3 ? 'soon' : '';
      const lbl = d === null || d === undefined ? 'Sin fecha' : d < 0 ? `Vencida (${-d} d)` : d === 0 ? 'Hoy' : d === 1 ? 'Mañana' : `En ${d} días`;
      return `<div class="acc-item"><b>${escHtml(t.title)}</b><span class="acc-due ${cls}">${lbl}</span>` +
        `<span>${escHtml(t.subject || 'Moodle')} · ${escHtml(fmtDate(t.due))}${t.time ? ' · ' + escHtml(t.time) : ''}</span>` +
        (t.url ? `<a data-task="${i}">Abrir</a>` : '<span></span>') + '</div>';
    }).join('') : `<div class="acc-empty">${ov.configured ? 'No tienes tareas pendientes en Moodle. 🎉' : 'Vincula tu cuenta para ver tus tareas y entregas.'}</div>`;
    $('mdl-tasks').__tasks = tasks;
    const notices = ov.notices || [];
    $('mdl-notices').innerHTML = notices.length ? notices.map((n, i) =>
      `<div class="acc-item"><b>${escHtml(n.title)}</b><span>${escHtml(n.date || '')}</span>` +
      `<span>${escHtml(n.subject || 'Campus')}${n.author ? ' · ' + escHtml(n.author) : ''}</span>` +
      (n.url ? `<a data-notice="${i}">Abrir</a>` : '<span></span>') +
      (n.body ? `<p>${escHtml(n.body)}</p>` : '') + '</div>').join('')
      : '<div class="acc-empty">Sin avisos descargados.</div>';
    $('mdl-notices').__notices = notices;
    if (ov.last_sync) renderMoodleCfg(Object.assign({}, moodleCfg || {}, { last_sync: ov.last_sync }));
  }

  function openLink(url) {
    if (!url) return;
    if (hasApi('open_channel')) api().open_channel(url); else window.open(url, '_blank', 'noopener');
  }

  function moodleFieldMap(field) {
    return { url: ['mdl-url', 'mdl-url-err'], user: ['mdl-user', 'mdl-user-err'], password: ['mdl-pass', 'mdl-pass-err'] }[field];
  }

  function validateMoodleForm() {
    const form = $('mdl-form');
    clearErrors(form);
    const url = $('mdl-url').value.trim();
    const user = $('mdl-user').value.trim();
    const pass = $('mdl-pass').value;
    const isIcal = /export_execute\.php|\.ics(\?|$)|ical/i.test(url);
    if (!url) { fieldError('mdl-url', 'mdl-url-err', 'Escribe la dirección de tu Moodle.'); return null; }
    if (/\s/.test(url) || !/^(https?:\/\/)?[^\s\/]+\.[^\s\/]+/i.test(url)) { fieldError('mdl-url', 'mdl-url-err', 'La URL no es válida. Ejemplo: https://campus.tucentro.es'); return null; }
    if (!isIcal) {
      if (!user) { fieldError('mdl-user', 'mdl-user-err', 'Escribe tu usuario o correo de Moodle.'); return null; }
      const keepStored = moodleCfg && moodleCfg.has_moodle_password && user === moodleCfg.moodle_user;
      if (!pass && !keepStored) { fieldError('mdl-pass', 'mdl-pass-err', 'Escribe tu contraseña de Moodle.'); return null; }
    }
    return { url, user, pass };
  }

  function showMoodleResult(r) {
    $('mdl-force').classList.toggle('sp-hidden', !(r && r.can_force));
    if (!r) { status('mdl-status', 'No hay respuesta de JARVIS.', 'err'); return; }
    if (r.state) renderMoodleCfg(r.state);
    if (!r.ok) {
      const m = moodleFieldMap(r.field);
      if (m) fieldError(m[0], m[1], r.message);
      status('mdl-status', r.message, 'err');
      return false;
    }
    return true;
  }

  window.testMoodleAccount = function () {
    const f = validateMoodleForm();
    if (!f) return;
    if (!hasApi('test_moodle_account')) { status('mdl-status', DESKTOP_ONLY, 'err'); return; }
    status('mdl-status', 'Comprobando la conexión con Moodle…', 'busy');
    Promise.resolve(api().test_moodle_account(f.url, f.user, f.pass)).then(r => {
      if (showMoodleResult(r)) status('mdl-status', r.message + ' (aún no se ha guardado)', 'ok');
    });
  };

  window.saveMoodleAccount = function (force) {
    const f = validateMoodleForm();
    if (!f) return;
    if (!hasApi('save_moodle_account')) { status('mdl-status', DESKTOP_ONLY, 'err'); return; }
    const btn = $('mdl-save');
    busy(btn, true);
    status('mdl-status', 'Verificando la cuenta y sincronizando tareas… puede tardar unos segundos.', 'busy');
    Promise.resolve(api().save_moodle_account(f.url, f.user, f.pass, !!force)).then(r => {
      busy(btn, false);
      if (!showMoodleResult(r)) return;
      $('mdl-pass').value = '';
      const syncTxt = r.sync_ok ? r.sync_message : 'pero la sincronización falló: ' + r.sync_message;
      status('mdl-status', `${r.message} ${syncTxt}`, r.sync_ok ? 'ok' : 'err');
      renderMoodleOverview(r.overview);
    }).catch(() => { busy(btn, false); status('mdl-status', 'Error inesperado al guardar.', 'err'); });
  };

  window.forgetMoodlePassword = function (btn) {
    twoClick(btn, 'mdl-forget', '¿Seguro?', () => {
      if (!hasApi('forget_moodle_password')) return;
      Promise.resolve(api().forget_moodle_password()).then(c => { renderMoodleCfg(c); status('mdl-status', 'Contraseña eliminada del llavero.', 'ok'); });
    });
  };

  window.syncMoodleNow = function (btn) {
    if (!hasApi('sync_moodle_now')) { status('mdl-status', DESKTOP_ONLY, 'err'); return; }
    busy(btn, true);
    status('mdl-status', 'Sincronizando con Moodle…', 'busy');
    Promise.resolve(api().sync_moodle_now()).then(r => {
      busy(btn, false);
      if (!r) return;
      status('mdl-status', r.message, r.ok ? 'ok' : 'err');
      if (r.state) renderMoodleCfg(r.state);
      renderMoodleOverview(r.overview);
    });
  };

  window.speakMoodleSummary = function () {
    if (!hasApi('speak_moodle_summary')) { status('mdl-status', DESKTOP_ONLY, 'err'); return; }
    Promise.resolve(api().speak_moodle_summary()).then(t => { if (t) status('mdl-status', t, 'ok'); });
  };

  /* ------------------------------ Correo ------------------------------ */
  function renderMailCfg(c) {
    if (!c) return;
    mailCfg = c;
    const sel = $('mail-preset');
    if (c.presets && !sel.options.length) {
      sel.innerHTML = Object.entries(c.presets).map(([k, p]) => `<option value="${escHtml(k)}">${escHtml(p.label)}</option>`).join('');
    }
    const typing = document.activeElement && document.activeElement.closest && document.activeElement.closest('#mail-form');
    if (!typing) {
      sel.value = c.preset || 'custom';
      $('mail-mode').value = c.mail_mode || 'imap';
      $('mail-email').value = c.email || '';
      $('mail-pass').value = '';
      $('mail-imap').value = c.imap_host || '';
      $('mail-imap-port').value = c.imap_port || 993;
      $('mail-smtp').value = c.smtp_host || '';
      $('mail-smtp-port').value = c.smtp_port || 465;
      showPresetNote(sel.value);
    }
    $('mail-pass').placeholder = c.has_password ? '•••••••• guardada (déjala vacía para no cambiarla)' : 'Contraseña del correo';
    $('mail-pass-hint').textContent = c.has_password && !c.has_own_password ? 'Usando la misma contraseña que Moodle (misma cuenta).' : '';
    $('mail-forget').classList.toggle('sp-hidden', !c.has_own_password);
    const ok = !!(c.email && (c.has_password || c.mail_mode === 'outlook'));
    $('mail-badge').textContent = ok ? 'Configurado' : 'Sin configurar';
    $('mail-badge').className = 'acc-badge' + (ok ? ' ok' : '');
    const sum = $('cm-mail-summary');
    if (sum) sum.textContent = c.email ? `${c.email}${ok ? '' : ' (falta contraseña)'}` : 'sin configurar';
    const hb = $('st-mail');
    if (hb) { hb.textContent = ok ? 'Ready ●' : 'Setup ●'; hb.className = ok ? 'badge-on' : 'badge-off'; }
  }

  function showPresetNote(key) {
    const p = mailCfg && mailCfg.presets ? mailCfg.presets[key] : null;
    $('mail-preset-note').textContent = p && p.note ? p.note : '';
  }

  window.applyMailPreset = function (key) {
    const p = mailCfg && mailCfg.presets ? mailCfg.presets[key] : null;
    if (p && key !== 'custom') {
      $('mail-imap').value = p.imap_host; $('mail-imap-port').value = p.imap_port;
      $('mail-smtp').value = p.smtp_host; $('mail-smtp-port').value = p.smtp_port;
      $('mail-mode').value = 'imap';
    } else {
      $('mail-advanced').open = true;
    }
    showPresetNote(key);
  };

  function validateMailForm() {
    const form = $('mail-form');
    clearErrors(form);
    const f = {
      email: $('mail-email').value.trim(), mode: $('mail-mode').value, preset: $('mail-preset').value,
      imap: $('mail-imap').value.trim(), imapPort: parseInt($('mail-imap-port').value || '993', 10),
      smtp: $('mail-smtp').value.trim(), smtpPort: parseInt($('mail-smtp-port').value || '465', 10),
      pass: $('mail-pass').value,
    };
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.email)) { fieldError('mail-email', 'mail-email-err', 'Escribe una dirección de correo válida.'); return null; }
    if (f.mode !== 'outlook') {
      if (!f.pass && !(mailCfg && mailCfg.has_password)) { fieldError('mail-pass', 'mail-pass-err', 'Escribe la contraseña (o contraseña de aplicación).'); return null; }
      if (!f.imap) { $('mail-advanced').open = true; fieldError('mail-imap', 'mail-host-err', 'Falta el servidor IMAP: elige tu proveedor o escríbelo.'); return null; }
      if (!(f.imapPort > 0 && f.imapPort < 65536)) { $('mail-advanced').open = true; fieldError('mail-imap-port', 'mail-host-err', 'Puerto IMAP no válido (normalmente 993).'); return null; }
      if (!(f.smtpPort > 0 && f.smtpPort < 65536)) { $('mail-advanced').open = true; fieldError('mail-smtp-port', 'mail-smtp-err', 'Puerto SMTP no válido (465 o 587).'); return null; }
    }
    return f;
  }

  const MAIL_FIELDS = {
    email: ['mail-email', 'mail-email-err'], password: ['mail-pass', 'mail-pass-err'], mode: ['mail-mode', 'mail-mode-err'],
    host: ['mail-imap', 'mail-host-err'], port: ['mail-imap-port', 'mail-host-err'],
    smtp_host: ['mail-smtp', 'mail-smtp-err'], smtp_port: ['mail-smtp-port', 'mail-smtp-err'],
  };

  window.saveMailAccount = function (verify) {
    const f = validateMailForm();
    if (!f) return;
    if (!hasApi('save_mail_account')) { status('mail-status', DESKTOP_ONLY, 'err'); return; }
    const btn = $('mail-save');
    busy(btn, true);
    status('mail-status', verify ? 'Probando lectura (IMAP) y envío (SMTP)…' : 'Guardando…', 'busy');
    Promise.resolve(api().save_mail_account(f.email, f.mode, f.preset, f.imap, f.imapPort, f.smtp, f.smtpPort, f.pass, !!verify)).then(r => {
      busy(btn, false);
      if (!r) { status('mail-status', 'No hay respuesta de JARVIS.', 'err'); return; }
      if (r.state) renderMailCfg(r.state);
      if (!r.ok) {
        const m = MAIL_FIELDS[r.field];
        if (m) { if (/host|port/.test(r.field)) $('mail-advanced').open = true; fieldError(m[0], m[1], r.message); }
        status('mail-status', r.message, 'err');
        return;
      }
      $('mail-pass').value = '';
      status('mail-status', r.message, 'ok');
    }).catch(() => { busy(btn, false); status('mail-status', 'Error inesperado al guardar.', 'err'); });
  };

  window.forgetMailPassword = function (btn) {
    twoClick(btn, 'mail-forget', '¿Seguro?', () => {
      if (!hasApi('forget_mail_password')) return;
      Promise.resolve(api().forget_mail_password()).then(c => { renderMailCfg(c); status('mail-status', 'Contraseña eliminada del llavero.', 'ok'); });
    });
  };

  /* Llamado por el backend (evento accounts_config): ya no trae contraseñas. */
  window.renderAccountsConfig = function (cfg) {
    if (!cfg) return;
    renderMoodleCfg(cfg);
    renderMailCfg(cfg);
  };
  window.renderConnectionTestResult = function (res) {
    if (res) status('mdl-status', res.message || '', res.ok ? 'ok' : 'err');
  };

  /* ---------------------- indicador de estado de voz ---------------------- */
  const VOICE_LABEL = { idle: 'En espera', listening: 'Escuchando', processing: 'Procesando', speaking: 'Hablando' };
  window.setVoiceState = function (st) {
    const el = $('voice-state');
    if (!el || !VOICE_LABEL[st]) return;
    el.dataset.state = st;
    el.querySelector('span').textContent = VOICE_LABEL[st];
    el.setAttribute('aria-label', 'Estado de voz: ' + VOICE_LABEL[st]);
  };

  /* -------------------------------- arranque -------------------------------- */
  function init() {
    document.querySelectorAll('.acc-eye').forEach(b => { if (!b.innerHTML.trim()) b.innerHTML = EYE; });
    const core = $('core-status');
    if (core && !$('voice-state')) {
      const chip = document.createElement('div');
      chip.id = 'voice-state';
      chip.className = 'voice-state';
      chip.dataset.state = 'idle';
      chip.setAttribute('role', 'status');
      chip.setAttribute('aria-live', 'polite');
      chip.innerHTML = '<i></i><span>En espera</span>';
      core.insertAdjacentElement('afterend', chip);
    }
    $('mdl-tasks').addEventListener('click', e => { const a = e.target.closest('[data-task]'); if (a) openLink(($('mdl-tasks').__tasks || [])[+a.dataset.task].url); });
    $('mdl-notices').addEventListener('click', e => { const a = e.target.closest('[data-notice]'); if (a) openLink(($('mdl-notices').__notices || [])[+a.dataset.notice].url); });

    const origOpen = window.openModal;
    window.openModal = function (name) {
      origOpen(name);
      if (name === 'accounts') {
        status('mdl-status', '');
        if (hasApi('get_moodle_account')) Promise.resolve(api().get_moodle_account()).then(renderMoodleCfg);
        if (hasApi('get_moodle_overview')) Promise.resolve(api().get_moodle_overview()).then(renderMoodleOverview);
      }
      if (name === 'mail') {
        status('mail-status', '');
        if (hasApi('get_mail_account')) Promise.resolve(api().get_mail_account()).then(renderMailCfg);
      }
    };
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
