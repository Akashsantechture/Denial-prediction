import { Fragment, useCallback, useEffect, useRef, useState } from 'react';
import { Icon } from '../components/Icon';
import { Badge, Chip, SevBadge } from '../components/ui';
import { kb, type KbFilters } from '../lib/api';
import { useApp } from '../state/AppContext';

/* eslint-disable @typescript-eslint/no-explicit-any */
const PAGE = 20;

const FILTERS: { key: string; label: string }[] = [
  { key: 'severity', label: 'All severities' },
  { key: 'package', label: 'All packages' },
  { key: 'payer', label: 'All payers' },
  { key: 'regulator', label: 'All regulators' },
  { key: 'doc_status', label: 'Any documentation' },
];
const FILTER_LABELS: Record<string, Record<string, string>> = {
  doc_status: { curated: 'Curated guideline', fallback: 'Guideline from request', missing: 'No guideline text', no_ticket: 'No Jira ticket' },
};
const DOC_STATUS: Record<string, { label: string; tone?: 'low' | 'medium' }> = {
  curated: { label: 'Guideline: curated', tone: 'low' },
  fallback: { label: 'Guideline: from ticket request', tone: 'medium' },
  missing: { label: 'No guideline text' },
  no_ticket: { label: 'No Jira ticket' },
};
const SUBRULE_MATCH: Record<string, string> = {
  exact_id: 'matched to this sub-rule by ID', exact_id_comments: 'matched by ID (from ticket comments)',
  single_subrule: 'only sub-rule of its ticket', inherited: 'not separable: ticket-level logic applies',
  none: 'no technical documentation', no_ticket: 'no Jira ticket',
};

function Section({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <div className="kb-section">
      <div className="kb-section-title">{title}{note && <span> — {note}</span>}</div>
      <div className="kb-section-body">{children}</div>
    </div>
  );
}

function Codes({ label, values, max = 60 }: { label: string; values?: string[]; max?: number }) {
  if (!values?.length) return null;
  return (
    <div className="kb-codes"><strong>{label}:</strong>{' '}
      {values.slice(0, max).map(v => <code key={v}>{v}</code>)}
      {values.length > max && <span className="muted"> +{values.length - max} more</span>}
    </div>
  );
}

function RuleDetail({ d, onFamily }: { d: any; onFamily: (id: string) => void }) {
  const doc = d.documentation || {};
  const codes = d.codes || {};
  const guidelineNote = doc.medical_text
    ? (doc.medical_source === 'medical_documentation' ? 'curated medical documentation' : 'from the Jira ticket request (no curated text)')
    : undefined;
  const hasCodes = ['activity_codes', 'diagnosis_codes', 'code_ranges', 'code_groups', 'payer_ids'].some(k => codes[k]?.length);
  return (
    <div className="kb-detail">
      {(d.short_message || d.long_message || d.denial_category) && (
        <Section title="Rule message">
          {d.short_message && <div><strong>Short message:</strong> {d.short_message}</div>}
          {d.long_message && d.long_message !== d.short_message && <div><strong>Long message:</strong> {d.long_message}</div>}
          {d.denial_category && <div><strong>Denial category:</strong> {d.denial_category}</div>}
        </Section>
      )}
      {(d.condition_summary || d.rule_description) && (
        <Section title="What it checks">
          {d.condition_summary && <div className="pre">{d.condition_summary}</div>}
          {d.rule_description && d.rule_description !== d.condition_summary && <div>{d.rule_description}</div>}
        </Section>
      )}
      <Section title="Guideline" note={guidelineNote}>
        {doc.medical_text ? (
          <>
            <div className="pre">{doc.medical_text}</div>
            {doc.defining_ticket && (
              <div className="muted small kb-source">
                Source: {doc.defining_ticket}{doc.ticket_summary ? ` — ${doc.ticket_summary}` : ''}
                {doc.ticket_resolved ? ` · resolved ${doc.ticket_resolved}` : ''}
                {doc.ticket_resolution && doc.ticket_resolution !== 'Fixed' ? ` · resolution: ${doc.ticket_resolution}` : ''}
              </div>
            )}
          </>
        ) : (
          <div className="muted">{d.doc_status === 'no_ticket' ? 'No closed Jira ticket exists for this rule.' : `Ticket ${doc.defining_ticket || ''} has no guideline text.`}</div>
        )}
      </Section>
      {doc.subrule_logic && <Section title="Sub-rule logic" note={SUBRULE_MATCH[doc.subrule_match]}><div className="pre mono">{doc.subrule_logic}</div></Section>}
      {hasCodes && (
        <Section title="Codes">
          <Codes label="Activity codes" values={codes.activity_codes} />
          <Codes label="Diagnosis codes" values={codes.diagnosis_codes} />
          <Codes label="Code ranges" values={codes.code_ranges} />
          <Codes label="Code groups" values={codes.code_groups} />
          <Codes label="Payer / receiver IDs" values={codes.payer_ids} max={30} />
        </Section>
      )}
      {doc.related_tickets?.length > 0 && (
        <Section title="Related tickets">
          {doc.related_tickets.map((t: any) => (
            <div key={t.ticket_key} className="kb-ticket">
              <div className="chip-row">
                <strong>{t.ticket_key}</strong>
                <Chip>{t.relation === 'amends' ? 'amends / merged into this rule' : 'mentions this rule'}</Chip>
                {t.lifecycle_signal && t.lifecycle_signal !== 'unknown' && <Chip>{t.lifecycle_signal}</Chip>}
                {t.resolved && <span className="muted small">resolved {t.resolved}</span>}
              </div>
              {t.summary && <div>{t.summary}</div>}
              {t.medical_text && <div className="pre muted">{t.medical_text}</div>}
            </div>
          ))}
        </Section>
      )}
      {d.family?.length > 0 && (
        <Section title="Other sub-rules of this rule">
          <div className="chip-row">{d.family.map((rid: string) => <button key={rid} type="button" className="family-link" onClick={() => onFamily(rid)}>{rid}</button>)}</div>
        </Section>
      )}
    </div>
  );
}

