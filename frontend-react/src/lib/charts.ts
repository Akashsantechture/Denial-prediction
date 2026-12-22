// Plotly figure builders. Each returns { data, layout }; <Plot> supplies the
// width (measured from its container) so a chart always fits its card.
// Colours come from the --viz-* tokens, read when the figure is built, so
// charts follow the active theme.
import type { Contribution, Prediction } from '../types';

/* eslint-disable @typescript-eslint/no-explicit-any */
export interface Figure { data: any[]; layout: any }

export function cssVar(name: string, fallback: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
}
export const isLight = () => document.documentElement.getAttribute('data-theme') === 'light';

const FAMILY = 'Inter, system-ui, sans-serif';
const font = (size = 12) => ({ family: FAMILY, size, color: cssVar('--color-text-primary', '#E2E8F0') });
const muted = () => cssVar('--color-text-muted', '#8190AA');
const grid = () => cssVar('--color-border-light', '#273147');
const plotBg = () => cssVar('--color-chart-bg', '#121827');
const TRANSPARENT = 'rgba(0,0,0,0)';

export const COLORS = {
  get high() { return cssVar('--viz-critical', '#B93A32'); },
  get medium() { return cssVar('--viz-serious', '#B5651D'); },
  get low() { return cssVar('--viz-good', '#2F7D5B'); },
  get accent() { return cssVar('--viz-primary', '#2B63A6'); },
  get neutral() { return cssVar('--viz-neutral', '#98A2B3'); },
  get axis() { return cssVar('--viz-axis', '#98A2B3'); },
  get track() { return cssVar('--viz-track', '#EEF1F5'); },
};

const SEQ_FALLBACK = ['#7FA6D6', '#5384C2', '#2B63A6', '#1D4E89'];
const seqSteps = () => [1, 2, 3, 4].map(i => cssVar(`--viz-seq-${i}`, SEQ_FALLBACK[i - 1]));
/** One-hue ramp for magnitude: t = 0 weak .. 1 strong. */
export function seq(t: number) {
  const s = seqSteps();
  return s[Math.min(s.length - 1, Math.max(0, Math.floor(t * s.length - 1e-9)))];
}
const seqScale = () => { const s = seqSteps(); return s.map((c, i) => [i / (s.length - 1), c]); };
const CAT_FALLBACK = ['#2B63A6', '#C07A1A', '#00918C', '#5B52B5', '#C2506A'];
const cat = (i: number) => cssVar(`--viz-cat-${i + 1}`, CAT_FALLBACK[i]);

export const riskColor = (pct: number) => (pct >= 70 ? COLORS.high : pct >= 40 ? COLORS.medium : COLORS.low);

/** Left margin wide enough for the longest category label, capped to a share of the width. */
function leftMargin(labels: string[], width: number, minPx: number, maxShare = 0.45) {
  const longest = Math.max(0, ...labels.map(l => String(l).length));
  return Math.round(Math.min(Math.max(minPx, longest * 7.2 + 16), width * maxShare));
}

/** Shorten a label to fit a given pixel budget (Inter ~6.6 px/char at 11 px). */
function clip(label: string, px: number) {
  const max = Math.max(6, Math.floor(px / 6.6));
  return label.length > max ? label.slice(0, max - 1) + '…' : label;
}

function message(text: string, height: number, color = muted()): Figure {
  return {
    data: [],
    layout: {
      paper_bgcolor: TRANSPARENT, plot_bgcolor: TRANSPARENT, font: font(), height,
      margin: { l: 10, r: 10, t: 10, b: 10 },
      xaxis: { visible: false }, yaxis: { visible: false },
      annotations: [{ text, showarrow: false, xref: 'paper', yref: 'paper', x: 0.5, y: 0.5, font: { size: 13, color }, align: 'center' }],
    },
  };
}

