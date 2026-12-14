/**
 * js/knowledgebase.js
 * --------------------
 * Global RAG — Knowledge Base tab.
 *
 * COMPLETELY ISOLATED from the AI analyst session flow.
 * Does not read or write _payload, _result, _sessionId.
 * Only calls AnalystAPI.globalRag (search, browse, detail, facets).
 *
 * Browse lists every indexed rule, sorted by rule ID, 20 per page.
 * Search is hybrid on the server: rule ID, code, keyword and meaning;
 * each result shows why it matched. Filters apply to both.
 * "View details" loads the full rule: conditions, guideline (Jira medical
 * documentation), sub-rule logic, codes, related tickets, sibling sub-rules.
 */

const KnowledgeBase = (() => {

  const PAGE_SIZE = 20;

  let _page       = 1;
  let _searchMode = false;
  let _lastQuery  = '';
  let _debounce   = null;
  let _region     = null;
  let _requestSeq = 0;      // ignore responses from superseded requests
  const _detailCache = {};

  const SEVERITY_COLORS = {
    CRITICAL: { bg: 'var(--color-high-bg)',   border: 'var(--color-high-border)',   text: 'var(--color-high)'   },
    SEVERE:   { bg: 'var(--color-high-bg)',   border: 'var(--color-high-border)',   text: 'var(--color-high)'   },
    WARNING:  { bg: 'var(--color-medium-bg)', border: 'var(--color-medium-border)', text: 'var(--color-medium)' },
    INFO:     { bg: 'var(--color-low-bg)',    border: 'var(--color-low-border)',    text: 'var(--color-low)'    },
  };

  const DOC_STATUS = {
    curated:   { label: 'Guideline: curated',  col: SEVERITY_COLORS.INFO },
    fallback:  { label: 'Guideline: from ticket request', col: SEVERITY_COLORS.WARNING },
    missing:   { label: 'No guideline text',   col: null },
    no_ticket: { label: 'No Jira ticket',      col: null },
  };

  const SUBRULE_MATCH = {
    exact_id:          'matched to this sub-rule by ID',
    exact_id_comments: 'matched to this sub-rule by ID (from ticket comments)',
    single_subrule:    'only sub-rule of its ticket',
    inherited:         'not separable: ticket-level logic applies',
    none:              'no technical documentation',
    no_ticket:         'no Jira ticket',
  };

  const FILTER_LABELS = {
    doc_status: { curated: 'Curated guideline', fallback: 'Guideline from request', missing: 'No guideline text', no_ticket: 'No Jira ticket' },
  };

  // ── Helpers ──────────────────────────────────────────────────────
  function _esc(value) {
    return String(value ?? '')
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function _regionCode() {
    return window.regionManager?.getRegionCode() || 'uae';
  }

  function _filters() {
    const out = {};
    document.querySelectorAll('.kb-filter').forEach(sel => {
      if (sel.value) out[sel.dataset.filter] = sel.value;
    });
    return out;
  }

  function _chip(text, col = null, title = '') {
    const style = col
      ? `background:${col.bg};color:${col.text};border:1px solid ${col.border};font-weight:600;`
      : 'background:var(--color-surface-alt);color:var(--color-text-muted);border:1px solid var(--color-border);';
    return `<span title="${_esc(title)}" style="font-size:var(--fs-xs);padding:.12rem .45rem;border-radius:4px;${style}">${_esc(text)}</span>`;
  }

  // ── Card ─────────────────────────────────────────────────────────
  function _renderCard(rule) {
    const sev     = (rule.severity || 'INFO').toUpperCase();
    const doc     = DOC_STATUS[rule.doc_status];
    const cardId  = `kb-card-${String(rule.rule_id).replace(/[^a-zA-Z0-9]/g, '_')}`;
    const name    = (rule.rule_name || '').replace(/_/g, ' ');

    const chips = [
      _chip(sev, SEVERITY_COLORS[sev] || SEVERITY_COLORS.INFO),
      rule.package_name ? _chip(rule.package_name) : '',
      rule.object_type ? _chip(rule.object_type) : '',
      rule.payer ? _chip(`Payer: ${rule.payer}`) : '',
      rule.regulator ? _chip(`Regulator: ${rule.regulator}`) : '',
      doc ? _chip(doc.label, doc.col) : '',
      rule.needs_review ? _chip('Needs SME review', SEVERITY_COLORS.WARNING,
        'Documentation was flagged by the classifier, or the ticket was not resolved as Fixed') : '',
    ].join('');

    const reasons = (rule.match_reasons || []).length
      ? `<div style="font-size:var(--fs-xs);color:var(--color-accent);margin-top:.35rem;">
           Matched on: ${_esc(rule.match_reasons.join(' · '))}
         </div>`
      : '';

    return `
      <div class="chart-card" style="padding:1rem 1.25rem;" id="${cardId}">
        <div style="display:flex;align-items:baseline;gap:.6rem;flex-wrap:wrap;margin-bottom:.3rem;">
          <code style="font-size:var(--fs-xs);font-weight:700;color:var(--color-text-primary);">${_esc(rule.rule_id)}</code>
          <span style="font-size:var(--fs-xs);color:var(--color-text-secondary);">${_esc(name)}</span>
        </div>
        <div style="font-size:var(--fs-sm);font-weight:600;color:var(--color-text-primary);margin-bottom:.45rem;">
          ${_esc(rule.short_message || '—')}
        </div>
        <div style="display:flex;gap:.4rem;flex-wrap:wrap;">${chips}</div>
        ${reasons}
        <div class="kb-detail" style="display:none;margin-top:.75rem;"></div>
        <button class="kb-toggle" data-rule-id="${_esc(rule.rule_id)}" data-card-id="${cardId}"
          style="margin-top:.5rem;background:none;border:none;cursor:pointer;
                 font-size:var(--fs-xs);color:var(--color-accent);font-family:var(--font);padding:0;">
          ${Icon('chevron-down', { size: 12 })} View details
        </button>
      </div>`;
  }

  // ── Detail ───────────────────────────────────────────────────────
  function _section(title, body, note = '') {
    if (!body) return '';
    return `
      <div style="margin-bottom:.75rem;">
        <div style="font-size:var(--fs-xs);font-weight:700;text-transform:uppercase;letter-spacing:.03em;
                    color:var(--color-text-muted);margin-bottom:.3rem;">
          ${_esc(title)}${note ? ` <span style="font-weight:400;text-transform:none;letter-spacing:0;">— ${_esc(note)}</span>` : ''}
        </div>
        <div style="font-size:var(--fs-xs);color:var(--color-text-secondary);line-height:1.6;padding:.6rem .75rem;
                    background:var(--color-chart-bg);border-radius:var(--radius-sm);border:1px solid var(--color-border-light);">
          ${body}
        </div>
      </div>`;
  }

  function _text(value) {
    return value ? `<div style="white-space:pre-wrap;">${_esc(value)}</div>` : '';
  }

  function _codeList(label, values, max = 60) {
    if (!values || !values.length) return '';
    const shown = values.slice(0, max).map(v =>
      `<code style="font-size:var(--fs-xs);padding:.05rem .3rem;border:1px solid var(--color-border);border-radius:3px;
                    background:var(--color-surface-alt);">${_esc(v)}</code>`).join(' ');
    const more = values.length > max ? ` <span style="color:var(--color-text-muted);">+${values.length - max} more</span>` : '';
    return `<div style="margin-bottom:.4rem;"><span style="font-weight:600;">${_esc(label)}:</span> ${shown}${more}</div>`;
  }

  function _renderDetail(d) {
    const doc = d.documentation || {};
    const codes = d.codes || {};

    const messages = [
      d.short_message ? `<div><span style="font-weight:600;">Short message:</span> ${_esc(d.short_message)}</div>` : '',
      d.long_message && d.long_message !== d.short_message
        ? `<div style="margin-top:.3rem;"><span style="font-weight:600;">Long message:</span> ${_esc(d.long_message)}</div>` : '',
      d.denial_category ? `<div style="margin-top:.3rem;"><span style="font-weight:600;">Denial category:</span> ${_esc(d.denial_category)}</div>` : '',
    ].join('');

    const checks = [
      d.condition_summary ? _text(d.condition_summary) : '',
      d.rule_description && d.rule_description !== d.condition_summary
        ? `<div style="margin-top:.4rem;">${_esc(d.rule_description)}</div>` : '',
    ].join('');

    let guideline = '';
    let guidelineNote = '';
    if (doc.medical_text) {
      guidelineNote = doc.medical_source === 'medical_documentation'
        ? 'curated medical documentation' : 'from the Jira ticket request (no curated text)';
      const ticket = doc.defining_ticket
        ? `<div style="margin-top:.5rem;font-size:var(--fs-xs);color:var(--color-text-muted);">
             Source: ${_esc(doc.defining_ticket)}${doc.ticket_summary ? ` — ${_esc(doc.ticket_summary)}` : ''}
             ${doc.ticket_resolved ? ` · resolved ${_esc(doc.ticket_resolved)}` : ''}
             ${doc.ticket_resolution && doc.ticket_resolution !== 'Fixed' ? ` · resolution: ${_esc(doc.ticket_resolution)}` : ''}
           </div>` : '';
      guideline = _text(doc.medical_text) + ticket;
    } else {
      guideline = `<div style="color:var(--color-text-muted);">${
        d.doc_status === 'no_ticket' ? 'No closed Jira ticket exists for this rule.'
                                     : `Ticket ${_esc(doc.defining_ticket || '')} has no guideline text.`}</div>`;
    }

    const logic = doc.subrule_logic
      ? `<div style="white-space:pre-wrap;font-family:var(--font-mono, monospace);font-size:var(--fs-xs);">${_esc(doc.subrule_logic)}</div>`
      : '';

    const codeBlock = [
      _codeList('Activity codes', codes.activity_codes),
      _codeList('Diagnosis codes', codes.diagnosis_codes),
      _codeList('Code ranges', codes.code_ranges),
      _codeList('Code groups', codes.code_groups),
      _codeList('Payer / receiver IDs', codes.payer_ids, 30),
    ].join('');

    const related = (doc.related_tickets || []).map(t => `
      <div style="margin-bottom:.5rem;">
        <div><span style="font-weight:600;">${_esc(t.ticket_key)}</span>
          ${_chip(t.relation === 'amends' ? 'amends / merged into this rule' : 'mentions this rule')}
          ${t.lifecycle_signal && t.lifecycle_signal !== 'unknown' ? _chip(t.lifecycle_signal) : ''}
          ${t.resolved ? `<span style="font-size:var(--fs-xs);color:var(--color-text-muted);"> resolved ${_esc(t.resolved)}</span>` : ''}
        </div>
        <div>${_esc(t.summary || '')}</div>
        ${t.medical_text ? `<div style="white-space:pre-wrap;color:var(--color-text-muted);margin-top:.2rem;">${_esc(t.medical_text)}</div>` : ''}
      </div>`).join('');

    const family = (d.family || []).map(rid =>
      `<button class="kb-family-link" data-rule-id="${_esc(rid)}"
         style="background:none;border:1px solid var(--color-border);border-radius:4px;cursor:pointer;
                font-size:var(--fs-xs);padding:.1rem .4rem;margin:.1rem;color:var(--color-accent);font-family:var(--font);">
         ${_esc(rid)}</button>`).join('');

    return [
      _section('Rule message', messages),
      _section('What it checks', checks),
      _section('Guideline', guideline, guidelineNote),
      _section('Sub-rule logic', logic, SUBRULE_MATCH[doc.subrule_match] || ''),
      _section('Codes', codeBlock),
      _section('Related tickets', related),
      _section('Other sub-rules of this rule', family),
    ].join('');
  }

  async function toggleDetail(ruleId, cardId) {
    const card = document.getElementById(cardId);
    if (!card) return;
    const box = card.querySelector('.kb-detail');
    const btn = card.querySelector('.kb-toggle');
    if (box.style.display === 'block') {
      box.style.display = 'none';
      btn.innerHTML = `${Icon('chevron-down', { size: 12 })} View details`;
      return;
    }
    box.style.display = 'block';
    btn.innerHTML = `${Icon('chevron-up', { size: 12 })} Hide details`;
    if (box.dataset.loaded) return;

    box.innerHTML = `<div style="font-size:var(--fs-xs);color:var(--color-text-muted);">Loading rule details…</div>`;
    const key = `${_regionCode()}:${ruleId}`;
    const data = _detailCache[key] || await AnalystAPI.globalRag.detail(ruleId, _regionCode());
    if (!data) {
      box.innerHTML = `<div style="font-size:var(--fs-xs);color:var(--color-high);">Could not load details for ${_esc(ruleId)}.</div>`;
      return;
    }
    _detailCache[key] = data;
    box.innerHTML = _renderDetail(data);
    box.dataset.loaded = '1';
  }

  // ── Results list ─────────────────────────────────────────────────
  function _renderResults(rules, append = false) {
    const container = document.getElementById('kb-results');
    if (!container) return;

    if (!rules || rules.length === 0) {
      if (!append) {
        container.innerHTML = `<div style="text-align:center;padding:2.5rem;color:var(--color-text-muted);font-size:var(--fs-sm);">
          No rules found${_searchMode ? ' matching your search' : ''}${Object.keys(_filters()).length ? ' with these filters' : ''}.
        </div>`;
      }
      return;
    }

    const html = rules.map(_renderCard).join('');
    if (append) container.insertAdjacentHTML('beforeend', html);
    else container.innerHTML = html;
  }

  function _setLoadMore(show) {
    const btn = document.getElementById('kb-load-more');
    if (btn) btn.style.display = show ? 'inline-block' : 'none';
  }

  function _setLoading(text) {
    const container = document.getElementById('kb-results');
    if (container) {
      container.innerHTML = `<div style="text-align:center;padding:3rem;color:var(--color-text-muted);">${_esc(text)}</div>`;
    }
  }

  function _updateLabel(text) {
    const el = document.getElementById('kb-stats-label');
    if (el) el.textContent = text;
  }

  function _filterSummary() {
    const f = _filters();
    const parts = Object.entries(f).map(([k, v]) => (FILTER_LABELS[k] && FILTER_LABELS[k][v]) || v);
    return parts.length ? ` · Filtered: ${parts.join(', ')}` : '';
  }

  // ── Search ───────────────────────────────────────────────────────
  async function search(query, append = false) {
    const region = _regionCode();
    const seq = ++_requestSeq;
    _searchMode = true;
    _lastQuery  = query;
    if (!append) {
      _page = 1;
      _setLoadMore(false);
      _setLoading('Searching knowledge base…');
    }

    const data = await AnalystAPI.globalRag.search(
      query, { page: _page, limit: PAGE_SIZE, filters: _filters() }, region);
    if (seq !== _requestSeq) return;

    if (!data) {
      _renderResults([]);
      _updateLabel('Search failed — is the AI Analyst service running?');
      return;
    }

    const shown = (data.page - 1) * data.limit + data.results.length;
    _updateLabel(
      `${data.total_matches} match${data.total_matches !== 1 ? 'es' : ''} for "${query}"` +
      ` — ${data.total_indexed} rules indexed (${region.toUpperCase()})` +
      (data.semantic_used ? '' : ' · ID, code and keyword match only') +
      _filterSummary()
    );
    _renderResults(data.results, append);
    _setLoadMore(shown < data.total_matches);
  }

  // ── Browse ───────────────────────────────────────────────────────
  async function browse(append = false) {
    const region = _regionCode();
    const seq = ++_requestSeq;
    _searchMode = false;

    if (!append) {
      _page = 1;
      _setLoadMore(false);
      _setLoading('Loading rules…');
    }

    const data = await AnalystAPI.globalRag.browse(region, _filters(), _page, PAGE_SIZE);
    if (seq !== _requestSeq) return;

    if (!data) {
      _renderResults([]);
      _updateLabel('Could not load rules — is the AI Analyst service running?');
      _setLoadMore(false);
      return;
    }

    const shown = (data.page - 1) * data.limit + data.rules.length;
    _updateLabel(
      `Showing ${shown} of ${data.total} rules` +
      (data.total !== data.total_indexed ? ` (${data.total_indexed} indexed)` : '') +
      ` · ${region.toUpperCase()}` + _filterSummary()
    );
    _renderResults(data.rules, append);
    _setLoadMore(shown < data.total);
  }

  function _refresh() {
    const q = document.getElementById('kb-search-input')?.value.trim() || '';
    if (q.length >= 2) search(q);
    else browse(false);
  }

  // ── Filters ──────────────────────────────────────────────────────
  async function _loadFacets(region) {
    const data = await AnalystAPI.globalRag.facets(region);
    document.querySelectorAll('.kb-filter').forEach(sel => {
      const key = sel.dataset.filter;
      const values = (data && data[key]) || {};
      const current = sel.value;
      sel.innerHTML = `<option value="">${_esc(sel.dataset.label)}</option>` +
        Object.entries(values).map(([v, n]) => {
          const label = (FILTER_LABELS[key] && FILTER_LABELS[key][v]) || v;
          return `<option value="${_esc(v)}">${_esc(label)} (${n})</option>`;
        }).join('');
      sel.value = values[current] !== undefined ? current : '';
    });
  }

  // ── Init ─────────────────────────────────────────────────────────
  async function init() {
    _region = _regionCode();
    await _loadFacets(_region);
    await browse(false);

    const input = document.getElementById('kb-search-input');
    if (input) {
      input.addEventListener('input', () => {
        clearTimeout(_debounce);
        const q = input.value.trim();
        if (q.length === 0) { browse(false); return; }
        // Rule IDs and codes are short; words need 3 letters.
        if (q.length < 2 || (q.length < 3 && !/\d/.test(q))) return;
        _debounce = setTimeout(() => search(q), 450);
      });
      input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') {
          clearTimeout(_debounce);
          const q = input.value.trim();
          if (q) search(q); else browse(false);
        }
      });
    }

    document.querySelectorAll('.kb-filter').forEach(sel =>
      sel.addEventListener('change', _refresh));

    const loadMoreBtn = document.getElementById('kb-load-more');
    if (loadMoreBtn) {
      loadMoreBtn.addEventListener('click', () => {
        _page++;
        if (_searchMode) search(_lastQuery, true);
        else browse(true);
      });
    }

    // Card buttons (event delegation).
    const results = document.getElementById('kb-results');
    if (results) {
      results.addEventListener('click', (e) => {
        const toggle = e.target.closest('.kb-toggle');
        if (toggle) {
          toggleDetail(toggle.dataset.ruleId, toggle.dataset.cardId);
          return;
        }
        const link = e.target.closest('.kb-family-link');
        if (link && input) {
          input.value = link.dataset.ruleId;
          search(link.dataset.ruleId);
          window.scrollTo({ top: input.getBoundingClientRect().top + window.scrollY - 80, behavior: 'smooth' });
        }
      });
    }
  }

  let _initialised = false;

  // Called each time the tab is opened: first time initialises; later,
  // reloads if the region changed since the last load.
  function maybeInit() {
    if (!_initialised) {
      _initialised = true;
      init();
      return;
    }
    const region = _regionCode();
    if (region !== _region) {
      _region = region;
      _loadFacets(region).then(_refresh);
    }
  }

  return { maybeInit, toggleDetail };
})();