function RuleCard({ rule, onFamily }: { rule: any; onFamily: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const [detail, setDetail] = useState<any | null | undefined>(undefined);
  const [loading, setLoading] = useState(false);
  const doc = DOC_STATUS[rule.doc_status];

  async function toggle() {
    const next = !open;
    setOpen(next);
    if (next && detail === undefined && !loading) {
      setLoading(true);
      setDetail(await kb.detail(rule.rule_id));
      setLoading(false);
    }
  }

  return (
    <article className="card kb-card">
      <div className="kb-card-id"><code>{rule.rule_id}</code><span className="muted small">{String(rule.rule_name || '').replace(/_/g, ' ')}</span></div>
      <div className="kb-card-msg">{rule.short_message || '—'}</div>
      <div className="chip-row">
        <SevBadge severity={rule.severity} />
        {rule.package_name && <Chip>{rule.package_name}</Chip>}
        {rule.object_type && <Chip>{rule.object_type}</Chip>}
        {rule.payer && <Chip>Payer: {rule.payer}</Chip>}
        {rule.regulator && <Chip>Regulator: {rule.regulator}</Chip>}
        {doc && (doc.tone ? <Badge tone={doc.tone}>{doc.label}</Badge> : <Chip>{doc.label}</Chip>)}
        {rule.needs_review && <Badge tone="medium" title="Documentation was flagged by the classifier, or the ticket was not resolved as Fixed">Needs SME review</Badge>}
      </div>
      {rule.match_reasons?.length > 0 && <div className="kb-match">Matched on: {rule.match_reasons.join(' · ')}</div>}
      <button type="button" className="btn-link" onClick={toggle} aria-expanded={open}>
        <Icon name={open ? 'chevron-up' : 'chevron-down'} size={12} /> {open ? 'Hide details' : 'View details'}
      </button>
      {open && (loading ? <div className="muted small">Loading rule details…</div>
        : detail ? <RuleDetail d={detail} onFamily={onFamily} />
          : <div className="tone-high small">Could not load details for {rule.rule_id}.</div>)}
    </article>
  );
}

export function KnowledgeBaseTab() {
  const { tab } = useApp();
  const [started, setStarted] = useState(false);
  const [facets, setFacets] = useState<Record<string, Record<string, number>>>({});
  const [filters, setFilters] = useState<KbFilters>({});
  const [query, setQuery] = useState('');
  const [rules, setRules] = useState<any[]>([]);
  const [label, setLabel] = useState('Search and browse the indexed regulatory rules.');
  const [status, setStatus] = useState<'idle' | 'loading' | 'done'>('idle');
  const [more, setMore] = useState(false);
  const [page, setPage] = useState(1);
  const seq = useRef(0);
  const debounce = useRef<number>();
  const inputRef = useRef<HTMLInputElement>(null);

  const filterSummary = (f: KbFilters) => {
    const parts = Object.entries(f).filter(([, v]) => v).map(([k, v]) => FILTER_LABELS[k]?.[v] || v);
    return parts.length ? ` · Filtered: ${parts.join(', ')}` : '';
  };

  const load = useCallback(async (q: string, f: KbFilters, p: number) => {
    const my = ++seq.current;
    if (p === 1) { setStatus('loading'); setMore(false); }
    const searching = q.length >= 2;
    const data = searching ? await kb.search(q, p, PAGE, f) : await kb.browse(p, PAGE, f);
    if (my !== seq.current) return;
    setStatus('done');
    setPage(p);
    if (!data) {
      if (p === 1) setRules([]);
      setLabel(searching ? 'Search failed — is the AI Analyst service running?' : 'Could not load rules — is the AI Analyst service running?');
      setMore(false);
      return;
    }
    const list = searching ? data.results : data.rules;
    setRules(prev => (p === 1 ? list : [...prev, ...list]));
    const shown = (data.page - 1) * data.limit + list.length;
    if (searching) {
      setLabel(`${data.total_matches} match${data.total_matches !== 1 ? 'es' : ''} for "${q}" — ${data.total_indexed} rules indexed` +
        (data.semantic_used ? '' : ' · ID, code and keyword match only') + filterSummary(f));
      setMore(shown < data.total_matches);
    } else {
      setLabel(`Showing ${shown} of ${data.total} rules` + (data.total !== data.total_indexed ? ` (${data.total_indexed} indexed)` : '') + filterSummary(f));
      setMore(shown < data.total);
    }
  }, []);

  useEffect(() => {
    if (tab !== 'knowledgebase' || started) return;
    setStarted(true);
    kb.facets().then(d => setFacets(d || {}));
    load('', {}, 1);
  }, [tab, started, load]);

  const onQuery = (v: string) => {
    setQuery(v);
    window.clearTimeout(debounce.current);
    const q = v.trim();
    if (q.length === 0) { load('', filters, 1); return; }
    if (q.length < 2 || (q.length < 3 && !/\d/.test(q))) return; // IDs and codes are short; words need 3 letters
    debounce.current = window.setTimeout(() => load(q, filters, 1), 450);
  };

  const onFilter = (key: string, value: string) => {
    const next = { ...filters, [key]: value };
    if (!value) delete next[key];
    setFilters(next);
    load(query.trim(), next, 1);
  };

  const onFamily = (id: string) => {
    setQuery(id);
    load(id, filters, 1);
    inputRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  };

  return (
    <div className="stack">
      <div className="kb-head">
        <div>
          <h2 className="page-title">Knowledge base</h2>
          <p className="muted small">{label}</p>
        </div>
        <div className="kb-filters">
          {FILTERS.map(fl => (
            <select key={fl.key} value={filters[fl.key] ?? ''} onChange={e => onFilter(fl.key, e.target.value)} aria-label={fl.label}>
              <option value="">{fl.label}</option>
              {Object.entries(facets[fl.key] ?? {}).map(([v, n]) => <option key={v} value={v}>{FILTER_LABELS[fl.key]?.[v] || v} ({n})</option>)}
            </select>
          ))}
        </div>
      </div>

      <div className="search-box">
        <Icon name="search" size={15} />
        <input ref={inputRef} type="search" value={query} onChange={e => onQuery(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') { window.clearTimeout(debounce.current); load(query.trim(), filters, 1); } }}
          placeholder="Search by rule ID (J1155), code (96361, E11.9) or topic (newborn age limit, Daman approval)" aria-label="Search rules" />
      </div>

      <div className="kb-results">
        {status === 'loading' && <div className="empty-state">{query.trim().length >= 2 ? 'Searching knowledge base…' : 'Loading rules…'}</div>}
        {status === 'done' && rules.length === 0 && (
          <div className="empty-state">No rules found{query.trim().length >= 2 ? ' matching your search' : ''}{Object.keys(filters).length ? ' with these filters' : ''}.</div>
        )}
        {status !== 'loading' && rules.map(r => <Fragment key={r.rule_id}><RuleCard rule={r} onFamily={onFamily} /></Fragment>)}
      </div>
      {more && status === 'done' && (
        <div className="center"><button type="button" className="btn btn-secondary" onClick={() => load(query.trim(), filters, page + 1)}>Load more rules</button></div>
      )}
    </div>
  );
}