// 1 ─ Denial probability gauge
export function gauge(pct: number): Figure {
  const light = isLight();
  const bar = riskColor(pct);
  const track = COLORS.track;
  return {
    data: [{
      type: 'indicator', mode: 'gauge+number+delta', value: pct,
      number: { suffix: '%', font: { size: 32, color: font().color, family: "'Plus Jakarta Sans', " + FAMILY } },
      delta: { reference: 42, increasing: { color: COLORS.high }, decreasing: { color: COLORS.low }, suffix: '% vs avg', font: { size: 11 }, position: 'bottom' },
      gauge: {
        axis: { range: [0, 100], tickwidth: 1, tickcolor: muted(), tickfont: { size: 10, color: muted() }, ticksuffix: '%', dtick: 20 },
        bar: { color: bar, thickness: 0.22 },
        bgcolor: track, borderwidth: 0,
        steps: [
          { range: [0, 40], color: track },
          { range: [40, 70], color: light ? '#DCE5EC' : '#223443' },
          { range: [70, 100], color: light ? '#CCD8E2' : '#2A3F50' },
        ],
        threshold: { line: { color: bar, width: 3 }, thickness: 0.75, value: pct },
      },
    }],
    layout: { paper_bgcolor: TRANSPARENT, font: font(), height: 210, margin: { l: 40, r: 40, t: 18, b: 4 } },
  };
}

// 2 ─ SHAP waterfall (horizontal)
export function waterfall(contribs: Contribution[], base: number, final: number, width: number): Figure {
  const labels = ['Starting point', ...contribs.map(c => c.name), 'Final score'];
  const values = [base, ...contribs.map(c => c.value), final];
  const lm = leftMargin(labels, width, 140);
  const shown = labels.map(l => clip(l, lm - 12));
  return {
    data: [{
      type: 'waterfall', orientation: 'h',
      measure: ['absolute', ...contribs.map(() => 'relative'), 'total'],
      y: shown, x: values,
      customdata: labels,
      connector: { line: { color: grid(), width: 1 } },
      decreasing: { marker: { color: COLORS.low } },
      increasing: { marker: { color: COLORS.high } },
      totals: { marker: { color: COLORS.neutral } },
      text: values.map(v => (v >= 0 ? '+' : '') + v.toFixed(3)),
      textposition: 'outside', cliponaxis: false,
      textfont: { size: 11, color: font().color },
      hovertemplate: '<b>%{customdata}</b><br>%{x:.4f}<extra></extra>',
    }],
    layout: {
      paper_bgcolor: TRANSPARENT, plot_bgcolor: plotBg(), font: font(),
      height: Math.max(320, 34 * labels.length + 90),
      margin: { l: lm, r: 70, t: 12, b: 50, pad: 4 },
      xaxis: { title: { text: 'SHAP value (log-odds)', font: { size: 11 } }, gridcolor: grid(), zerolinecolor: COLORS.axis, zerolinewidth: 1.5, tickformat: '.2f' },
      yaxis: { autorange: 'reversed', tickfont: { size: 11 }, type: 'category' },
      showlegend: false,
    },
  };
}

