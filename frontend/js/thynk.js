/**
 * js/thynk.js
 * -----------
 * Renders the Thynk validation response in the Thynk Response tab.
 * Reads data from Chat.getThynkData() — no API calls needed.
 */

const ThynkTab = (() => {

  const SEV_STYLE = {
    CRITICAL: { bg: 'var(--color-high-bg)',   border: 'var(--color-high-border)',   text: 'var(--color-high)'   },
    SEVERE:   { bg: 'var(--color-high-bg)',   border: 'var(--color-high-border)',   text: 'var(--color-high)'   },
    WARNING:  { bg: 'var(--color-medium-bg)', border: 'var(--color-medium-border)', text: 'var(--color-medium)' },
    INFO:     { bg: 'var(--color-low-bg)',    border: 'var(--color-low-border)',    text: 'var(--color-low)'    },
  };

  function _sevBadge(sev) {
    const s   = (sev || 'INFO').toUpperCase();
    const col = SEV_STYLE[s] || SEV_STYLE.INFO;
    return `<span style="
      font-size:var(--fs-xs);font-weight:700;padding:.15rem .5rem;border-radius:4px;
      background:${col.bg};color:${col.text};border:1px solid ${col.border};
      white-space:nowrap;">${s}</span>`;
  }

  function render(thynk) {
    const placeholder = document.getElementById('thynk-placeholder');
    const content     = document.getElementById('thynk-content');
    const summaryEl   = document.getElementById('thynk-summary-strip');
    const tbody       = document.getElementById('thynk-rules-body');

    if (!thynk || !thynk.found) {
      if (placeholder) placeholder.style.display = '';
      if (content)     content.style.display     = 'none';
      if (placeholder) placeholder.querySelector('p').textContent =
        'No Thynk validation data found for this claim.';
      return;
    }

    if (placeholder) placeholder.style.display = 'none';
    if (content)     content.style.display      = '';

    // ── Summary badges ─────────────────────────────────────────
    const summary = thynk.summary || {};
    const badges = [
      { label: 'Critical', count: summary.critical || 0, sev: 'CRITICAL' },
      { label: 'Severe',   count: summary.severe   || 0, sev: 'SEVERE'   },
      { label: 'Warning',  count: summary.warning  || 0, sev: 'WARNING'  },
      { label: 'Info',     count: summary.info     || 0, sev: 'INFO'     },
    ];
    if (summaryEl) {
      summaryEl.innerHTML = badges.map(b => {
        const col = SEV_STYLE[b.sev];
        return `<div style="
          display:flex;align-items:center;gap:.4rem;
          padding:.45rem .85rem;border-radius:var(--radius-md);
          background:${col.bg};border:1px solid ${col.border};">
          <span style="font-size:var(--fs-base);font-weight:700;color:${col.text};">${b.count}</span>
          <span style="font-size:var(--fs-xs);color:${col.text};font-weight:600;">${b.label}</span>
        </div>`;
      }).join('');
    }

    // ── Rules table ────────────────────────────────────────────
    const allRules = thynk.all || [];
    if (!tbody) return;

    if (allRules.length === 0) {
      tbody.innerHTML = `<tr><td colspan="6" class="no-data-row">No rule violations found.</td></tr>`;
      return;
    }

    tbody.innerHTML = allRules.map(item => {
      const sev        = (item.severity  || 'INFO').toUpperCase();
      const ruleId     = item.ruleId     || '—';
      const objectType = item.objectType || '—';
      const objectId   = item.objectId   || '';
      const shortMsg   = item.shortMessage || '—';
      const longMsg    = item.longMessage  || '';
      const hasLong    = longMsg && longMsg !== shortMsg && longMsg.trim().length > 0;
      const uid        = ruleId.replace(/[^a-zA-Z0-9]/g, '_') + '_' + Math.random().toString(36).slice(2,6);

      const objectCell = objectId
        ? `<span style="font-size:var(--fs-xs);">${objectType}</span>
           <code style="display:block;font-size:var(--fs-xs);margin-top:.15rem;">${objectId}</code>`
        : `<span style="font-size:var(--fs-xs);">${objectType}</span>`;

      const detailCell = hasLong
        ? `<span style="font-size:var(--fs-xs);color:var(--color-text-secondary);">${shortMsg}</span>
           <div id="tl-${uid}" style="display:none;margin-top:.4rem;font-size:var(--fs-xs);
                color:var(--color-text-secondary);line-height:1.55;padding:.5rem .65rem;
                background:var(--color-chart-bg);border-radius:var(--radius-sm);
                border:1px solid var(--color-border-light);">${longMsg}</div>
           <button onclick="ThynkTab.toggleLong('${uid}')"
             style="margin-top:.3rem;background:none;border:none;cursor:pointer;
                    font-size:var(--fs-xs);color:var(--color-accent);font-family:var(--font);padding:0;"
             id="tb-${uid}">${Icon('chevron-down', { size: 12 })} Details</button>`
        : `<span style="font-size:var(--fs-xs);color:var(--color-text-secondary);">${shortMsg}</span>`;

      return `<tr>
        <td>${_sevBadge(sev)}</td>
        <td><code style="font-size:var(--fs-xs);">${ruleId}</code></td>
        <td style="font-size:var(--fs-xs);">${item.packageName || '—'}</td>
        <td>${objectCell}</td>
        <td style="font-size:var(--fs-xs);max-width:200px;">${shortMsg}</td>
        <td style="max-width:260px;">${detailCell}</td>
      </tr>`;
    }).join('');
  }

  function toggleLong(uid) {
    const el  = document.getElementById(`tl-${uid}`);
    const btn = document.getElementById(`tb-${uid}`);
    if (!el) return;
    const open = el.style.display === 'block';
    el.style.display = open ? 'none' : 'block';
    if (btn) btn.innerHTML = open ? `${Icon('chevron-down', { size: 12 })} Details` : `${Icon('chevron-up', { size: 12 })} Hide`;
  }

  function renderFromChat() {
    const data = typeof Chat !== 'undefined' ? Chat.getThynkData() : null;
    render(data);
  }

  return { render, renderFromChat, toggleLong };
})();
