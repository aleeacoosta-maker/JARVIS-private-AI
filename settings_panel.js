/* ==========================================================================
   Panel de ajustes ⚙ de JARVIS
   - Todos los controles se guardan al instante (sin botón "Guardar").
   - Controles con data-setting="clave"  -> api().set_setting(clave, valor)
   - Controles con data-voice="clave"    -> api().set_voice_settings({clave: valor})
   - Etiquetas <b data-val="clave"> muestran el valor actual; data-val="voice.clave" para la voz.
   Depende de hud.html: api(), escHtml(), openModal(), closeModals(), highlightProvider().
   ========================================================================== */
(function () {
  'use strict';

  const TABS = ['voice', 'assistant', 'audio', 'custom', 'system'];
  const $ = id => document.getElementById(id);
  const hasApi = fn => { try { return !!(api() && api()[fn]); } catch (e) { return false; } };
  const timers = {};
  const armed = {};
  let state = null;           // último estado recibido del backend
  let voiceState = null;
  let edgeCatalog = [];

  /* ------------------------------ utilidades ------------------------------ */
  function debounce(key, fn, ms) {
    clearTimeout(timers[key]);
    timers[key] = setTimeout(fn, ms === undefined ? 220 : ms);
  }

  function say(id, text, kind) {
    const el = $(id);
    if (!el) return;
    el.textContent = text || '';
    el.className = 'sp-msg' + (kind ? ' ' + kind : '');
  }

  /** Pulsación doble de confirmación sin usar diálogos del navegador. */
  function confirmTwice(btn, key, armedText, action) {
    if (armed[key]) {
      clearTimeout(armed[key].t);
      btn.textContent = armed[key].orig;
      btn.classList.remove('armed');
      delete armed[key];
      action();
      return;
    }
    armed[key] = { orig: btn.textContent, t: setTimeout(() => {
      btn.textContent = armed[key] ? armed[key].orig : btn.textContent;
      btn.classList.remove('armed');
      delete armed[key];
    }, 3000) };
    btn.textContent = armedText;
    btn.classList.add('armed');
  }

  function formatValue(el, v) {
    const dec = parseInt(el.dataset.dec || '0', 10);
    let txt = Number(v).toFixed(dec);
    if (el.dataset.sign === '1' && Number(v) > 0) txt = '+' + txt;
    return txt + (el.dataset.unit || '');
  }

  function scaleOf(el) { return parseFloat(el.dataset.scale || '1') || 1; }

  function readEl(el) {
    if (el.type === 'checkbox') return el.checked;
    if (el.type === 'range' || el.type === 'number') {
      const n = parseFloat(el.value);
      return isNaN(n) ? 0 : n * scaleOf(el);
    }
    return el.value;
  }

  function writeEl(el, v) {
    if (el.type === 'checkbox') el.checked = !!v;
    else if (el.type === 'range' || el.type === 'number') el.value = (Number(v) / scaleOf(el));
    else el.value = v === null || v === undefined ? '' : v;
  }

  function refreshLabel(key, el, raw) {
    document.querySelectorAll('[data-val="' + key + '"]').forEach(lbl => {
      const src = el || document.querySelector('[data-setting="' + key + '"], [data-voice="' + key.replace(/^voice\./, '') + '"]');
      if (!src) return;
      lbl.textContent = formatValue(src, raw / scaleOf(src));
    });
  }

  function applyCss(el, v) {
    if (el.dataset.css) document.documentElement.style.setProperty(el.dataset.css, v);
  }

  /* ----------------------- ajustes generales (data-setting) ----------------------- */
  function onSettingInput(el) {
    const key = el.dataset.setting;
    const val = readEl(el);
    refreshLabel(key, el, val);
    applyCss(el, val);
    const live = el.type === 'range';
    debounce('s:' + key, () => saveSetting(key, val, el), live ? 220 : 0);
  }

  function saveSetting(key, val, el) {
    if (!hasApi('set_setting')) return;
    Promise.resolve(api().set_setting(key, val)).then(res => {
      if (!res || !res.ok) return;
      if (state && state.values) state.values[key] = res.value;
      if (res.restart) {
        const note = $('sp-restart-note');
        if (note) note.classList.add('show');
      }
      if (key === 'ai_provider' && typeof highlightProvider === 'function') highlightProvider(res.value);
      if (key === 'weather_city' && $('city-current')) $('city-current').textContent = res.value;
      // Si el backend corrigió el valor (p. ej. nombre vacío), lo reflejamos.
      if (el && el.type !== 'range' && document.activeElement !== el) writeEl(el, res.value);
    }).catch(() => {});
  }

  /* ----------------------------- voz (data-voice) ----------------------------- */
  function onVoiceInput(el) {
    const key = el.dataset.voice;
    const val = readEl(el);
    refreshLabel('voice.' + key, el, val);
    debounce('v:' + key, () => saveVoice({ [key]: val }), el.type === 'range' ? 220 : 0);
  }

  function saveVoice(patch) {
    if (!hasApi('set_voice_settings')) return Promise.resolve(null);
    return Promise.resolve(api().set_voice_settings(patch)).then(v => {
      if (v) { voiceState = v; renderVoice(v, false); }
      return v;
    }).catch(() => null);
  }

  function activeProfile(v) {
    return (v.profiles || []).find(p => p.id === v.active) || {};
  }

  function glyphFor(p) {
    if (p.gender === 'female') return '♀';
    if (p.gender === 'male') return '♂';
    if (p.gender === 'robot') return '⌬';
    return '♪';
  }

  function renderVoice(v, rebuildCards) {
    if (!v) return;
    voiceState = v;
    window.__voiceCfg = v;                       // lo usa speakBrowser() en modo navegador
    document.querySelectorAll('[data-voice]').forEach(el => {
      const key = el.dataset.voice;
      if (!(key in v)) return;
      if (document.activeElement !== el) writeEl(el, v[key]);
      refreshLabel('voice.' + key, el, v[key]);
    });
    const ap = activeProfile(v);
    const robotRow = $('voice-robot-row');
    if (robotRow) robotRow.classList.toggle('sp-disabled', ap.fx !== 'robot');
    const pitchRow = $('voice-pitch-row');
    if (pitchRow) pitchRow.classList.toggle('sp-disabled', ap.engine === 'piper');
    const caps = v.capabilities || {};
    const hint = $('piper-hint');
    if (hint) {
      hint.textContent = caps.piper === false
        ? 'Para reproducir voces Piper instala el motor una vez: pip install piper-tts'
        : '';
    }
    if (rebuildCards !== false) renderVoiceCards(v);
  }

  function renderVoiceCards(v) {
    const box = $('voice-cards');
    if (!box) return;
    box.innerHTML = (v.profiles || []).map(p => {
      const active = p.id === v.active;
      const tools = p.builtin ? '' :
        '<div class="vc-tools"><button type="button" data-act="rename" title="Renombrar" aria-label="Renombrar voz">✎</button>' +
        '<button type="button" class="danger" data-act="delete" title="Eliminar" aria-label="Eliminar voz">✕</button></div>';
      return '<div class="voice-card' + (active ? ' active' : '') + '" role="radio" aria-checked="' + active +
        '" tabindex="0" data-id="' + escHtml(p.id) + '">' +
        '<div class="vc-glyph" aria-hidden="true">' + glyphFor(p) + '</div>' +
        '<div class="vc-body"><b>' + escHtml(p.name) + '</b><span>' + escHtml(p.desc || '') + '</span></div>' +
        tools + '<span class="vc-tag">ACTIVA</span></div>';
    }).join('');
  }

  function onCardClick(ev) {
    const card = ev.target.closest('.voice-card');
    if (!card) return;
    const id = card.dataset.id;
    const act = ev.target.closest('[data-act]');
    if (act && act.dataset.act === 'delete') {
      confirmTwice(act, 'del:' + id, '¿Seguro?', () => deleteVoice(id));
      return;
    }
    if (act && act.dataset.act === 'rename') { startRename(card, id); return; }
    if (ev.target.closest('input')) return;
    selectVoice(id);
  }

  function onCardKey(ev) {
    if (ev.key !== 'Enter' && ev.key !== ' ') return;
    const card = ev.target.closest('.voice-card');
    if (!card || ev.target.closest('input,button')) return;
    ev.preventDefault();
    selectVoice(card.dataset.id);
  }

  function selectVoice(id) {
    saveVoice({ active: id }).then(v => {
      if (!v) return;
      const ap = activeProfile(v);
      say('voice-msg', 'Voz activa: ' + (ap.name || id), 'ok');
      testVoice('Hola, soy ' + (ap.name || 'JARVIS') + '.');
    });
  }

  function startRename(card, id) {
    const b = card.querySelector('.vc-body b');
    if (!b || card.querySelector('.vc-body input')) return;
    const inp = document.createElement('input');
    inp.type = 'text'; inp.value = b.textContent; inp.maxLength = 40;
    inp.setAttribute('aria-label', 'Nuevo nombre de la voz');
    b.replaceWith(inp);
    inp.focus(); inp.select();
    let done = false;
    const finish = save => {
      if (done) return; done = true;
      const name = inp.value.trim();
      if (save && name && hasApi('rename_voice')) {
        Promise.resolve(api().rename_voice(id, name)).then(r => { if (r && r.state) renderVoice(r.state); });
      } else if (voiceState) renderVoiceCards(voiceState);
    };
    inp.addEventListener('keydown', e => {
      if (e.key === 'Enter') finish(true);
      else if (e.key === 'Escape') { e.stopPropagation(); finish(false); }
    });
    inp.addEventListener('blur', () => finish(true));
  }

  function deleteVoice(id) {
    if (!hasApi('remove_voice')) return;
    Promise.resolve(api().remove_voice(id)).then(r => {
      if (r && r.state) { renderVoice(r.state); say('voice-msg', 'Voz eliminada.', 'ok'); }
    });
  }

  function testVoice(text) {
    if (!hasApi('test_voice')) {
      say('voice-msg', 'La prueba de voz solo está disponible en la aplicación de escritorio.', 'err');
      return;
    }
    const custom = typeof text === 'string' ? text : (($('voice-test-text') || {}).value || '');
    Promise.resolve(api().test_voice(custom)).then(r => {
      if (r && r.ok === false && r.error === 'muted') {
        say('voice-msg', 'JARVIS está silenciado: pulsa REACTIVATE para oír la voz.', 'err');
      }
    });
  }

  /* ------------------------------ importar voces ------------------------------ */
  function toggleVoiceImport() {
    const box = $('voice-import');
    if (box) box.classList.toggle('sp-hidden');
  }

  function finishImport(r, okText) {
    if (!r) { say('voice-msg', 'No hay conexión con la aplicación de escritorio.', 'err'); return; }
    if (r.cancelled) return;
    if (!r.ok) { say('voice-msg', r.error || 'No se pudo importar la voz.', 'err'); return; }
    if (r.state) renderVoice(r.state);
    say('voice-msg', (okText || 'Voz importada: ') + (r.profile ? r.profile.name : '') + (r.warning ? ' · ' + r.warning : ''),
      r.warning ? 'err' : 'ok');
    if (!r.warning) testVoice('Hola, así sueno ahora.');
  }

  function importPiper() {
    if (!hasApi('import_voice_dialog')) {
      say('voice-msg', 'Importar archivos solo está disponible en la aplicación de escritorio.', 'err');
      return;
    }
    say('voice-msg', 'Elige el archivo .onnx de la voz y, si puedes, su .json a la vez…');
    Promise.resolve(api().import_voice_dialog()).then(r => finishImport(r));
  }

  function loadEdgeCatalog() {
    if (!hasApi('list_edge_voices')) {
      say('voice-msg', 'El catálogo solo está disponible en la aplicación de escritorio.', 'err');
      return;
    }
    const onlyEs = ($('edge-lang-filter') || {}).value !== 'all';
    say('voice-msg', 'Descargando catálogo de voces…');
    Promise.resolve(api().list_edge_voices(onlyEs)).then(list => {
      edgeCatalog = Array.isArray(list) ? list : [];
      const sel = $('edge-catalog');
      if (!sel) return;
      if (!edgeCatalog.length) {
        sel.innerHTML = '<option value="">(sin catálogo)</option>';
        say('voice-msg', 'No se pudo cargar el catálogo. ¿Hay conexión a internet?', 'err');
        return;
      }
      sel.innerHTML = '<option value="">— elige una voz —</option>' + edgeCatalog.map((v, i) =>
        '<option value="' + i + '">' + escHtml(v.name + ' · ' + (v.gender === 'Female' ? 'Mujer' : v.gender === 'Male' ? 'Hombre' : v.gender)) + '</option>').join('');
      say('voice-msg', edgeCatalog.length + ' voces disponibles.', 'ok');
    }).catch(() => say('voice-msg', 'No se pudo cargar el catálogo.', 'err'));
  }

  function onCatalogPick(sel) {
    const v = edgeCatalog[parseInt(sel.value, 10)];
    if (!v) return;
    $('edge-voice-name').value = v.name;
    $('edge-voice-label').value = v.name.split('-').slice(2).join('-').replace(/Neural$/, '');
  }

  function importEdge() {
    const name = ($('edge-voice-name').value || '').trim();
    if (!name) { say('voice-msg', 'Elige una voz del catálogo o escribe su nombre.', 'err'); return; }
    if (!hasApi('import_edge_voice')) {
      say('voice-msg', 'Importar voces solo está disponible en la aplicación de escritorio.', 'err');
      return;
    }
    Promise.resolve(api().import_edge_voice(name, ($('edge-voice-label').value || '').trim()))
      .then(r => { finishImport(r); if (r && r.ok) { $('edge-voice-name').value = ''; $('edge-voice-label').value = ''; } });
  }

  /* ------------------------------ ciudad / tiempo ------------------------------ */
  function searchCity() {
    const q = ($('city-query').value || '').trim();
    const box = $('city-results');
    if (q.length < 2) { box.innerHTML = ''; return; }
    if (!hasApi('search_city')) { say('city-msg', 'La búsqueda solo está disponible en la aplicación de escritorio.', 'err'); return; }
    say('city-msg', 'Buscando…');
    Promise.resolve(api().search_city(q)).then(list => {
      list = Array.isArray(list) ? list : [];
      say('city-msg', list.length ? '' : 'Sin resultados.', list.length ? '' : 'err');
      box.innerHTML = list.map((c, i) =>
        '<button type="button" class="sp-city-item" data-i="' + i + '">' + escHtml(c.name) +
        '<small>' + escHtml([c.region, c.country].filter(Boolean).join(', ')) + '</small></button>').join('');
      box.__list = list;
    });
  }

  function pickCity(ev) {
    const b = ev.target.closest('.sp-city-item');
    const list = $('city-results').__list;
    if (!b || !list) return;
    const c = list[parseInt(b.dataset.i, 10)];
    if (!c) return;
    const label = c.name + (c.region && c.region !== c.name ? ' de ' + c.region : '');
    const set = (k, v) => { const el = document.querySelector('[data-setting="' + k + '"]'); if (el) writeEl(el, v); saveSetting(k, v, el); };
    set('weather_city', c.name);
    set('weather_lat', Math.round(c.lat * 10000) / 10000);
    set('weather_lon', Math.round(c.lon * 10000) / 10000);
    $('city-results').innerHTML = '';
    $('city-query').value = '';
    say('city-msg', 'Ciudad del tiempo: ' + label, 'ok');
  }

  /* ------------------------- copia de seguridad / reset ------------------------- */
  function exportSettings() {
    if (!hasApi('export_settings')) { say('backup-msg', 'Solo disponible en la aplicación de escritorio.', 'err'); return; }
    Promise.resolve(api().export_settings()).then(r => {
      if (!r || r.cancelled) return;
      say('backup-msg', r.ok ? 'Ajustes guardados en ' + r.path : (r.error || 'No se pudo exportar.'), r.ok ? 'ok' : 'err');
    });
  }

  function importSettings() {
    if (!hasApi('import_settings')) { say('backup-msg', 'Solo disponible en la aplicación de escritorio.', 'err'); return; }
    Promise.resolve(api().import_settings()).then(r => {
      if (!r || r.cancelled) return;
      if (r.ok && r.state) { applyFullState(r.state); say('backup-msg', 'Ajustes importados.', 'ok'); }
      else say('backup-msg', (r && r.error) || 'No se pudo importar.', 'err');
    });
  }

  function resetSettings(btn) {
    confirmTwice(btn, 'reset', 'Pulsa otra vez para confirmar', () => {
      if (!hasApi('reset_settings')) return;
      Promise.resolve(api().reset_settings()).then(r => {
        if (window.ThemeCustomizer) ThemeCustomizer.resetDefaults(false);
        if (r && r.ok && r.state) { applyFullState(r.state); say('backup-msg', 'Valores de fábrica restaurados.', 'ok'); }
      });
    });
  }

  /* ------------------------------ estado completo ------------------------------ */
  function applyFullState(s) {
    renderSettingsState(s);
    if (window.ThemeCustomizer && s.ui_customization) {
      ThemeCustomizer.loadInitial(s.ui_customization, cfg => {
        if (hasApi('save_ui_customization')) api().save_ui_customization(cfg);
      });
    }
  }

  window.renderSettingsState = function (s) {
    if (!s || !s.values) return;
    state = s;
    document.querySelectorAll('[data-setting]').forEach(el => {
      const key = el.dataset.setting;
      if (!(key in s.values)) return;
      if (document.activeElement !== el) writeEl(el, s.values[key]);
      refreshLabel(key, el, s.values[key]);
      applyCss(el, s.values[key]);
    });
    if (typeof highlightProvider === 'function') highlightProvider(s.values.ai_provider);
    const cityLbl = $('city-current');
    if (cityLbl) cityLbl.textContent = s.values.weather_city || '';
    renderVoice(s.voice);
    renderSubjects(s.subjects);
  };

  function renderSubjects(list) {
    list = Array.isArray(list) ? list : [];
    const inp = $('sp-subjects');
    if (inp && document.activeElement !== inp) inp.value = list.join(', ');
    const sel = $('nt-subj');
    if (sel) {
      const cur = sel.value;
      sel.innerHTML = '<option value="">Sin asignatura</option>' + list.map(x => '<option value="' + escHtml(x) + '">' + escHtml(x) + '</option>').join('');
      sel.value = list.includes(cur) ? cur : '';
    }
  }

  window.saveSubjects = function (text) {
    if (!hasApi('set_subjects')) return;
    Promise.resolve(api().set_subjects(text)).then(r => { if (r && r.ok) renderSubjects(r.subjects); });
  };

  window.switchSettingsTab = function (tabKey) {
    TABS.forEach(k => {
      const p = $('stab-' + k);
      const b = $('stab-btn-' + k);
      if (p) p.classList.toggle('active', k === tabKey);
      if (b) { b.classList.toggle('active', k === tabKey); b.setAttribute('aria-selected', k === tabKey); }
    });
    if (tabKey === 'audio' && typeof refreshMicrophonesList === 'function') refreshMicrophonesList();
  };

  window.clearConversationMemory = function (btn) {
    confirmTwice(btn, 'mem', '¿Seguro?', () => {
      if (!hasApi('clear_conversation')) return;
      Promise.resolve(api().clear_conversation()).then(renderMemStats);
    });
  };

  function renderMemStats(st) {
    const el = $('mem-stats');
    if (!el || !st) return;
    el.textContent = st.messages ? `${st.messages} mensajes · ${st.minutes} min · resumen de ${st.summary_chars} caracteres` : 'Conversación vacía';
  }

  window.spOnOpen = function () {
    if (hasApi('get_settings')) Promise.resolve(api().get_settings()).then(s => { if (s) renderSettingsState(s); });
    if (hasApi('conversation_stats')) Promise.resolve(api().conversation_stats()).then(renderMemStats);
  };

  /** Ajusta SpeechSynthesis (modo navegador) a la voz y parámetros elegidos en Ajustes. */
  window.spApplyBrowserVoice = function (utt, voices) {
    const v = window.__voiceCfg;
    if (!v) return false;
    if (v.enabled === false) return true;        // true = no hablar
    const ap = activeProfile(v);
    utt.rate = Math.max(0.5, Math.min(2, 1 + (v.rate || 0) / 100));
    utt.pitch = Math.max(0, Math.min(2, 1 + (v.pitch || 0) / 60));
    utt.volume = Math.max(0, Math.min(1, (v.volume === undefined ? 100 : v.volume) / 100));
    const es = voices.filter(x => /^es/i.test(x.lang));
    const female = /elvira|helena|laura|monica|m[oó]nica|paulina|sabina|female|mujer/i;
    const male = /alvaro|álvaro|jorge|pablo|diego|male|hombre/i;
    let pick = null;
    if (ap.gender === 'female') pick = es.find(x => female.test(x.name));
    else if (ap.gender === 'male' || ap.gender === 'robot') pick = es.find(x => male.test(x.name));
    if (ap.gender === 'robot') { utt.pitch = 0.15; utt.rate = Math.max(0.5, utt.rate * 0.92); }
    if (pick) utt.voice = pick;
    return false;
  };

  /* --------------------------------- arranque --------------------------------- */
  function init() {
    document.querySelectorAll('[data-setting]').forEach(el => {
      el.addEventListener(el.type === 'range' ? 'input' : 'change', () => onSettingInput(el));
    });
    document.querySelectorAll('[data-voice]').forEach(el => {
      el.addEventListener(el.type === 'range' ? 'input' : 'change', () => onVoiceInput(el));
    });
    const cards = $('voice-cards');
    if (cards) { cards.addEventListener('click', onCardClick); cards.addEventListener('keydown', onCardKey); }
    const cr = $('city-results');
    if (cr) cr.addEventListener('click', pickCity);
    const cq = $('city-query');
    if (cq) cq.addEventListener('keydown', e => { if (e.key === 'Enter') searchCity(); });

    document.addEventListener('keydown', e => {
      const modal = $('modal-settings');
      if ((e.ctrlKey || e.metaKey) && e.key === ',') {
        e.preventDefault();
        if (modal && modal.classList.contains('open')) closeModals(); else openModal('settings');
      } else if (e.key === 'Escape' && modal && modal.classList.contains('open')) {
        closeModals();
      }
    });
    // Estado inicial mínimo para que las tarjetas de voz existan aunque el backend tarde.
    renderVoice({
      enabled: true, active: 'male', rate: 0, pitch: 0, volume: 100, robot_intensity: 70, custom: [],
      profiles: [
        { id: 'female', name: 'Mujer', desc: 'Elvira · español de España, natural y cálida', gender: 'female', builtin: true, engine: 'edge' },
        { id: 'male', name: 'Hombre', desc: 'Álvaro · español de España, grave y sereno', gender: 'male', builtin: true, engine: 'edge' },
        { id: 'robot', name: 'Robot', desc: 'Voz sintética metálica (efecto en tiempo real)', gender: 'robot', fx: 'robot', builtin: true, engine: 'edge' }
      ]
    });
  }

  Object.assign(window, {
    testVoice: () => testVoice(),
    toggleVoiceImport, importPiperVoice: importPiper, loadEdgeCatalog,
    onEdgeCatalogPick: onCatalogPick, importEdgeVoice: importEdge,
    searchCity, exportSettings, importSettings, resetSettings
  });

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