// 3 ─ Feature impact dot plot
export function featureScatter(contribs: Contribution[], width: number): Figure {
  if (contribs.length === 0) return message('No SHAP drivers for this activity.', 200);
  const maxAbs = Math.max(...contribs.map(c => Math.abs(c.value)), 1e-9);
  const labels = contribs.map(c => c.name + (c.shareP > 0 ? ` · ${c.shareP.toFixed(1)}%` : ''));
  const lm = leftMargin(labels, width, 120, 0.5);
  const hover = contribs.map(c =>
    `<b>${c.name}</b><br>SHAP: ${c.value >= 0 ? '+' : ''}${c.value.toFixed(4)}<br>` +
    `${c.value > 0 ? '↑ Pushes toward denial' : '↓ Pushes toward approval'}`);
  return {
    data: [{
      type: 'scatter', mode: 'markers',
      x: contribs.map(c => c.value), y: labels.map(l => clip(l, lm - 12)),
      marker: {
        size: 12, opacity: 0.95,
        color: contribs.map(c => Math.abs(c.value) / maxAbs), cmin: 0, cmax: 1,
        colorscale: seqScale(), showscale: true,
        colorbar: { thickness: 10, tickvals: [0.05, 0.5, 0.95], ticktext: ['Weak', 'Med', 'Strong'], tickfont: { size: 10 }, len: 0.6, outlinewidth: 0, title: { text: 'Strength', font: { size: 10 }, side: 'right' } },
        line: { color: cssVar('--color-surface', '#161B27'), width: 2 },
      },
      text: hover, hoverinfo: 'text',
    }],
    layout: {
      paper_bgcolor: TRANSPARENT, plot_bgcolor: plotBg(), font: font(),
      height: Math.max(300, 30 * contribs.length + 100),
      margin: { l: lm, r: 20, t: 12, b: 50, pad: 4 },
      xaxis: { title: { text: 'SHAP value (log-odds)', font: { size: 11 } }, gridcolor: grid(), zerolinecolor: COLORS.axis, zerolinewidth: 2, tickformat: '.2f' },
      yaxis: { autorange: 'reversed', tickfont: { size: 11 }, type: 'category' },
    },
  };
}

// 4 ─ Charge amount dependence (illustrative population vs this activity)
export function dependence(gross: number, shapValue: number | null): Figure {
  const n = 60;
  const lo = Math.max(gross * 0.15, 10);
  const hi = gross * 3 + 100;
  const xs = Array.from({ length: n }, (_, i) => lo + ((hi - lo) * i) / (n - 1));
  const logs = xs.map(v => Math.log1p(v));
  const shaps = logs.map((l, i) => l / 8 - 0.4 + 0.04 * Math.sin(i * 1.7));
  const mismatch = logs.map((_, i) => (Math.sin(i * 0.9 + 1) + 1) / 2);
  const actualLog = Math.log1p(gross);
  const actualShap = typeof shapValue === 'number' ? shapValue : actualLog / 8 - 0.4;
  return {
    data: [
      {
        type: 'scatter', mode: 'markers', x: logs, y: shaps, name: 'Similar claims',
        marker: {
          size: 8, opacity: 0.75, color: mismatch, cmin: 0, cmax: 1,
          colorscale: [[0, COLORS.accent], [0.5, COLORS.neutral], [1, COLORS.high]], showscale: true,
          colorbar: { thickness: 10, tickvals: [0.05, 0.95], ticktext: ['Match', 'Mismatch'], tickfont: { size: 10 }, len: 0.6, outlinewidth: 0, title: { text: 'ICD–CPT', font: { size: 10 }, side: 'right' } },
        },
        hovertemplate: 'Amount (log): %{x:.2f}<br>SHAP impact: %{y:.3f}<extra>Similar claim</extra>',
      },
      {
        type: 'scatter', mode: 'markers', x: [actualLog], y: [actualShap], name: 'This activity',
        marker: { size: 16, color: font().color, symbol: 'diamond', line: { color: cssVar('--color-surface', '#161B27'), width: 2 } },
        hovertemplate: `<b>This activity</b><br>Gross: ${Number(gross).toLocaleString('en')}<br>SHAP impact: ${actualShap.toFixed(3)}<extra></extra>`,
      },
    ],
    layout: {
      paper_bgcolor: TRANSPARENT, plot_bgcolor: plotBg(), font: font(), height: 340,
      margin: { l: 60, r: 20, t: 36, b: 50, pad: 4 },
      xaxis: { title: { text: 'Activity gross (log scale)', font: { size: 11 } }, gridcolor: grid(), tickformat: '.1f' },
      yaxis: { title: { text: 'SHAP contribution', font: { size: 11 } }, gridcolor: grid(), zerolinecolor: COLORS.axis, zerolinewidth: 1.5 },
      showlegend: true,
      legend: { font: { size: 11 }, x: 0, y: 1.1, orientation: 'h' },
    },
  };
}

