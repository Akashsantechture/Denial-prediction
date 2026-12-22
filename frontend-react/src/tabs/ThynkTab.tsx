import { useState } from 'react';
import { Placeholder, SevBadge } from '../components/ui';
import { Icon } from '../components/Icon';
import { useApp } from '../state/AppContext';
import type { ThynkItem } from '../types';

function DetailCell({ item }: { item: ThynkItem }) {
  const [open, setOpen] = useState(false);
  const long = item.longMessage?.trim();
  if (!long || long === item.shortMessage) return <span className="muted">—</span>;
  return (
    <div>
      <button type="button" className="btn-link" onClick={() => setOpen(o => !o)} aria-expanded={open}>
        <Icon name={open ? 'chevron-up' : 'chevron-down'} size={12} /> {open ? 'Hide' : 'Details'}
      </button>
      {open && <div className="detail-box">{long}</div>}
    </div>
  );
}

export function ThynkTab() {
  const { claim, chat } = useApp();
  const t = chat.thynk;

  if (!claim) return <Placeholder icon="shield-check">Submit a claim to see the Thynk validation response.</Placeholder>;
  if (!t) {
    return (
      <Placeholder icon="shield-check">
        {chat.mode === 'LLM'
          ? 'No Thynk validation data for this claim. Check that the Thynk rule engine is switched on in Settings (gear icon, top right).'
          : 'Thynk results arrive with the AI Analyst session. If the analyst service is offline, no Thynk data is available.'}
      </Placeholder>
    );
  }
  if (!t.found) return <Placeholder icon="shield-check">No Thynk validation data found for this claim.</Placeholder>;

  const s = t.summary ?? {};
  const counts = [
    { label: 'Critical', n: s.critical ?? 0, tone: 'high' },
    { label: 'Severe', n: s.severe ?? 0, tone: 'high' },
    { label: 'Warning', n: s.warning ?? 0, tone: 'medium' },
    { label: 'Info', n: s.info ?? 0, tone: 'low' },
  ];
  const rules = t.all ?? [];

  return (
    <div className="stack">
      <div className="count-strip">
        {counts.map(c => (
          <div key={c.label} className={`count-card tone-${c.tone}`}><span className="count-n">{c.n}</span><span>{c.label}</span></div>
        ))}
      </div>
      <section className="card">
        <header className="card-head"><div className="card-head-text">
          <h3 className="card-title">Rules fired by the Thynk engine</h3>
          <p className="card-caption">{rules.length} finding{rules.length === 1 ? '' : 's'} on this claim.</p>
        </div></header>
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Severity</th><th>Rule ID</th><th>Applies to</th><th>Object</th><th>Issue</th><th>Detail</th></tr></thead>
            <tbody>
              {rules.length === 0 && <tr><td colSpan={6} className="empty-row">No rule violations found.</td></tr>}
              {rules.map((r, i) => (
                <tr key={i}>
                  <td><SevBadge severity={r.severity} /></td>
                  <td><code>{r.ruleId || '—'}</code></td>
                  <td className="wrap">{r.packageName || '—'}</td>
                  <td>{r.objectType || '—'}{r.objectId && <code className="block">{r.objectId}</code>}</td>
                  <td className="wrap issue">{r.shortMessage || '—'}</td>
                  <td className="wrap detail"><DetailCell item={r} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
