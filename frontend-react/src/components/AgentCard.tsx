import { useState } from 'react';
import { Icon } from './Icon';
import { SevBadge } from './ui';
import type { AgentAnalysis, Finding, ThynkValidation } from '../types';

const RULE_ID = /J\d+(?:\.\d+)?/;
const QUICK_FIX = /member id|clinician id|provider id|receiver id|zero|missing|empty|null|field|format|required/i;

function actionTags(text: string) {
  const cpt = text.match(/\bCPT\s+(\d{4,5})\b/gi) || [];
  const bare = text.match(/\b(\d{5})\b/g) || [];
  const rule = text.match(/\bJ\d{2,4}\.\d{1,2}\b/g) || [];
  return [...new Set([...cpt, ...bare.slice(0, 2), ...rule.slice(0, 2)])];
}

function Confidence({ v }: { v?: number }) {
  const pct = Math.round((v || 0) * 100);
  const tone = pct >= 80 ? 'high' : pct >= 60 ? 'medium' : 'muted';
  return <span className={`conf tone-${tone}`}>{pct >= 80 ? 'High confidence' : pct >= 60 ? 'Medium' : 'Low'} {pct}%</span>;
}

function SectionHead({ icon, title, count, tone }: { icon: Parameters<typeof Icon>[0]['name']; title: string; count?: number; tone: string }) {
  return (
    <div className={`agent-sec-head tone-${tone}`}>
      <Icon name={icon} size={13} /><span>{title}</span>
      {count != null && <span className="agent-count">{count}</span>}
    </div>
  );
}

function ActionList({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <>
      <div className="agent-sub">{title}</div>
      <ul className="agent-actions">
        {items.map((a, i) => (
          <li key={i}>{a}{actionTags(a).map(t => <code key={t}>{t}</code>)}</li>
        ))}
      </ul>
    </>
  );
}

const STATUS: Record<string, { text: string; tone: string }> = {
  READY_FOR_SME_REVIEW: { text: 'Ready for SME review', tone: 'medium' },
  NEEDS_MORE_EVIDENCE: { text: 'Needs more evidence', tone: 'muted' },
  NO_NEW_CONDITION_REQUIRED: { text: 'No new condition required', tone: 'low' },
};
const COVERAGE: Record<string, string> = {
  NO_APPLICABLE_RULE_FOUND: 'No rule', PARTIAL_COVERAGE: 'Partial', INSUFFICIENT_EVIDENCE: 'Insufficient evidence',
};