// 5 ─ Heatmap (one hue, pale → deep)
export function heatmap(z: number[][], xLabels: string[], yLabels: string[], width: number, colorTitle = 'Impact', fmt: 'pct' | 'num' = 'num'): Figure {
  const ramp = isLight()
    ? ['#F1F5FA', '#C9DAEE', '#8DAFD9', '#4A7DBA', '#1D4E89']
    : ['#1A2436', '#243D61', '#33608F', '#4F86C6', '#8DB4E8'];
  const lm = leftMargin(yLabels, width, 120, 0.35);
  return {
    data: [{
      type: 'heatmap', z, x: xLabels, y: yLabels,
      colorscale: ramp.map((c, i) => [i / (ramp.length - 1), c]),
      text: z.map(r => r.map(v => (fmt === 'pct' ? `${v.toFixed(1)}%` : v ? v.toFixed(2) : ''))),
      texttemplate: '%{text}', textfont: { size: 10 },
      colorbar: { thickness: 10, tickfont: { size: 10 }, outlinewidth: 0, title: { text: colorTitle, font: { size: 10 }, side: 'right' } },
      xgap: 2, ygap: 2, hoverongaps: false,
      hovertemplate: '<b>%{y}</b> × %{x}<br>%{z:.2f}<extra></extra>',
    }],
    layout: {
      paper_bgcolor: TRANSPARENT, plot_bgcolor: TRANSPARENT, font: font(11),
      height: Math.max(360, yLabels.length * 26 + 130),
      margin: { l: lm, r: 20, t: 10, b: 110, pad: 4 },
      xaxis: { tickangle: -35, tickfont: { size: 10 } },
      yaxis: { tickfont: { size: 10 }, autorange: 'reversed' },
    },
  };
}

// 6 ─ Activity denial risk bars
export function activityRiskBar(preds: Prediction[], width: number): Figure {
  if (preds.length === 0) return message('No activities.', 200);
  const labels = preds.map((p, i) => `#${i + 1} · ${p.activity_code}`);
  const values = preds.map(p => parseFloat((p.denial_probability * 100).toFixed(1)));
  const lm = leftMargin(labels, width, 80, 0.4);
  const n = preds.length;
  return {
    data: [{
      type: 'bar', orientation: 'h', x: values, y: labels,
      marker: { color: values.map(riskColor) },
      text: values.map((v, i) => `${v.toFixed(1)}% ${preds[i].predicted_denial ? '✗' : '✓'}`),
      textposition: 'outside', cliponaxis: false,
      textfont: { size: 11, color: font().color },
      hovertemplate: '<b>%{y}</b><br>Denial probability: <b>%{x:.1f}%</b><extra></extra>',
    }],
    layout: {
      paper_bgcolor: TRANSPARENT, plot_bgcolor: plotBg(), font: font(),
      height: Math.max(220, n * 28 + 70), bargap: 0.35,
      margin: { l: lm, r: 64, t: 8, b: 44, pad: 4 },
      xaxis: { range: [0, 100], ticksuffix: '%', gridcolor: grid(), zeroline: false, tickfont: { size: 10 }, title: { text: 'Denial probability', font: { size: 10 } } },
      yaxis: { type: 'category', autorange: 'reversed', tickfont: { size: 11 } },
      shapes: [
        { type: 'line', x0: 70, x1: 70, y0: -0.5, y1: n - 0.5, xref: 'x', yref: 'y', line: { color: COLORS.high, width: 1.25, dash: 'dot' } },
        { type: 'line', x0: 40, x1: 40, y0: -0.5, y1: n - 0.5, xref: 'x', yref: 'y', line: { color: COLORS.medium, width: 1, dash: 'dot' } },
      ],
    },
  };
}

