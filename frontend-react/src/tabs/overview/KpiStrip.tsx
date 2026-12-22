import { useEffect, useState } from 'react';
import { Plot } from '../../components/Plot';
import { sparkline } from '../../lib/charts';
import { modelMetrics, type ModelMetrics } from '../../lib/api';
import { useApp } from '../../state/AppContext';
import { Icon } from '../../components/Icon';

const TREND = [58.1, 59.3, 60.0, 59.7, 61.2, 60.8, 62.1, 61.5, 63.0, 62.4, 61.9, 62.8, 63.5, 61.3];
const DATES = ['2026-11-26', '2026-11-27', '2026-11-28', '2026-11-29', '2026-11-30', '2026-12-01', '2026-12-02',
  '2026-12-03', '2026-12-04', '2026-12-05', '2026-12-06', '2026-12-07', '2026-12-08', '2026-12-09'];
const FALLBACK: Record<string, ModelMetrics> = {
  uae: { roc_auc: 0.8753, pr_auc: 0.8143, accuracy: 0.8087, precision: 0.7866 },
  ksa: { roc_auc: 0.574, pr_auc: 0.3803, accuracy: 0.6101, precision: 0.3834 },
};
const pct = (v?: number) => (v != null ? `${(v * 100).toFixed(1)}%` : '—');

export function KpiStrip() {
  const { region } = useApp();
  const [m, setM] = useState<ModelMetrics>(FALLBACK[region]);
  useEffect(() => { modelMetrics().then(d => { if (d) setM(d); }); }, []);

  return (
    <section aria-label="Live indicators">
      <div className="eyebrow"><span className="live-pulse" aria-hidden="true" />Live indicators</div>
      <div className="live-strip">
        <div className="live-card">
          <div className="live-label"><span className="live-icon"><Icon name="file-text" size={14} /></span>Claims processed</div>
          <div className="live-value">1,284</div>
          <div className="live-sub up">▲ 12 as of today</div>
        </div>
        <div className="live-card">
          <div className="live-label"><span className="live-icon"><Icon name="gauge" size={14} /></span>Avg denial score</div>
          <div className="live-value">61.4%</div>
          <div className="live-sub up">▲ 2.1% vs last week</div>
        </div>
        <div className="live-card">
          <div className="live-label"><span className="live-icon"><Icon name="trending-up" size={14} /></span>Denial trend · 14 days</div>
          <Plot label="Denial score trend over 14 days" build={() => sparkline(TREND, DATES)} deps={[]} initialHeight={48} />
          <div className="live-sub up">▲ 3.2% over 14 days</div>
        </div>
        <div className="live-card">
          <div className="live-label"><span className="live-icon"><Icon name="cpu" size={14} /></span>Model performance</div>
          <dl className="metric-grid">
            <dt>AUC-ROC</dt><dd>{pct(m.roc_auc)}</dd>
            <dt>PR-AUC</dt><dd>{pct(m.pr_auc)}</dd>
            <dt>Accuracy</dt><dd>{pct(m.accuracy)}</dd>
            <dt>Precision</dt><dd>{pct(m.precision)}</dd>
            <dt className="muted">Last trained</dt><dd>14/12/2026</dd>
            <dt className="muted">Retraining</dt><dd className="tone-medium">Next 3 months</dd>
          </dl>
        </div>
      </div>
    </section>
  );
}
