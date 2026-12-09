/**
 * Motor Modular de Personalización UI (ThemeCustomizer)
 * Gestiona temas, paleta + color picker accesible (WCAG 2.1), geometría, superficies,
 * tipografía, densidad, presets rápidos y persistencia automática en localStorage + Backend.
 */
(function (global) {
  'use strict';

  const STORAGE_KEY = 'jarvis_ui_customization_v1';

  const DEFAULT_CONFIG = Object.freeze({
    mode: 'dark',          // 'light' | 'dark' | 'auto'
    accent: '#22d3ee',     // HEX #RRGGBB
    contrast: 'normal',    // 'normal' | 'high'
    radius: 'soft',        // 'square' | 'soft' | 'rounded' | 'pill'
    surface: 'glass',      // 'flat' | 'elevated' | 'glass'
    fontFamily: 'sans',    // 'sans' | 'serif' | 'mono'
    fontSize: 'normal',    // 'small' | 'normal' | 'large'
    density: 'comfortable',// 'compact' | 'comfortable' | 'spacious'
    preset: 'night_focus'  // identificador activo o 'custom'
  });

  const PRESETS = Object.freeze({
    night_focus: {
      label: 'Enfoque nocturno',
      desc: 'Oscuro táctico · Cian · Cristal',
      config: {
        mode: 'dark',
        accent: '#22d3ee',
        contrast: 'normal',
        radius: 'soft',
        surface: 'glass',
        fontFamily: 'sans',
        fontSize: 'normal',
        density: 'comfortable',
        preset: 'night_focus'
      }
    },
    minimalist: {
      label: 'Minimalista',
      desc: 'Claro limpio · Pizarra · Plano',
      config: {
        mode: 'light',
        accent: '#0f172a',
        contrast: 'normal',
        radius: 'soft',
        surface: 'flat',
        fontFamily: 'sans',
        fontSize: 'normal',
        density: 'spacious',
        preset: 'minimalist'
      }
    },
    corporate: {
      label: 'Corporativo',
      desc: 'Claro ejecutivo · Azul · Elevado',
      config: {
        mode: 'light',
        accent: '#0284c7',
        contrast: 'normal',
        radius: 'soft',
        surface: 'elevated',
        fontFamily: 'sans',
        fontSize: 'normal',
        density: 'comfortable',
        preset: 'corporate'
      }
    },
    creative: {
      label: 'Creativo',
      desc: 'Oscuro vibrante · Violeta · Píldora',
      config: {
        mode: 'dark',
        accent: '#8b5cf6',
        contrast: 'normal',
        radius: 'pill',
        surface: 'glass',
        fontFamily: 'serif',
        fontSize: 'large',
        density: 'comfortable',
        preset: 'creative'
      }
    }
  });

  const PALETTE_SWATCHES = Object.freeze([
    { name: 'Cian Reactor', hex: '#22d3ee' },
    { name: 'Azul Ejecutivo', hex: '#2563eb' },
    { name: 'Esmeralda', hex: '#10b981' },
    { name: 'Ámbar Dorado', hex: '#f59e0b' },
    { name: 'Violeta Creativo', hex: '#8b5cf6' },
    { name: 'Coral Intenso', hex: '#e11d48' }
  ]);

  let currentState = Object.assign({}, DEFAULT_CONFIG);
  let onSaveHook = null;
  const mediaQuery = global.matchMedia ? global.matchMedia('(prefers-color-scheme: dark)') : null;

  // ---------------- Utilidades de Color y Accesibilidad WCAG ----------------
  function normalizeHex(hex) {
    const clean = String(hex || '').trim();
    if (/^#[0-9a-fA-F]{6}$/.test(clean)) return clean.toLowerCase();
    if (/^#[0-9a-fA-F]{3}$/.test(clean)) {
      return ('#' + clean[1] + clean[1] + clean[2] + clean[2] + clean[3] + clean[3]).toLowerCase();
    }
    return DEFAULT_CONFIG.accent;
  }

  function hexToRgb(hex) {
    const h = normalizeHex(hex).slice(1);
    return [
      parseInt(h.slice(0, 2), 16),
      parseInt(h.slice(2, 4), 16),
      parseInt(h.slice(4, 6), 16)
    ];
  }

  function rgbToHex(r, g, b) {
    const clamp = v => Math.max(0, Math.min(255, Math.round(v)));
    return '#' + [clamp(r), clamp(g), clamp(b)].map(v => v.toString(16).padStart(2, '0')).join('');
  }

  function relativeLuminance(rgb) {
    const [r, g, b] = rgb.map(v => {
      const c = v / 255;
      return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }

  function contrastRatio(rgb1, rgb2) {
    const l1 = relativeLuminance(rgb1);
    const l2 = relativeLuminance(rgb2);
    const bright = Math.max(l1, l2);
    const dark = Math.min(l1, l2);
    return (bright + 0.05) / (dark + 0.05);
  }

  function ensureAccessibleTextAccent(accentRgb, resolvedTheme, highContrast) {
    const bgRgb = resolvedTheme === 'light' ? [241, 245, 249] : [2, 8, 19];
    const targetRatio = highContrast ? 7.0 : 4.5;
    let [r, g, b] = accentRgb.slice();
    let step = 0;
    while (contrastRatio([r, g, b], bgRgb) < targetRatio && step < 28) {
      if (resolvedTheme === 'light') {
        r *= 0.88; g *= 0.88; b *= 0.88;
      } else {
        r = r + (255 - r) * 0.14;
        g = g + (255 - g) * 0.14;
        b = b + (255 - b) * 0.14;
      }
      step++;
    }
    return rgbToHex(r, g, b);
  }

  function resolveEffectiveTheme(mode) {
    if (mode === 'light' || mode === 'dark') return mode;
    return (mediaQuery && mediaQuery.matches) ? 'dark' : 'light';
  }

  // ---------------- Aplicación al DOM (:root) y Sincronización UI ----------------
  function applyToDocument(state) {
    const root = document.documentElement;
    const effectiveTheme = resolveEffectiveTheme(state.mode);
    const accentHex = normalizeHex(state.accent);
    const accentRgb = hexToRgb(accentHex);

    // Contraste óptimo para texto dentro de botones primarios rellenos con --accent
    const darkFg = [2, 8, 19];
    const whiteFg = [255, 255, 255];
    const ratioDark = contrastRatio(accentRgb, darkFg);
    const ratioWhite = contrastRatio(accentRgb, whiteFg);
    const useDarkFg = ratioDark >= ratioWhite;
    const bestBtnRatio = Math.max(ratioDark, ratioWhite);
    const accentFgHex = useDarkFg ? '#020813' : '#ffffff';

    // Variante legible de texto de acento sobre el fondo actual (claro u oscuro)
    const accessibleAccentText = ensureAccessibleTextAccent(
      accentRgb,
      effectiveTheme,
      state.contrast === 'high'
    );

    root.setAttribute('data-theme', effectiveTheme);
    root.setAttribute('data-contrast', state.contrast === 'high' ? 'high' : 'normal');
    root.setAttribute('data-radius', state.radius || 'soft');
    root.setAttribute('data-surface', state.surface || 'glass');
    root.setAttribute('data-font', state.fontFamily || 'sans');
    root.setAttribute('data-fontsize', state.fontSize || 'normal');
    root.setAttribute('data-density', state.density || 'comfortable');

    root.style.setProperty('--accent', accentHex);
    root.style.setProperty('--accent-rgb', accentRgb.join(', '));
    root.style.setProperty('--accent-fg', accentFgHex);
    root.style.setProperty('--accent-text', accessibleAccentText);
    // Compatibilidad retroactiva con componentes que lean --cyan / --cyan-glow
    root.style.setProperty('--cyan', accentHex);
    root.style.setProperty('--cyan-glow', `rgba(${accentRgb.join(', ')}, 0.18)`);

    syncControlsUI(state, bestBtnRatio, effectiveTheme);
    global.dispatchEvent(new CustomEvent('themechange', { detail: Object.assign({}, state, { effectiveTheme }) }));
  }

  function syncControlsUI(state, btnRatio, effectiveTheme) {
    // Grupos segmentados (data-cust-key / data-cust-val)
    document.querySelectorAll('[data-cust-key]').forEach(btn => {
      const k = btn.getAttribute('data-cust-key');
      const v = btn.getAttribute('data-cust-val');
      btn.classList.toggle('active', String(state[k]) === String(v));
      btn.setAttribute('aria-pressed', String(String(state[k]) === String(v)));
    });

    // Tarjetas de Presets
    document.querySelectorAll('[data-preset-id]').forEach(card => {
      const pid = card.getAttribute('data-preset-id');
      card.classList.toggle('active', state.preset === pid);
    });

    // Swatches de color y color picker
    const normAccent = normalizeHex(state.accent);
    document.querySelectorAll('[data-swatch-hex]').forEach(sw => {
      sw.classList.toggle('active', normalizeHex(sw.getAttribute('data-swatch-hex')) === normAccent);
    });

    const picker = document.getElementById('cust-color-picker');
    if (picker && picker.value.toLowerCase() !== normAccent) picker.value = normAccent;

    const hexLabel = document.getElementById('cust-color-hex');
    if (hexLabel) hexLabel.textContent = normAccent.toUpperCase();

    const wcagBadge = document.getElementById('cust-wcag-badge');
    if (wcagBadge && btnRatio) {
      const tier = btnRatio >= 7 ? 'AAA' : (btnRatio >= 4.5 ? 'AA' : 'AA Large');
      wcagBadge.textContent = `Contraste ${btnRatio.toFixed(1)}:1 (${tier}) · ${effectiveTheme === 'light' ? 'Claro' : 'Oscuro'}`;
    }

    const jsonOut = document.getElementById('cust-json-preview');
    if (jsonOut) {
      jsonOut.value = JSON.stringify(state, null, 2);
    }
  }

  // ---------------- Persistencia y API Pública ----------------
  function sanitizeState(raw) {
    const clean = Object.assign({}, DEFAULT_CONFIG);
    if (!raw || typeof raw !== 'object') return clean;
    if (['light', 'dark', 'auto'].includes(raw.mode)) clean.mode = raw.mode;
    if (raw.accent) clean.accent = normalizeHex(raw.accent);
    if (['normal', 'high'].includes(raw.contrast)) clean.contrast = raw.contrast;
    if (['square', 'soft', 'rounded', 'pill'].includes(raw.radius)) clean.radius = raw.radius;
    if (['flat', 'elevated', 'glass'].includes(raw.surface)) clean.surface = raw.surface;
    if (['sans', 'serif', 'mono'].includes(raw.fontFamily)) clean.fontFamily = raw.fontFamily;
    if (['small', 'normal', 'large'].includes(raw.fontSize)) clean.fontSize = raw.fontSize;
    if (['compact', 'comfortable', 'spacious'].includes(raw.density)) clean.density = raw.density;
    if (typeof raw.preset === 'string') clean.preset = raw.preset;
    return clean;
  }

  function persist(state) {
    try {
      global.localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    } catch (e) {}
    if (typeof onSaveHook === 'function') {
      try { onSaveHook(Object.assign({}, state)); } catch (e) {}
    }
  }

  function update(patch, markCustomPreset = true) {
    const next = Object.assign({}, currentState, patch);
    if (markCustomPreset && !patch.preset) {
      next.preset = 'custom';
    }
    currentState = sanitizeState(next);
    applyToDocument(currentState);
    persist(currentState);
    return currentState;
  }

  function applyPreset(presetId) {
    const p = PRESETS[presetId];
    if (!p) return currentState;
    currentState = sanitizeState(p.config);
    applyToDocument(currentState);
    persist(currentState);
    return currentState;
  }

  function resetDefaults(askConfirmation = true) {
    if (askConfirmation) {
      const ok = global.confirm('¿Restaurar todos los ajustes de apariencia a los valores predeterminados?');
      if (!ok) return false;
    }
    currentState = Object.assign({}, DEFAULT_CONFIG);
    applyToDocument(currentState);
    persist(currentState);
    return true;
  }

  function loadInitial(serverSavedConfig, saveCallback) {
    if (typeof saveCallback === 'function') onSaveHook = saveCallback;
    let stored = null;
    try {
      const raw = global.localStorage.getItem(STORAGE_KEY);
      if (raw) stored = JSON.parse(raw);
    } catch (e) {}
    currentState = sanitizeState(serverSavedConfig || stored || DEFAULT_CONFIG);
    applyToDocument(currentState);
    return currentState;
  }

  function renderPaletteAndPresets() {
    const swatchContainer = document.getElementById('cust-swatches');
    if (swatchContainer) {
      swatchContainer.innerHTML = PALETTE_SWATCHES.map(s =>
        `<button type="button" class="color-swatch" data-swatch-hex="${s.hex}" title="${s.name} (${s.hex})" aria-label="${s.name}" style="background:${s.hex}" onclick="ThemeCustomizer.update({ accent: '${s.hex}' })"></button>`
      ).join('');
    }

    const presetContainer = document.getElementById('cust-presets-grid');
    if (presetContainer) {
      presetContainer.innerHTML = Object.entries(PRESETS).map(([id, p]) => {
        const bgDot = p.config.mode === 'light' ? '#f8fafc' : '#061326';
        return `
          <button type="button" class="preset-card" data-preset-id="${id}" onclick="ThemeCustomizer.applyPreset('${id}')">
            <div class="preset-dots">
              <span class="preset-dot" style="background:${bgDot}"></span>
              <span class="preset-dot" style="background:${p.config.accent}"></span>
            </div>
            <b>${p.label}</b>
            <small>${p.desc}</small>
          </button>
        `;
      }).join('');
    }
    applyToDocument(currentState);
  }

  if (mediaQuery) {
    const onSysChange = () => {
      if (currentState.mode === 'auto') applyToDocument(currentState);
    };
    if (mediaQuery.addEventListener) mediaQuery.addEventListener('change', onSysChange);
    else if (mediaQuery.addListener) mediaQuery.addListener(onSysChange);
  }

  // Carga temprana desde localStorage para evitar parpadeos al arrancar
  loadInitial(null, null);

  global.ThemeCustomizer = {
    DEFAULT_CONFIG,
    PRESETS,
    PALETTE_SWATCHES,
    loadInitial,
    renderPaletteAndPresets,
    update,
    applyPreset,
    resetDefaults,
    getState: () => Object.assign({}, currentState),
    exportJSON: () => JSON.stringify(currentState, null, 2)
  };
})(window);