// 7 ─ Predicted denial reasons donut. Each reason keeps its colour on every claim.
export function reasonCounts(preds: Prediction[]) {
  const counts: Record<string, number> = {};
  preds.filter(p => p.predicted_denial && p.predicted_denial_reason)
    .forEach(p => { counts[p.predicted_denial_reason!] = (counts[p.predicted_denial_reason!] || 0) + 1; });
  return counts;
}

export function reasonColor(reason: string) {
  const light = isLight();
  const REASON: Record<string, string> = {
    'Medical Necessity': cat(0), Eligibility: cat(1), Authorization: cat(2), Coding: cat(3), Documentation: cat(4),
    Coverage: light ? '#6B7A90' : '#9AA6B8', 'Claim Processing': light ? '#8592A6' : '#7D8AA0',
    Duplicate: light ? '#A3AEBE' : '#64718A', 'Timely Filing': light ? '#A3AEBE' : '#64718A', Other: COLORS.neutral,
  };
  return REASON[reason] || COLORS.neutral;
}

/** Donut only; the legend is HTML beside it, so it can never overlap the ring. */
export function denialReasonDonut(preds: Prediction[]): Figure {
  const counts = reasonCounts(preds);
  const labels = Object.keys(counts);
  const values = Object.values(counts);
  const denied = values.reduce((s, v) => s + v, 0);
  if (denied === 0) return message('✓ No activities predicted denied', 200, COLORS.low);
  return {
    data: [{
      type: 'pie', hole: 0.58, labels, values, sort: false,
      marker: { colors: labels.map(reasonColor), line: { color: cssVar('--color-surface', '#161B27'), width: 2 } },
      textinfo: 'percent', textfont: { size: 10, color: '#fff' },
      customdata: values.map(v => (v === 1 ? 'y' : 'ies')),
      hovertemplate: '<b>%{label}</b><br>%{value} activit%{customdata}<br>%{percent}<extra></extra>',
    }],
    layout: {
      paper_bgcolor: TRANSPARENT, font: font(), height: 200,
      margin: { l: 4, r: 4, t: 4, b: 4 }, showlegend: false,
      annotations: [{ text: `<b>${denied}</b><br>denied`, showarrow: false, x: 0.5, y: 0.5, xref: 'paper', yref: 'paper', font: { size: 13, color: font().color } }],
    },
  };
}

// 8 ─ Claim-level top denial drivers
export function claimShapBar(contribs: Contribution[], width: number): Figure {
  const denial = contribs.filter(c => c.value > 0).sort((a, b) => b.value - a.value).slice(0, 6);
  if (denial.length === 0) return message('No denial-pushing drivers:<br>all features push toward approval.', 200);
  const total = denial.reduce((s, c) => s + c.value, 0);
  const sorted = [...denial].sort((a, b) => a.value - b.value);
  const labels = sorted.map(c => c.name || c.feature);
  const values = sorted.map(c => parseFloat(c.value.toFixed(4)));
  const max = Math.max(...values);
  const lm = leftMargin(labels, width, 100, 0.48);
  return {
    data: [{
      type: 'bar', orientation: 'h', x: values, y: labels.map(l => clip(l, lm - 10)),
      customdata: labels,
      marker: { color: values.map(v => seq(v / max)) },
      text: sorted.map(c => `${((c.value / total) * 100).toFixed(1)}%`),
      textposition: 'outside', cliponaxis: false,
      textfont: { size: 11, color: font().color },
      hovertemplate: '<b>%{customdata}</b><br>SHAP: <b>+%{x:.4f}</b><br>Share: <b>%{text}</b><extra></extra>',
    }],
    layout: {
      paper_bgcolor: TRANSPARENT, plot_bgcolor: plotBg(), font: font(),
      height: Math.max(200, denial.length * 30 + 60), bargap: 0.35,
      margin: { l: lm, r: 52, t: 6, b: 40, pad: 4 },
      xaxis: { title: { text: 'SHAP log-odds', font: { size: 10 } }, range: [0, max * 1.25], gridcolor: grid(), zeroline: false, tickformat: '.2f', tickfont: { size: 10 } },
      yaxis: { type: 'category', tickfont: { size: 11 } },
    },
  };
}