/** Structured result of the agent pipeline: fixes, gaps, proposed rules and the rule audit. */
export function AgentCard({ data, thynk }: { data: AgentAnalysis; thynk: ThynkValidation | null }) {
  const [auditOpen, setAuditOpen] = useState(true);
  const fired = new Set((thynk?.all ?? []).map(i => (String(i.ruleId || '').match(RULE_ID) || [])[0]).filter(Boolean));
  const checked = data.rule_matching?.findings ?? [];
  const findings = checked.filter(f => f.applicability !== 'NOT_APPLICABLE');
  const hiddenCount = checked.length - findings.length;
  const violations = checked.filter(f => f.violation);
  const gaps = data.gap_analysis?.gaps ?? [];
  const actions = data.sme_analysis?.corrective_actions ?? [];
  const proposed = data.sme_analysis?.uncovered_conditions ?? [];
  const status = STATUS[data.sme_analysis?.approval_status ?? ''];

  if (!violations.length && !gaps.length && !actions.length && !findings.length) return null;

  const groups = new Map<string, Finding[]>();
  findings.forEach(f => { const g = groups.get(f.rule_id) ?? []; g.push(f); groups.set(f.rule_id, g); });
  const rank = (g: Finding[]) => (g.some(x => x.violation) ? 0 : g.some(x => x.applicability === 'UNCERTAIN') ? 1 : 2);
  const ordered = [...groups.entries()].sort((a, b) => rank(a[1]) - rank(b[1]));

  return (
    <div className="bubble assistant agent-card">
      <div className="agent-head">
        <span className="eyebrow">Deep analysis — agent pipeline</span>
        {status && <span className={`badge tone-${status.tone}`}>{status.text}</span>}
      </div>

      {actions.length > 0 && (
        <div className="agent-sec">
          <SectionHead icon="arrow-up-right" title="Priority fixes" count={actions.length} tone="high" />
          <ActionList title="Quick data / validation fixes" items={actions.filter(a => QUICK_FIX.test(a))} />
          <ActionList title="Clinical & pre-auth fixes" items={actions.filter(a => !QUICK_FIX.test(a))} />
        </div>
      )}

      {gaps.length > 0 && (
        <div className="agent-sec">
          <SectionHead icon="file-warning" title="Documentation & coverage gaps" count={gaps.length} tone="medium" />
          {gaps.map((g, i) => (
            <div key={i} className="gap-item">
              <div className="gap-title">{g.condition}</div>
              <div className="chip-row"><span className="chip"><Confidence v={g.confidence} /></span>
                {g.existing_rule_coverage && <span className="chip">{COVERAGE[g.existing_rule_coverage] ?? g.existing_rule_coverage}</span>}</div>
              {g.risk_reason && <p className="audit-expl">{g.risk_reason}</p>}
              {!!g.affected_fields?.length && (
                <div className="audit-objs"><span className="audit-label">Affected fields</span>{g.affected_fields.map(f => <span key={f} className="audit-obj">{f}</span>)}</div>
              )}
            </div>
          ))}
          {proposed.length > 0 && (
            <>
              <div className="agent-sub">Proposed new rules · pending SME approval</div>
              {proposed.map((p, i) => (
                <div key={i} className="proposed-item">
                  <div className="audit-head"><span className="gap-title">{String(p.condition_name || '').replace(/_+/g, ' ').trim()}</span><SevBadge severity={p.severity} /></div>
                  {p.business_problem && <p className="audit-expl">{p.business_problem}</p>}
                </div>
              ))}
            </>
          )}
        </div>
      )}

      {findings.length > 0 && (
        <div className="agent-sec">
          <div className="agent-sec-row">
            <SectionHead icon="list-checks" title="Rule & evidence audit" count={findings.length} tone="accent" />
            <button type="button" className="btn-link" onClick={() => setAuditOpen(o => !o)} aria-expanded={auditOpen}>
              <Icon name={auditOpen ? 'chevron-up' : 'chevron-down'} size={12} /> {auditOpen ? 'Hide' : 'Show'}
            </button>
          </div>
          {auditOpen && (
            <div className="audit-list">
              <div className="audit-caption">{checked.length} candidate rule{checked.length === 1 ? '' : 's'} checked against this claim{hiddenCount ? ` · ${hiddenCount} not applicable, hidden` : ''}</div>
              {ordered.map(([ruleId, group]) => {
                const f = group[0];
                const viol = group.some(g => g.violation);
                const risk = !viol && group.some(g => g.applicability === 'UNCERTAIN');
                const state = viol ? 'viol' : risk ? 'risk' : 'pass';
                const id = (ruleId.match(RULE_ID) || [])[0];
                const isThynk = !!id && fired.has(id);
                const objects = [...new Set(group.map(g => g.affected_object).filter(Boolean))] as string[];
                const evidence = (f.evidence ?? []).slice(0, 2);
                return (
                  <div key={ruleId} className={`audit-item ${state}`}>
                    <div className="audit-head">
                      <code className="audit-rule">{ruleId}</code>
                      <span className={`audit-status ${state}`} title={risk ? 'May be violated; the claim lacks the data to decide' : undefined}>
                        <Icon name={viol ? 'x' : risk ? 'alert' : 'check'} size={11} /> {viol ? 'Violated' : risk ? 'Possible' : 'Pass'}
                      </span>
                    </div>
                    <div className="chip-row">
                      <SevBadge severity={f.severity} />
                      <span className={`audit-src ${isThynk ? 'thynk' : 'kb'}`} title={isThynk ? 'Fired by the Thynk rule engine' : 'Reference rule from the knowledge base'}>{isThynk ? 'Thynk' : 'Knowledge Base'}</span>
                      {group.length > 1 && <span className="audit-count">{group.length} activities</span>}
                    </div>
                    <p className="audit-expl">{f.explanation || '—'}</p>
                    {(objects.length > 0 || evidence.length > 0) && (
                      <div className="audit-evid">
                        <div className="audit-objs"><span className="audit-label">Evidence</span>{objects.map(o => <span key={o} className="audit-obj">{o}</span>)}</div>
                        {evidence.length > 0 && <ul className="audit-evidence">{evidence.map((e, i) => <li key={i}>{e}</li>)}</ul>}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      <p className="notice"><Icon name="sparkles" size={12} /> Structured analysis by Rule Matching · Gap Analyser · SME Agent</p>
    </div>
  );
}
