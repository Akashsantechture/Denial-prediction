import { useEffect, useMemo, useState } from 'react';
import { Plot } from '../components/Plot';
import { Badge, Card, Expander, Kpi, Placeholder, ShapPill, Verdict } from '../components/ui';
import { Icon } from '../components/Icon';
import { dependence, featureScatter, waterfall } from '../lib/charts';
import { itemGross, lineItems, pretty, riskLevel } from '../lib/codes';
import { BASE_LOG_ODDS, displayName, finalLogOddsForActivity, fromActivityIndex, increases } from '../lib/shap';
import { useApp } from '../state/AppContext';

export function ShapTab() {
  const { claim, region } = useApp();
  const preds = claim?.result.predictions ?? [];
  const topIdx = useMemo(() => {
    let best = 0;
    preds.forEach((p, i) => { if (p.denial_probability > preds[best].denial_probability) best = i; });
    return best;
  }, [preds]);
  const [idx, setIdx] = useState(0);
  useEffect(() => setIdx(topIdx), [claim, topIdx]);

  if (!claim || preds.length === 0) return <Placeholder icon="sparkles">Submit a claim on the Overview tab to see SHAP explanations.</Placeholder>;

  const { result, payload } = claim;
  const ksa = region === 'ksa';
  const pred = preds[Math.min(idx, preds.length - 1)];
  const contribs = fromActivityIndex(result, idx);
  const finalVal = finalLogOddsForActivity(result, idx);
  const actPct = pred.denial_probability * 100;
  const top = contribs[0];
  const highFlags = contribs.filter(c => Math.abs(c.value) >= 0.05);
  const revised = Math.max(Math.round(100 / (1 + Math.exp(-(finalVal - Math.abs(top?.value ?? 0))))), 2);
  const gross = Number(itemGross(lineItems(payload)[idx]) ?? 0);
  const grossFeature = contribs.find(c => c.feature === 'activity_gross');
  const showWaterfall = pred.predicted_denial && contribs.length > 0;

  return (
    <div className="stack">
      <div className="toolbar">
        <label className="toolbar-field">
          <span>Analysing activity</span>
          <select value={idx} onChange={e => setIdx(Number(e.target.value))}>
            {preds.map((p, i) => (
              <option key={i} value={i}>
                #{i + 1} · {p.activity_code}{ksa ? '' : ` · ${pretty(p.cpt_category ?? '')}`} · {(p.denial_probability * 100).toFixed(1)}% {p.predicted_denial ? '✗' : '✓'}{i === topIdx ? ' ★ Highest risk' : ''}
              </option>
            ))}
          </select>
        </label>
        <div className="toolbar-badges">
          {!ksa && <span className="tag">{pretty(pred.cpt_category || '—')}</span>}
          <Verdict denied={pred.predicted_denial} />
          {pred.predicted_denial && pred.predicted_denial_reason && <span className="reason-tag">{pred.predicted_denial_reason}</span>}
          <span className="muted small">Claim score <strong>{result.claim_summary.claim_denial_probability_pct.toFixed(1)}%</strong></span>
        </div>
      </div>

      <div className="kpi-grid">
        <Kpi label="Activity denial probability" value={`${actPct.toFixed(1)}%`} tone={riskLevel(pred.denial_probability)}
          sub={pred.predicted_denial ? '✗ Predicted denied' : '✓ Predicted approved'} />
        <Kpi label="Top driver" value={top ? displayName(top.feature) : '—'} title={top ? displayName(top.feature) : undefined}
          tone={!top ? 'neutral' : top.value > 0 ? 'high' : 'low'}
          sub={!top ? 'No SHAP data' : top.value > 0 ? '↑ Top denial driver' : '↓ Top approval driver'} />
        <Kpi label="High-impact drivers" value={String(highFlags.length)} tone={highFlags.length ? 'high' : 'neutral'}
          sub={highFlags.slice(0, 3).map(c => c.name.split(' ')[0]).join(' · ') || '|SHAP| ≥ 0.05'} />
        <Kpi label="If top driver fixed" value={`~${revised}%`} tone="low" sub="↓ Revised likelihood" />
      </div>

      <Card title={<>Reason model SHAP waterfall {showWaterfall && pred.predicted_denial_reason && <Badge tone="accent">{pred.predicted_denial_reason}</Badge>}</>}
        caption="Why the model predicts this denial reason for the selected activity. Red bars push toward the reason, green bars work against it.">
        {showWaterfall
          ? <Plot label="SHAP waterfall for the selected activity" build={w => waterfall(contribs, BASE_LOG_ODDS, finalVal, w)} deps={[result, idx]} initialHeight={360} />
          : <div className="approved-msg"><Icon name="check" size={20} /> This activity is predicted to be <strong>approved</strong>; no denial-reason SHAP is available.</div>}
      </Card>

      <div className="grid-2">
        <Card title="What influenced this activity" caption="Each dot is one factor. Right of zero raised the denial risk; left lowered it. Darker = stronger.">
          <Plot label="Feature impact dot plot" build={w => featureScatter(contribs, w)} deps={[result, idx]} initialHeight={320} />
        </Card>
        <Card title="Charge amount vs denial risk" caption="How the billed amount relates to denial risk. The diamond marks this activity.">
          <Plot label="Charge amount dependence" build={() => dependence(gross, grossFeature?.value ?? null)} deps={[result, idx]} initialHeight={340} />
        </Card>
      </div>

      <Card title="All activities — SHAP driver comparison" caption="Every activity side by side. Select a row to analyse it above.">
        <div className="table-wrap">
          <table className="table clickable">
            <thead>
              <tr><th className="num">#</th><th>Activity</th>{!ksa && <th>CPT category</th>}<th>Verdict</th><th>Denial reason</th><th>Top driver</th><th>2nd driver</th><th>3rd driver</th></tr>
            </thead>
            <tbody>
              {preds.map((p, i) => {
                const d = p.reason_drivers ?? [];
                return (
                  <tr key={i} className={`${i === idx ? 'row-active' : ''} ${p.predicted_denial ? 'row-denied' : ''}`}
                    onClick={() => setIdx(i)} tabIndex={0} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setIdx(i); } }}
                    aria-selected={i === idx}>
                    <td className="num">{i + 1}</td>
                    <td><code>{p.activity_code}</code></td>
                    {!ksa && <td><span className="tag">{pretty(p.cpt_category || '—')}</span></td>}
                    <td><Verdict denied={p.predicted_denial} short /></td>
                    <td>{p.predicted_denial && p.predicted_denial_reason ? <span className="reason-tag">{p.predicted_denial_reason}</span> : <span className="muted">—</span>}</td>
                    {[0, 1, 2].map(k => (
                      <td key={k}>{d[k] ? <ShapPill value={d[k].shap_value} positive={increases(d[k].impact)} label={displayName(d[k].feature)} /> : <span className="muted">—</span>}</td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>

      <Expander title="How to read these charts">
        <p><strong>Activity selector</strong> — pick any service line; every chart updates to that activity.</p>
        <p><strong>Waterfall</strong> — which factors pushed the model toward the predicted denial reason. Shown only for activities predicted denied.</p>
        <p><strong>What influenced this activity</strong> — right of centre raised denial risk, left reduced it; colour shows strength.</p>
        <p><strong>Charge amount vs denial risk</strong> — whether the billed amount raises or lowers the model's concern.</p>
        <p><strong>Denial reason</strong> — predicted by a separate model trained to classify why a claim is denied.</p>
      </Expander>
    </div>
  );
}
