import { useEffect, useMemo, useState } from 'react';
import { Plot } from '../components/Plot';
import { Card, Expander, Placeholder, Segmented, ShapPill } from '../components/ui';
import { Icon } from '../components/Icon';
import { heatmap, pairMatrix, tripleBar } from '../lib/charts';
import { cptGroupFromCode, icdGroupFromCode, itemCode, lineItems, pretty, riskLevel } from '../lib/codes';
import {
  CPT_GROUPS, DIR_LABELS, ICD_GROUPS, PAIRS, populationMatrix, rankedCombos, shortLabel, topDrivers, type Combo, type Direction,
} from '../lib/interactions';
import { driversOf } from '../lib/shap';
import { useApp } from '../state/AppContext';

const DEPTH_LABEL: Record<number, string> = { 2: '1:1 — Pairwise', 3: '1:1:1 — Triple', 4: '1:1:1:1 — Quad' };
const sign = (v: number) => `${v >= 0 ? '+' : ''}${v.toFixed(3)}`;

function DirBadge({ dir }: { dir: Direction }) {
  return <span className={`dir-badge dir-${dir}`}>{DIR_LABELS[dir]}</span>;
}

function ComboTable({ combos, k }: { combos: Combo[]; k: number }) {
  const letters = ['A', 'B', 'C', 'D'].slice(0, k);
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr><th className="num">#</th><th>Combination</th>{letters.map(l => <th key={l}>SHAP {l}</th>)}<th>Combined</th><th>Direction</th></tr>
        </thead>
        <tbody>
          {combos.map((c, i) => (
            <tr key={c.label} className={i === 0 ? 'row-dominant' : ''}>
              <td className="num">{i + 1}</td>
              <td className="wrap">{c.label}</td>
              {c.shaps.map((s, j) => <td key={j}><ShapPill value={s} positive={c.positive[j]} /></td>)}
              <td><strong className={c.combined >= 0 ? 'tone-high' : 'tone-low'}>{sign(c.combined)}</strong></td>
              <td><DirBadge dir={c.direction} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function InteractionsTab() {
  const { claim } = useApp();
  const preds = claim?.result.predictions ?? [];
  const defaultIdx = useMemo(() => {
    const pool = preds.map((p, i) => ({ p, i }));
    const denied = pool.filter(x => x.p.predicted_denial);
    return (denied.length ? denied : pool).sort((a, b) => b.p.denial_probability - a.p.denial_probability)[0]?.i ?? 0;
  }, [preds]);
  const [idx, setIdx] = useState(0);
  const [depth, setDepth] = useState<2 | 3 | 4>(2);
  useEffect(() => setIdx(defaultIdx), [claim, defaultIdx]);

  const pred = preds[idx];
  const drivers = topDrivers(driversOf(pred));
  const combos = useMemo(() => rankedCombos(drivers, depth), [drivers, depth]);

  const activeIcd = claim ? icdGroupFromCode(claim.payload.primary_diagnosis_code) : null;
  const activeCpt = claim ? cptGroupFromCode(itemCode(lineItems(claim.payload)[0])) : null;
  const popZ = useMemo(() => populationMatrix(), []);

  let live: JSX.Element;
  if (!claim || !pred) {
    live = <Placeholder icon="zap">Submit a claim to activate live interaction analysis.</Placeholder>;
  } else if (!pred.predicted_denial) {
    live = (
      <>
        <div className="live-header tone-low">
          <span className="live-badge bg-low"><Icon name="check" size={11} /> Approved</span>
          <span>Activity #{idx + 1} · <code>{pred.activity_code}</code> · {(pred.denial_probability * 100).toFixed(1)}% denial risk</span>
        </div>
        <div className="approved-msg"><Icon name="check" size={20} />
          <div><strong>Activity #{idx + 1} ({pred.activity_code}) is predicted to be approved.</strong><br />
            <span className="muted small">Interaction analysis applies to denied activities with a predicted reason. Pick a denied activity above.</span></div>
        </div>
      </>
    );
  } else if (drivers.length === 0 || drivers.length < depth) {
    live = (
      <Placeholder icon="zap">
        {drivers.length === 0
          ? `No SHAP drivers were returned for activity #${idx + 1} (${pred.activity_code}).`
          : `Only ${drivers.length} SHAP driver(s) for activity #${idx + 1}: a ${depth}-way view needs ${depth}. Choose a shallower depth or another activity.`}
      </Placeholder>
    );
  } else {
    const head = combos[0];
    const lvl = riskLevel(pred.denial_probability);
    const labels = drivers.map(d => shortLabel(d.feature));
    const z = drivers.map((a, r) => drivers.map((b, c) => parseFloat((r === c ? a.shap_value : a.shap_value + b.shap_value).toFixed(3))));
    const topSet = drivers.slice(0, depth);
    const topCombined = topSet.reduce((s, d) => s + d.shap_value, 0);
    live = (
      <>
        <div className={`live-header tone-${lvl}`}>
          <div className="live-left">
            <span className={`live-badge bg-${lvl}`}><Icon name="zap" size={11} /> Live</span>
            <span>Activity #{idx + 1} · <code>{pred.activity_code}</code> · {(pred.denial_probability * 100).toFixed(1)}% denial risk</span>
            <span className="muted small">{DEPTH_LABEL[depth]}</span>
          </div>
          <div className="live-right">
            <span className="muted small">Dominant:</span>
            <strong>{topSet.map(d => shortLabel(d.feature)).join(' × ')}</strong>
            <span className={topCombined >= 0 ? 'tone-high' : 'tone-low'}>Combined {sign(topCombined)}</span>
          </div>
        </div>

        {depth === 2 && (
          <div className="grid-2 break-wide">
            <Card title="Factor pair risk matrix" caption="Diagonal cells: each factor alone. Other cells: the combined effect of two factors.">
              <Plot label="Factor pair matrix" build={w => pairMatrix(z, labels, w)} deps={[pred, depth]} initialHeight={360} />
            </Card>
            <Card title={`Top factor pairs — ${combos.length} combinations`}>
              <ComboTable combos={combos} k={2} />
            </Card>
          </div>
        )}
        {depth === 3 && (
          <Card title={`Triple factor combinations — ${combos.length}`} caption="Three factors together; bar length shows how strongly the combination moves denial risk.">
            <Plot label="Triple factor combinations" build={w => tripleBar(combos, w)} deps={[pred, depth]} initialHeight={300} />
            <ComboTable combos={combos} k={3} />
          </Card>
        )}
        {depth === 4 && head && (
          <>
            <div className={`quad-card tone-${head.combined >= 0.5 ? 'high' : head.combined >= 0.2 ? 'medium' : 'low'}`}>
              <div className="quad-title"><Icon name="zap" size={13} /> Dominant 4-way combination</div>
              <div className="quad-combo">{head.label}</div>
              <div className="quad-meta"><strong className={head.combined >= 0 ? 'tone-high' : 'tone-low'}>Combined SHAP {sign(head.combined)}</strong><DirBadge dir={head.direction} /></div>
              <div className="quad-factors">
                {head.features.map((f, i) => <span key={f} className="quad-factor">{shortLabel(f)} <ShapPill value={head.shaps[i]} positive={head.positive[i]} /></span>)}
              </div>
            </div>
            <Card title={`All quad combinations — ${combos.length}`}><ComboTable combos={combos} k={4} /></Card>
          </>
        )}
      </>
    );
  }

  return (
    <div className="stack">
      <div className="toolbar">
        <label className="toolbar-field">
          <span>Activity</span>
          <select value={idx} onChange={e => setIdx(Number(e.target.value))} disabled={!claim}>
            {!claim && <option>Submit a claim to populate…</option>}
            {preds.map((p, i) => <option key={i} value={i}>#{i + 1} · {p.activity_code} · {(p.denial_probability * 100).toFixed(1)}% {p.predicted_denial ? '✗' : '✓'}</option>)}
          </select>
        </label>
        <div className="toolbar-field">
          <span>Interaction depth</span>
          <Segmented ariaLabel="Interaction depth" value={depth} onChange={v => setDepth(v)} options={[
            { value: 2, label: '1:1', title: 'Pairwise' }, { value: 3, label: '1:1:1', title: 'Triple' }, { value: 4, label: '1:1:1:1', title: 'Quad' },
          ]} />
        </div>
        <div className="toolbar-badges">
          <DirBadge dir="amplifying" /><DirBadge dir="conflicting" /><DirBadge dir="mixed" />
        </div>
      </div>

      {live}

      <Expander title="Population reference — model-level ICD × CPT interactions">
        {claim && <p className="muted small">This claim — ICD: {pretty(activeIcd ?? '')} · CPT: {pretty(activeCpt ?? '')}</p>}
        <h4 className="sub-title">Top interaction pairs</h4>
        <p className="muted small">Diagnosis × procedure category pairs that most often appear in denied claims. The pair matching this claim's diagnosis is highlighted.</p>
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th className="num">#</th><th>ICD category</th><th>CPT category</th><th className="num">Claims</th><th className="num">Avg ICD impact</th><th className="num">Avg CPT impact</th><th className="num">Combined</th></tr></thead>
            <tbody>
              {PAIRS.map((p, i) => (
                <tr key={i} className={p.icd === activeIcd ? 'row-active' : ''}>
                  <td className="num">{i + 1}</td><td>{pretty(p.icd)}</td><td>{pretty(p.cpt)}</td><td className="num">{p.claims}</td>
                  <td className="num">{p.icdImpact >= 0 ? '+' : ''}{p.icdImpact.toFixed(2)}%</td>
                  <td className="num">{p.cptImpact >= 0 ? '+' : ''}{p.cptImpact.toFixed(2)}%</td>
                  <td className="num"><strong>{p.combined.toFixed(2)}%</strong></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Card title="Diagnosis × procedure — combined risk" caption="Darker cells carry a stronger combined denial impact. Empty cells have no recorded pair.">
          <Plot label="ICD by CPT combined risk heatmap" build={w => heatmap(popZ, CPT_GROUPS.map(pretty), ICD_GROUPS.map(pretty), w, 'Impact %')} deps={[]} initialHeight={520} />
        </Card>
      </Expander>
    </div>
  );
}
