import { Plot } from '../../components/Plot';
import { Badge, Card, Kpi, ShapPill, Verdict } from '../../components/ui';
import { Icon } from '../../components/Icon';
import { activityRiskBar, claimShapBar, denialReasonDonut, gauge, reasonColor, reasonCounts } from '../../lib/charts';
import { deriveIcdCategory, itemGross, itemQty, lineItems, pretty } from '../../lib/codes';
import { formatMoney } from '../../lib/region';
import { displayName, increases } from '../../lib/shap';
import type { Claim } from '../../state/AppContext';
import { useApp } from '../../state/AppContext';
import type { RiskLevel } from '../../types';

const titleCase = (s?: string) => (s ? s[0].toUpperCase() + s.slice(1).toLowerCase() : '—');

export function OverviewResults({ claim }: { claim: Claim }) {
  const { region } = useApp(); // theme changes re-render this, refreshing legend colours
  const { payload, result, contributions } = claim;
  const cs = result.claim_summary;
  const preds = result.predictions;
  const items = lineItems(payload);
  const pct = cs.claim_denial_probability_pct;
  const level = (cs.claim_risk_level || 'low').toLowerCase() as RiskLevel;
  const ksa = region === 'ksa';
  const reasons = reasonCounts(preds);
  const deniedN = preds.filter(p => p.predicted_denial).length;

  const atRisk = preds.reduce((acc, p, i) => {
    if (p.predicted_denial) { acc.amount += Number(itemGross(items[i]) ?? 0); acc.count += 1; }
    return acc;
  }, { amount: 0, count: 0 });
  const atRiskTone: RiskLevel = atRisk.count === 0 ? 'low' : atRisk.count === preds.length ? 'high' : 'medium';
  const atRiskSub = atRisk.count === 0 ? 'No financial exposure'
    : atRisk.count === preds.length ? 'Full claim at risk' : `${atRisk.count} of ${preds.length} activities at risk`;

  const secondary = new Set<string>();
  items.forEach(a => (a.diagnoses ?? []).forEach(d => {
    const t = d.diagnosis_type?.toLowerCase();
    if (t !== 'principal' && t !== 'primary') secondary.add(d.diagnosis_code);
  }));
  const los = payload.length_of_stay ?? 0;
  const facts: [string, string][] = [
    ['Claim ID', String(result.claim_id || payload.claim_id || '—')],
    ['Age / gender', `${payload.patient_age ?? '—'} yrs / ${titleCase(payload.gender)}`],
    ['Primary ICD', payload.primary_diagnosis_code || '—'],
    ['ICD category', pretty(deriveIcdCategory(payload.primary_diagnosis_code))],
    ['Secondary ICD', secondary.size ? [...secondary].join(', ') : '—'],
    ['Length of stay', `${los} day${los !== 1 ? 's' : ''}`],
    ['Encounter', payload.encounter_type || '—'],
    ['Clinician', payload.clinician_profession || payload.clinician_category || '—'],
    ['Payer', payload.payer_name || payload.payer_classification || '—'],
    ['Receiver', payload.receiver_id || '—'],
    ['Network', payload.network || '—'],
    ['Facility', payload.facility || payload.facility_type || '—'],
  ];

  return (
    <div className="stack" id="overview-results">
      <div className={`verdict-banner tone-${level}`} role="status">
        <span className="verdict-icon" aria-hidden="true"><Icon name={level === 'low' ? 'shield-check' : 'alert'} size={20} /></span>
        <div className="verdict-text">
          <strong>{level === 'high' ? 'High likelihood' : level === 'medium' ? 'Review required' : 'Low likelihood'}</strong>
          <span>{pct.toFixed(1)}% claim denial score · {cs.activity_count} {cs.activity_count === 1 ? 'activity' : 'activities'} evaluated</span>
        </div>
        <div className="verdict-meta">
          <div><span>Predicted denied</span><strong>{deniedN} of {preds.length}</strong></div>
          <div><span>At-risk amount</span><strong>{formatMoney(atRisk.amount, region, atRisk.count ? 2 : 0)}</strong></div>
        </div>
      </div>

      <div className="ov-grid">
        <Card className="ov-score">
          <div className="score-head">
            <span className="card-title"><span className="card-icon sm" aria-hidden="true"><Icon name="gauge" size={14} /></span>Overall claim denial score</span>
            <Badge tone={level}>{cs.claim_risk_level}</Badge>
          </div>
          <div className={`score-value tone-${level}`}>{pct.toFixed(1)}%</div>
          <div className="score-track" aria-hidden="true"><div className={`score-fill bg-${level}`} style={{ width: `${Math.min(pct, 100)}%` }} /></div>
          <div className="score-bands"><span>Low &lt;40%</span><span>Med 40–70%</span><span>High ≥70%</span></div>
          <dl className="score-stats">
            <div><dt>Highest activity</dt><dd>{(cs.highest_activity_risk * 100).toFixed(1)}%</dd></div>
            <div><dt>Average activity</dt><dd>{(cs.average_activity_risk * 100).toFixed(1)}%</dd></div>
            <div><dt>Predicted denied</dt><dd>{deniedN} of {preds.length}</dd></div>
          </dl>
          <p className="score-note">Claim score = 0.7 × highest + 0.3 × average activity risk.</p>
        </Card>

        <Card className="ov-gauge" icon="activity" title="Denial probability">
          <Plot label={`Denial probability gauge at ${pct.toFixed(1)} percent`} build={() => gauge(pct)} deps={[pct]} initialHeight={200} />
        </Card>

        <Card className="ov-drivers" icon="trending-up" title="Top denial drivers — claim level" caption="Strongest push toward denial across all activities.">
          <Plot label="Top claim-level denial drivers" build={w => claimShapBar(contributions, w)} deps={[contributions]} initialHeight={200} />
        </Card>

        <Card className="ov-patient" icon="user" title="Patient & claim">
          <dl className="facts">
            {facts.map(([k, v]) => (<div key={k} className="fact"><dt>{k}</dt><dd>{v}</dd></div>))}
          </dl>
        </Card>

        <Card className="ov-act" icon="bar-chart" title="Activity denial risk" caption="Denial probability per activity. Dotted lines mark the 40% and 70% bands.">
          <Plot label="Denial probability per activity" build={w => activityRiskBar(preds, w)} deps={[preds]} initialHeight={220} />
        </Card>

        <Card className="ov-reasons" icon="pie" title="Predicted denial reasons" caption="Denial categories across denied activities.">
          <div className="donut-wrap">
            <div className="donut-plot"><Plot label="Predicted denial reasons" build={() => denialReasonDonut(preds)} deps={[preds]} initialHeight={200} /></div>
            {Object.keys(reasons).length > 0 && (
              <ul className="legend" aria-label="Denial reasons">
                {Object.entries(reasons).map(([r, n]) => (
                  <li key={r}><span className="swatch" style={{ background: reasonColor(r) }} /><span className="legend-label">{r}</span><span className="legend-n">{n}</span></li>
                ))}
              </ul>
            )}
          </div>
        </Card>
      </div>

      <div className="kpi-grid">
        <Kpi label="At-risk amount" value={formatMoney(atRisk.amount, region, atRisk.count ? 2 : 0)} tone={atRiskTone} sub={atRiskSub} icon="wallet" />
        <Kpi label="Highest activity risk" value={`${(cs.highest_activity_risk * 100).toFixed(1)}%`} sub="Most at-risk activity" icon="alert" />
        <Kpi label="Average activity risk" value={`${(cs.average_activity_risk * 100).toFixed(1)}%`} sub="Across all activities" icon="activity" />
        <Kpi label="Activities" value={String(cs.activity_count)} sub="Submitted" icon="list-checks" />
      </div>

      <Card icon="list-checks" title="Activity-level denial predictions"
        caption="One row per service on this claim. Highlighted rows are likely to be denied; the last column shows the factors behind each prediction.">
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Activity</th>{!ksa && <th>CPT category</th>}<th className="num">Qty</th><th className="num">Gross</th>
                <th>Verdict</th><th>Denial reason</th><th>Top drivers</th>
              </tr>
            </thead>
            <tbody>
              {preds.map((p, i) => {
                const gross = itemGross(items[i]);
                const drivers = (p.reason_drivers ?? []).slice(0, 3);
                return (
                  <tr key={i} className={p.predicted_denial ? 'row-denied' : ''}>
                    <td><code>{p.activity_code}</code></td>
                    {!ksa && <td><span className="tag">{pretty(p.cpt_category || '—')}</span></td>}
                    <td className="num">{itemQty(items[i]) ?? '—'}</td>
                    <td className="num nowrap">{typeof gross === 'number' ? formatMoney(gross, region) : '—'}</td>
                    <td><Verdict denied={p.predicted_denial} /></td>
                    <td>{p.predicted_denial && p.predicted_denial_reason ? <span className="reason-tag">{p.predicted_denial_reason}</span> : <span className="muted">—</span>}</td>
                    <td>
                      {p.predicted_denial && drivers.length
                        ? <div className="pill-row">{drivers.map(d => <ShapPill key={d.feature} value={d.shap_value} positive={increases(d.impact)} label={displayName(d.feature)} />)}</div>
                        : <span className="muted">—</span>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <Card icon="cpu" title="Model reference">
        <dl className="ref-grid">
          <div><dt>Algorithm</dt><dd>XGBoost</dd></div>
          <div><dt>Encoder</dt><dd>Target encoder</dd></div>
          <div><dt>Features</dt><dd>38 features</dd></div>
          <div><dt>Claim score</dt><dd>0.7 × max + 0.3 × avg</dd></div>
        </dl>
      </Card>
    </div>
  );
}