// 9 ─ Trend sparkline
export function sparkline(values: number[], dates: string[]): Figure {
  const c = COLORS.accent;
  return {
    data: [{ type: 'scatter', mode: 'lines', x: dates, y: values, line: { color: c, width: 2 }, fill: 'tozeroy', fillcolor: c + '22', hovertemplate: '%{x}<br>%{y:.1f}%<extra></extra>' }],
    layout: {
      margin: { l: 0, r: 0, t: 2, b: 2 }, paper_bgcolor: TRANSPARENT, plot_bgcolor: TRANSPARENT,
      xaxis: { visible: false }, yaxis: { visible: false, range: [Math.min(...values) - 2, Math.max(...values) + 1] },
      showlegend: false, height: 48,
    },
  };
}

// 10 ─ Factor pair matrix (diverging: protective ← neutral → amplifies denial)
export function pairMatrix(z: number[][], labels: string[], width: number): Figure {
  const absMax = Math.max(...z.flat().map(Math.abs), 0.01);
  const lm = leftMargin(labels, width, 100, 0.35);
  return {
    data: [{
      type: 'heatmap', z, x: labels, y: labels, zmin: -absMax, zmax: absMax,
      colorscale: [[0, COLORS.accent], [0.5, isLight() ? '#EEF1F5' : '#222A3C'], [1, COLORS.high]],
      colorbar: { thickness: 10, tickfont: { size: 10 }, outlinewidth: 0, title: { text: 'SHAP', font: { size: 10 }, side: 'right' } },
      text: z.map(r => r.map(v => (v >= 0 ? '+' : '') + v.toFixed(3))),
      texttemplate: '%{text}', textfont: { size: 11 }, xgap: 2, ygap: 2,
      hovertemplate: '<b>%{y}</b> × <b>%{x}</b><br>Combined SHAP: %{z:.3f}<extra></extra>',
    }],
    layout: {
      paper_bgcolor: TRANSPARENT, plot_bgcolor: TRANSPARENT, font: font(11),
      height: 360, margin: { l: lm, r: 20, t: 10, b: 100, pad: 4 },
      xaxis: { tickangle: -30 }, yaxis: { autorange: 'reversed' },
    },
  };
}

// 11 ─ Triple combinations bar
export function tripleBar(rows: { label: string; combined: number; direction: string }[], width: number): Figure {
  const lm = leftMargin(rows.map(r => r.label), width, 160, 0.55);
  const color = (d: string) => (d === 'amplifying' ? COLORS.high : d === 'conflicting' ? COLORS.low : COLORS.medium);
  return {
    data: [{
      type: 'bar', orientation: 'h', x: rows.map(r => r.combined), y: rows.map(r => clip(r.label, lm - 10)),
      customdata: rows.map(r => r.label),
      marker: { color: rows.map(r => color(r.direction)) },
      hovertemplate: '<b>%{customdata}</b><br>Combined SHAP: %{x:.3f}<extra></extra>',
    }],
    layout: {
      paper_bgcolor: TRANSPARENT, plot_bgcolor: plotBg(), font: font(11),
      height: Math.max(260, rows.length * 32 + 70), bargap: 0.3,
      margin: { l: lm, r: 30, t: 10, b: 46, pad: 4 },
      xaxis: { title: { text: 'Combined SHAP (log-odds)', font: { size: 11 } }, gridcolor: grid(), zerolinecolor: COLORS.axis, zerolinewidth: 1.5 },
      yaxis: { type: 'category', autorange: 'reversed', tickfont: { size: 11 } },
      showlegend: false,
    },
  };
}
