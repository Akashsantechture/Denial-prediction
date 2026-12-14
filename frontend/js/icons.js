/**
 * icons.js — one consistent line-icon set (24×24, stroke = currentColor).
 *
 * Replaces emoji, which render differently on every OS and read as casual.
 *
 *   Icon('search')                  → '<svg …>' string for template literals
 *   Icon('check', { size: 12 })     → custom size (px)
 *   <i data-icon="search"></i>      → static markup, swapped on load
 *   Icon.hydrate(rootEl)            → swap data-icon placeholders inside rootEl
 */
(function () {
  const PATHS = {
    'sun':          '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
    'moon':         '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
    'sliders':      '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
    'braces':       '<path d="M8 3H7a2 2 0 0 0-2 2v5a2 2 0 0 1-2 2 2 2 0 0 1 2 2v5a2 2 0 0 0 2 2h1M16 21h1a2 2 0 0 0 2-2v-5a2 2 0 0 1 2-2 2 2 0 0 1-2-2V5a2 2 0 0 0-2-2h-1"/>',
    'bar-chart':    '<path d="M3 3v18h18"/><path d="M18 17V9M13 17V5M8 17v-3"/>',
    'sparkles':     '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9Z"/><path d="M19 3v4M17 5h4"/>',
    'search':       '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
    'zap':          '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8Z"/>',
    'clock':        '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    'send':         '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
    'x':            '<path d="M18 6 6 18M6 6l12 12"/>',
    'check':        '<path d="M20 6 9 17l-5-5"/>',
    'alert':        '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17h.01"/>',
    'arrow-up-right':'<path d="M7 17 17 7M7 7h10v10"/>',
    'file-warning': '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><path d="M14 2v6h6M12 12v3M12 18h.01"/>',
    'list-checks':  '<path d="m3 17 2 2 4-4M3 7l2 2 4-4M13 6h8M13 12h8M13 18h8"/>',
    'chevron-down': '<path d="m6 9 6 6 6-6"/>',
    'chevron-up':   '<path d="m18 15-6-6-6 6"/>',
    'shield-check': '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Z"/><path d="m9 12 2 2 4-4"/>',
  };

  function Icon(name, opts = {}) {
    const body = PATHS[name];
    if (!body) return '';
    const size = opts.size || 14;
    const cls  = 'icon' + (opts.cls ? ' ' + opts.cls : '');
    return `<svg class="${cls}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" ` +
           `stroke="currentColor" stroke-width="${opts.stroke || 2}" stroke-linecap="round" ` +
           `stroke-linejoin="round" aria-hidden="true" focusable="false">${body}</svg>`;
  }

  Icon.hydrate = function (root) {
    (root || document).querySelectorAll('[data-icon]').forEach(el => {
      const size = parseInt(el.dataset.iconSize, 10) || undefined;
      el.outerHTML = Icon(el.dataset.icon, { size, cls: el.className });
    });
  };

  window.Icon = Icon;
  // Loaded at the end of <body>: hydrate what is parsed now, and again once the
  // whole document is ready (a no-op if nothing is left).
  Icon.hydrate();
  document.addEventListener('DOMContentLoaded', () => Icon.hydrate());
})();
