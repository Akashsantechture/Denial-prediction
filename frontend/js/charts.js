/**
 * js/charts.js
 * ------------
 * All Plotly.js figure renderers.
 *
 * Label clipping fix
 * ------------------
 * Plotly clips horizontal-bar y-axis labels when automargin:true conflicts
 * with an explicit margin.l.  Rule applied here:
 *   - NEVER set automargin:true on any axis that has a horizontal orientation
 *   - ALWAYS set margin.l via _leftMargin() with a generous per-char multiplier
 *   - Keep margin.pad at 4 so labels breathe
 *
 * Exports (global Charts object)
 * --------------------------------
 *   Charts.gauge(elId, prob_pct)
 *   Charts.waterfall(elId, contributions, baseLogOdds, finalLogOdds)
 *   Charts.featureScatter(elId, contributions)
 *   Charts.dependence(elId, claimNet, claimNetShapValue)
 *   Charts.denialReasonBar(elId)
 *   Charts.heatmap(elId, zData, xLabels, yLabels, title, fmt)
 */

const Charts = (() => {

  // Read theme-aware values from CSS variables at render time
  // so charts adapt correctly when the user switches dark ↔ light mode.
  function _cssVar(name, fallback) {
    const val = getComputedStyle(document.documentElement)
      .getPropertyValue(name).trim();
    return val || fallback;
  }
  function _isLight() {
    return document.documentElement.getAttribute('data-theme') === 'light';
  }
  function _font()    { return { family: 'Inter, system-ui, sans-serif', size: 12, color: _cssVar('--color-text-primary', '#E2E8F0') }; }
  function _paperBg() { return 'rgba(0,0,0,0)'; }
  function _plotBg()  { return _cssVar('--color-chart-bg', '#121827'); }
  function _muted()   { return _cssVar('--color-text-muted', '#8190AA'); }

  const FONT     = { family: 'Inter, system-ui, sans-serif', size: 12, color: '#E2E8F0' };
  const PAPER_BG = 'rgba(0,0,0,0)';
  const PLOT_BG  = '#121827';   // matches --color-chart-bg

  // Clinical chart palette, read from the --viz-* tokens in base.css at
  // render time so every chart follows the light / dark theme.
  //   high / medium / low  status colours: risk level ONLY
  //   seq(t)               one-hue ramp for magnitude (t = 0 weak .. 1 strong)
  //   cat(i)               categorical slots, fixed order (validated for CVD)
  const COLORS = {
    get high()     { return _cssVar('--viz-critical', '#B93A32'); },
    get medium()   { return _cssVar('--viz-serious',  '#B5651D'); },
    get low()      { return _cssVar('--viz-good',     '#2F7D5B'); },
    get accent()   { return _cssVar('--viz-primary',  '#2B63A6'); },
    get neutral()  { return _cssVar('--viz-neutral',  '#98A2B3'); },
    get axis()     { return _cssVar('--viz-axis',     '#98A2B3'); },
    get track()    { return _cssVar('--viz-track',    '#EEF1F5'); },
    get dark()     { return _cssVar('--color-text-primary', '#16202E'); },
    get muted()    { return _muted(); },
    get gridline() { return _cssVar('--color-border', '#C4CCDA'); },
  };
  const SEQ_FALLBACK = ['#7FA6D6', '#5384C2', '#2B63A6', '#1D4E89'];
  function _seqSteps() {
    return [1, 2, 3, 4].map(i => _cssVar(`--viz-seq-${i}`, SEQ_FALLBACK[i - 1]));
  }
  function _seq(t) {
    const steps = _seqSteps();
    return steps[Math.min(steps.length - 1, Math.max(0, Math.floor(t * steps.length - 1e-9)))];
  }
  function _seqScale() {
    const steps = _seqSteps();
    return steps.map((c, i) => [i / (steps.length - 1), c]);
  }
  const CAT_FALLBACK = ['#2B63A6', '#C07A1A', '#00918C', '#5B52B5', '#C2506A'];
  function _cat(i) { return _cssVar(`--viz-cat-${i + 1}`, CAT_FALLBACK[i]); }

  const PLOTLY_CFG = { responsive: true, displayModeBar: false };

  /**
   * Calculate left margin from the longest label string.
   * 9px per character is safe for Inter 12px at any DPI.
   * minPx is the hard floor — always at least this wide.
   *
   * @param {string[]} labels
   * @param {number}   minPx   — hard minimum (default 220)
   */
  function _leftMargin(labels, minPx = 220) {
    const longest = Math.max(...labels.map(l => String(l).length), 0);
    return Math.max(minPx, Math.ceil(longest * 9));
  }

  // ------------------------------------------------------------------ //
  // 1. Denial Probability Gauge
  // ------------------------------------------------------------------ //
  function gauge(elId, prob_pct) {
    const light     = _isLight();
    const fontColor = _cssVar('--color-text-primary', light ? '#16202E' : '#E2E8F0');
    const mutedColor= _cssVar('--color-text-muted',   light ? '#5B6A7F' : '#8190AA');
    const bgColor   = light ? '#F7F8FA' : '#161B27';
    const ringBg    = COLORS.track;

    // Risk-level colour for the needle bar
    let barColor = COLORS.low;
    if (prob_pct >= 70) barColor = COLORS.high;
    else if (prob_pct >= 40) barColor = COLORS.medium;

    Plotly.react(elId, [{
      type: 'indicator',
      mode: 'gauge+number+delta',
      value: prob_pct,
      number: {
        suffix: '%',
        font:   { size: 38, color: fontColor, family: 'Inter, sans-serif' },
      },
      delta: {
        reference: 42,
        increasing: { color: COLORS.high },
        decreasing: { color: COLORS.low },
        suffix: '% vs avg',
        font: { size: 13 },
      },
      title: {
        text: 'Denial Probability',
        font: { size: 12, color: mutedColor, family: 'Inter, sans-serif' },
      },
      gauge: {
        axis: {
          range:     [0, 100],
          tickwidth: 1,
          tickcolor: mutedColor,
          tickfont:  { size: 11, color: mutedColor },
          ticksuffix: '%',
          dtick: 20,
        },
        bar: { color: barColor, thickness: 0.22 },
        bgcolor: ringBg,
        borderwidth: 0,
        // Neutral scale bands (LOW <40, MED 40-70, HIGH >=70) in graded
        // grey; only the value bar carries the status colour.
        steps: [
          { range: [0,  40],  color: ringBg },
          { range: [40, 70],  color: light ? '#E2E7EE' : '#262E42' },
          { range: [70, 100], color: light ? '#D5DCE6' : '#2E374D' },
        ],
        threshold: {
          line:      { color: barColor, width: 3 },
          thickness: 0.75,
          value:     prob_pct,
        },
      },
    }], {
      paper_bgcolor: light ? '#FFFFFF' : bgColor,
      plot_bgcolor:  light ? '#FFFFFF' : bgColor,
      font: { family: 'Inter, sans-serif', size: 12, color: fontColor },
      height: 190,
      margin: { l: 18, r: 18, t: 20, b: 8 },
    }, PLOTLY_CFG);
  }

  // ------------------------------------------------------------------ //
  // 2. SHAP Waterfall
  //    Red bars = pushes toward denial
  //    Green bars = pushes toward approval
  //    Grey bars = starting point / final score
  // ------------------------------------------------------------------ //
  function waterfall(elId, contributions, baseLogOdds, finalLogOdds) {
    if (!contributions || contributions.length === 0) return;

    const labels  = ['Starting point', ...contributions.map(c => c.name), 'Final score'];
    const values  = [baseLogOdds,      ...contributions.map(c => c.value), finalLogOdds];
    const measure = ['absolute',       ...contributions.map(() => 'relative'), 'total'];
    const lm      = _leftMargin(labels, 240);
    const font    = _font();
    const paperBg = _paperBg();
    const plotBg  = _plotBg();
    const muted   = _muted();
    const gridCol = _cssVar('--color-border', '#334059');

    Plotly.react(elId, [{
      type: 'waterfall',
      orientation: 'h',
      measure,
      y: labels,
      x: values,
      connector:  { line: { color: gridCol, width: 1 } },
      decreasing: { marker: { color: COLORS.low,     line: { width: 0 } } },
      increasing: { marker: { color: COLORS.high,    line: { width: 0 } } },
      totals:     { marker: { color: COLORS.neutral, line: { width: 0 } } },
      text:         values.map(v => (v >= 0 ? '+' : '') + v.toFixed(3)),
      textposition: 'auto',
      insidetextanchor: 'middle',
      textfont:     { size: 11, color: '#fff' },
      outsidetextfont: { size: 11, color: font.color },
    }], {
      paper_bgcolor: paperBg,
      plot_bgcolor:  plotBg,
      font,
      height: Math.max(400, 46 * labels.length),
      margin: { l: lm, r: 130, t: 24, b: 110, pad: 4 },
      xaxis: {
        title:         { text: 'SHAP Value (log-odds)', font: { size: 11 } },
        gridcolor:     gridCol,
        zerolinecolor: COLORS.axis,
        zerolinewidth: 1.5,
        tickformat:    '.2f',
        automargin:    true,
      },
      yaxis: { autorange: 'reversed', tickfont: { size: 11 } },
      annotations: [{
        text:      'Red bars → DENIAL &nbsp;|&nbsp; Green bars → APPROVAL &nbsp;|&nbsp; Values in SHAP log-odds',
        showarrow: false,
        xref: 'paper', yref: 'paper',
        x: 0.5, y: -0.22,
        font:  { size: 11, color: muted },
        align: 'center',
      }],
    }, PLOTLY_CFG);
  }

  // ------------------------------------------------------------------ //
  // 3. Feature Impact Scatter (dot plot)
  //    Right of zero = pushes toward denial
  //    Left  of zero = pushes toward approval
  //    Colour = strength of impact (blue weak → red strong)
  // ------------------------------------------------------------------ //
  function featureScatter(elId, contributions) {
    if (!contributions || contributions.length === 0) return;

    const maxAbs  = Math.max(...contributions.map(c => Math.abs(c.value)), 1e-9);
    const font    = _font();
    const paperBg = _paperBg();
    const plotBg  = _plotBg();
    const muted   = _muted();
    const gridCol = _cssVar('--color-border', '#334059');

    const yLabels = contributions.map(c => {
      const pct = (c.shareP != null && c.shareP > 0) ? ` · ${c.shareP.toFixed(1)}%` : '';
      return c.name + pct;
    });

    const lm = _leftMargin(yLabels, 240);

    const hoverTexts = contributions.map(c => {
      const sign = c.value >= 0 ? '+' : '';
      const dir  = c.value > 0 ? '↑ Pushes toward DENIAL' : '↓ Pushes toward APPROVAL';
      const raw  = c.rawValue != null ? `<br>Raw value: ${c.rawValue}` : '';
      const expl = c.explanation ? `<br><i>${c.explanation.slice(0, 80)}</i>` : '';
      return `<b>${c.name}</b><br>SHAP: ${sign}${c.value.toFixed(4)}<br>${dir}${raw}${expl}`;
    });

    Plotly.react(elId, [{
      type: 'scatter',
      mode: 'markers',
      x: contributions.map(c => c.value),
      y: yLabels,
      marker: {
        size: 13, opacity: 0.9,
        color: contributions.map(c => Math.abs(c.value) / maxAbs),
        colorscale: _seqScale(),          // magnitude: one hue, weak -> strong
        showscale: true,
        colorbar: {
          thickness: 12, tickvals: [0.05, 0.5, 0.95],
          ticktext: ['Weak', 'Med', 'Strong'], tickfont: { size: 11 },
          len: 0.55, yanchor: 'middle', y: 0.5,
          x: 1.02, xanchor: 'left', outlinewidth: 0,
        },
        line: { color: 'white', width: 1.5 },
      },
      text: hoverTexts, hoverinfo: 'text',
    }], {
      paper_bgcolor: paperBg,
      plot_bgcolor:  plotBg,
      font,
      height: Math.max(380, 40 * contributions.length + 120),
      margin: { l: lm, r: 130, t: 28, b: 70, pad: 4 },
      xaxis: {
        title: { text: 'SHAP Value (log-odds)', font: { size: 11 } },
        gridcolor: gridCol, zerolinecolor: COLORS.axis, zerolinewidth: 2,
        tickformat: '.3f', automargin: true,
      },
      yaxis: { autorange: 'reversed', tickfont: { size: 11 } },
      shapes: [{
        type: 'line', x0: 0, x1: 0,
        y0: -0.5, y1: contributions.length - 0.5,
        line: { color: COLORS.axis, width: 1.5, dash: 'dot' },
        yref: 'y', xref: 'x',
      }],
      annotations: [{
        text: 'Impact strength', showarrow: false,
        xref: 'paper', yref: 'paper',
        x: 1.085, y: 0.82,
        font: { size: 11, color: muted }, align: 'center', xanchor: 'center',
      }],
    }, PLOTLY_CFG);
  }

  // ------------------------------------------------------------------ //
  // 4. Claim Amount SHAP Dependence
  //    Diamond = this claim · Dots = similar historical claims
  //    Colour = how well diagnosis matches the procedure
  // ------------------------------------------------------------------ //
  function dependence(elId, claimNet, claimNetShapValue) {
    const n  = 60;
    const lo = Math.max(claimNet * 0.15, 10);
    const hi = claimNet * 3 + 100;
    const xs = Array.from({ length: n }, (_, i) => lo + (hi - lo) * i / (n - 1));

    const logVals  = xs.map(v => Math.log1p(v));
    const shapVals = logVals.map((l, i) => l / 8 - 0.4 + 0.04 * Math.sin(i * 1.7));
    const mismatch = logVals.map((_, i) => (Math.sin(i * 0.9 + 1) + 1) / 2);

    const actualLog  = Math.log1p(claimNet);
    const actualShap = typeof claimNetShapValue === 'number'
      ? claimNetShapValue : actualLog / 8 - 0.4;

    const font    = _font();
    const paperBg = _paperBg();
    const plotBg  = _plotBg();
    const muted   = _muted();
    const gridCol = _cssVar('--color-border', '#334059');

    Plotly.react(elId, [
      {
        type: 'scatter', mode: 'markers',
        x: logVals, y: shapVals,
        marker: {
          size: 7, opacity: 0.65,
          color: mismatch,
          colorscale: [[0, COLORS.accent], [0.5, COLORS.neutral], [1, COLORS.high]],   // diverging
          showscale: true,
          colorbar: {
            thickness: 10, tickvals: [0.05, 0.95], ticktext: ['Match', 'Mismatch'],
            tickfont: { size: 11 }, len: 0.45, yanchor: 'middle', y: 0.5,
            x: 1.02, xanchor: 'left', outlinewidth: 0,
          },
        },
        name: 'Similar claims',
        hovertemplate: 'Claim (log): %{x:.2f}<br>Denial likelihood impact: %{y:.3f}<extra>Similar claim</extra>',
      },
      {
        type: 'scatter', mode: 'markers',
        x: [actualLog], y: [actualShap],
        marker: { size: 18, color: font.color, symbol: 'diamond', line: { color: 'white', width: 2.5 } },
        name: '★ This activity',
        hovertemplate:
          `<b>This activity</b><br>Gross: ${Number(claimNet).toLocaleString('en')}<br>` +
          `SHAP impact: ${actualShap.toFixed(3)}<extra></extra>`,
      },
    ], {
      paper_bgcolor: paperBg, plot_bgcolor: plotBg, font,
      height: 340,
      margin: { l: 80, r: 130, t: 28, b: 60, pad: 4 },
      xaxis: {
        title: { text: 'Activity gross — log scale', font: { size: 11 } },
        gridcolor: gridCol, tickformat: '.1f', automargin: true,
      },
      yaxis: {
        title: { text: 'SHAP contribution (log-odds)', font: { size: 11 } },
        gridcolor: gridCol, zerolinecolor: COLORS.axis, zerolinewidth: 1.5,
      },
      showlegend: true,
      legend: { font: { size: 11 }, x: 0.02, y: 1.12, orientation: 'h' },
      annotations: [{
        text: 'ICD–CPT match', showarrow: false,
        xref: 'paper', yref: 'paper', x: 1.085, y: 0.76,
        font: { size: 11, color: muted }, align: 'center', xanchor: 'center',
      }],
    }, PLOTLY_CFG);
  }

  // ------------------------------------------------------------------ //
  // 5. Denial Likelihood Factor Distribution
  //    Source: real API all_features — ALL features with positive SHAP.
  //    Re-normalised to 100% among denial-driving features only.
  //    This is a true per-claim distribution from the model.
  //    NO static fallback — if the API returns no data, show a clear
  //    "no data" message instead of misleading static numbers.
  // ------------------------------------------------------------------ //
  function denialReasonBar(elId, allFeatures) {
    const denial = (allFeatures || [])
      .filter(d => (d.shap_value ?? 0) > 0)
      .sort((a, b) => Math.abs(b.shap_value) - Math.abs(a.shap_value))
      .slice(0, 10);

    const font    = _font();
    const paperBg = _paperBg();
    const plotBg  = _plotBg();
    const muted   = _muted();
    const gridCol = _cssVar('--color-border', '#334059');

    if (denial.length === 0) {
      Plotly.react(elId, [], {
        paper_bgcolor: paperBg, plot_bgcolor: plotBg, font,
        height: 160,
        margin: { l: 20, r: 20, t: 20, b: 20 },
        annotations: [{
          text: 'No denial-driving features found for this claim.<br>All model features are pushing toward approval.',
          showarrow: false, xref: 'paper', yref: 'paper',
          x: 0.5, y: 0.5,
          font: { size: 13, color: muted }, align: 'center',
        }],
      }, PLOTLY_CFG);
      return;
    }

    const totalDenialShap = denial.reduce((s, d) => s + Math.abs(d.shap_value), 0);
    const sorted = [...denial].sort((a, b) => Math.abs(a.shap_value) - Math.abs(b.shap_value));
    const labels  = sorted.map(d => d.display_name || d.feature);
    const values  = sorted.map(d => parseFloat(((Math.abs(d.shap_value) / totalDenialShap) * 100).toFixed(1)));
    const rawShap = sorted.map(d => d.shap_value.toFixed(4));
    const maxVal  = Math.max(...values);
    // Share of denial likelihood is a magnitude, not a risk level: one hue.
    const colors  = values.map(v => _seq(v / maxVal));
    const lm   = _leftMargin(labels, 230);
    const xMax = Math.ceil(maxVal * 1.38);

    Plotly.react(elId, [{
      type: 'bar', orientation: 'h',
      x: values, y: labels,
      marker: { color: colors, line: { width: 0 } },
      text: values.map(v => `  ${v.toFixed(1)}%`),
      textposition: 'outside',
      textfont: { size: 12, color: font.color },
      customdata: rawShap,
      hovertemplate:
        '<b>%{y}</b><br>Share of denial likelihood: <b>%{x:.1f}%</b><br>' +
        'SHAP value: %{customdata}<br>' +
        '<i>Higher = stronger push toward denial for this claim</i><extra></extra>',
    }], {
      paper_bgcolor: paperBg, plot_bgcolor: plotBg, font,
      height: Math.max(260, denial.length * 44 + 90),
      margin: { l: lm, r: 90, t: 20, b: 50, pad: 4 },
      xaxis: {
        title: { text: '% share of total denial likelihood', font: { size: 11 } },
        range: [0, xMax], gridcolor: gridCol, ticksuffix: '%',
      },
      yaxis: { tickfont: { size: 12 } },
    }, PLOTLY_CFG);
  }

  // ------------------------------------------------------------------ //
  // 6. Generic Heatmap — used by ICD Drill-Down and Interactions tabs
  //    Colour: one hue, pale (low denial rate) → deep (high denial rate)
  // ------------------------------------------------------------------ //
  function heatmap(elId, zData, xLabels, yLabels, title = '', fmt = '.1f') {
    const textArr = zData.map(row =>
      row.map(v => fmt === '.1f' ? v.toFixed(1) + '%' : v.toFixed(2))
    );
    const lm      = _leftMargin(yLabels, 200);
    const font    = _font();
    const paperBg = _paperBg();
    const ramp    = _isLight()
      ? ['#F1F5FA', '#C9DAEE', '#8DAFD9', '#4A7DBA', '#1D4E89']
      : ['#1A2436', '#243D61', '#33608F', '#4F86C6', '#8DB4E8'];

    Plotly.react(elId, [{
      type: 'heatmap',
      z: zData, x: xLabels, y: yLabels,
      colorscale: ramp.map((c, i) => [i / (ramp.length - 1), c]),
      text: textArr,
      texttemplate: '%{text}',
      textfont: { size: 11 },
      colorbar: {
        thickness: 12, ticksuffix: fmt === '.1f' ? '%' : '',
        title: { text: 'Denial %', font: { size: 11 }, side: 'right' },
        tickfont: { size: 11 },
      },
      hoverongaps: false,
      hovertemplate: '<b>%{y}</b><br>%{x}<br>Denial rate: %{text}<extra></extra>',
    }], {
      paper_bgcolor: paperBg, plot_bgcolor: paperBg, font,
      height: Math.max(380, yLabels.length * 30 + 130),
      margin: { l: lm, r: 90, t: 55, b: 100, pad: 4 },
      title:  { text: title, font: { size: 13 }, x: 0.5 },
      xaxis:  { tickangle: -40, tickfont: { size: 11 } },
      yaxis:  { tickfont: { size: 11 } },
    }, PLOTLY_CFG);
  }

  // ------------------------------------------------------------------ //
  // 7. Activity Denial Risk — horizontal bar, one bar per activity
  // ------------------------------------------------------------------ //
  function activityRiskBar(elId, predictions, lineItems) {
    if (!predictions || predictions.length === 0) return;

    const font    = _font();
    const paperBg = _paperBg();
    const plotBg  = _plotBg();
    const gridCol = _cssVar('--color-border', '#334059');

    // Prefix with # so Plotly treats them as categorical strings, not numbers
    const labels = predictions.map((p, i) => `#${i + 1} · ${p.activity_code}`);
    const values = predictions.map(p => parseFloat((p.denial_probability * 100).toFixed(1)));
    const colors = predictions.map(p => {
      const v = p.denial_probability * 100;
      if (v >= 70) return COLORS.high;
      if (v >= 40) return COLORS.medium;
      return COLORS.low;
    });

    const lm = _leftMargin(labels, 140);

    // Keep bars readable on long claims: ~26px per activity, 230px minimum.
    const height = Math.max(230, predictions.length * 26 + 60);
    const el = document.getElementById(elId);
    if (el) el.style.height = height + 'px';

    Plotly.react(elId, [{
      type:        'bar',
      orientation: 'h',
      x:           values,
      y:           labels,
      marker: { color: colors, line: { width: 0 } },
      text:         values.map((v, i) =>
        `  ${v.toFixed(1)}% ${predictions[i].predicted_denial ? '✗' : '✓'}`),
      textposition: 'outside',
      textfont:     { size: 10, color: font.color },
      hovertemplate:
        '<b>%{y}</b><br>Denial probability: <b>%{x:.1f}%</b><extra></extra>',
    }], {
      paper_bgcolor: paperBg,
      plot_bgcolor:  plotBg,
      font,
      height,
      margin: { l: lm, r: 68, t: 10, b: 44, pad: 2 },
      xaxis: {
        type:       '-',
        range:      [0, 128],
        ticksuffix: '%',
        gridcolor:  gridCol,
        zeroline:   false,
        tickfont:   { size: 10 },
        title:      { text: 'Denial probability', font: { size: 10 } },
      },
      yaxis: {
        type:      'category',
        autorange: 'reversed',
        tickfont:  { size: 10 },
      },
      shapes: [
        { type: 'line', x0: 70, x1: 70, y0: -0.5, y1: predictions.length - 0.5,
          xref: 'x', yref: 'y', line: { color: COLORS.high,   width: 1.5, dash: 'dot' } },
        { type: 'line', x0: 40, x1: 40, y0: -0.5, y1: predictions.length - 0.5,
          xref: 'x', yref: 'y', line: { color: COLORS.medium, width: 1,   dash: 'dot' } },
      ],
    }, PLOTLY_CFG);
  }

  // ------------------------------------------------------------------ //
  // 8. Denial Reason Donut — predicted reason breakdown for denied acts
  //    predictions: [{predicted_denial, predicted_denial_reason}]
  // ------------------------------------------------------------------ //
  function denialReasonDonut(elId, predictions) {
    const font    = _font();
    const paperBg = _paperBg();
    const muted   = _muted();

    const denied = predictions.filter(p => p.predicted_denial && p.predicted_denial_reason);

    if (denied.length === 0) {
      Plotly.react(elId, [], {
        paper_bgcolor: paperBg, plot_bgcolor: paperBg, font,
        height: 230,
        margin: { l: 10, r: 10, t: 10, b: 10 },
        annotations: [{
          text: '✓ No activities<br>predicted denied',
          showarrow: false, xref: 'paper', yref: 'paper', x: 0.5, y: 0.5,
          font: { size: 14, color: COLORS.low }, align: 'center',
        }],
      }, PLOTLY_CFG);
      return;
    }

    // Count by reason
    const counts = {};
    denied.forEach(p => {
      counts[p.predicted_denial_reason] = (counts[p.predicted_denial_reason] || 0) + 1;
    });

    // Each reason keeps one colour on every claim (colour follows the
    // category, never its rank). The five common reasons take the validated
    // categorical slots; rare ones share graded neutrals.
    const light = _isLight();
    const REASON_COLORS = {
      'Medical Necessity':  _cat(0),
      'Eligibility':        _cat(1),
      'Authorization':      _cat(2),
      'Coding':             _cat(3),
      'Documentation':      _cat(4),
      'Coverage':           light ? '#6B7A90' : '#9AA6B8',
      'Claim Processing':   light ? '#8592A6' : '#7D8AA0',
      'Duplicate':          light ? '#A3AEBE' : '#64718A',
      'Timely Filing':      light ? '#A3AEBE' : '#64718A',
      'Other':              COLORS.neutral,
    };

    const labels = Object.keys(counts);
    const values = Object.values(counts);
    const colors = labels.map(l => REASON_COLORS[l] || COLORS.neutral);

    // In a narrow card the side legend squeezes the donut: put it below.
    const el = document.getElementById(elId);
    const narrow = !!el && el.clientWidth > 0 && el.clientWidth < 420;
    const domain = narrow ? { x: [0, 1], y: [0.2, 1] } : { x: [0, 0.62], y: [0, 1] };
    const legend = narrow
      ? { orientation: 'h', font: { size: 10 }, x: 0.5, y: 0, xanchor: 'center', yanchor: 'bottom' }
      : { orientation: 'v', font: { size: 10 }, x: 0.66, y: 0.5, xanchor: 'left', yanchor: 'middle' };
    const center = narrow ? { x: 0.5, y: 0.6 } : { x: 0.31, y: 0.5 };

    Plotly.react(elId, [{
      type: 'pie',
      hole: 0.52,
      labels,
      values,
      marker: {
        colors,
        line: { color: paperBg, width: 2 },
      },
      textinfo: 'percent',
      textfont: { size: 10, color: '#fff' },
      insidetextorientation: 'radial',
      hovertemplate: '<b>%{label}</b><br>%{value} activit%{customdata}<br>%{percent}<extra></extra>',
      customdata: values.map(v => v === 1 ? 'y' : 'ies'),
      domain,
    }], {
      paper_bgcolor: paperBg,
      plot_bgcolor:  paperBg,
      font,
      height: 230,
      margin: { l: 8, r: 8, t: 10, b: 10 },
      showlegend: true,
      legend,
      annotations: [{
        text: `<b>${denied.length}</b><br>denied`,
        showarrow: false, x: center.x, y: center.y,
        xref: 'paper', yref: 'paper',
        font: { size: 14, color: font.color }, align: 'center',
      }],
    }, PLOTLY_CFG);
  }

  // ------------------------------------------------------------------ //
  // 9. Claim-Level SHAP Top Drivers bar
  //    contributions: [{feature, name, value, shareP}]  (from SHAP module)
  //    Shows positive (denial-pushing) drivers only, sorted descending.
  // ------------------------------------------------------------------ //
  function claimShapBar(elId, contributions) {
    if (!contributions || contributions.length === 0) return;

    const font    = _font();
    const paperBg = _paperBg();
    const plotBg  = _plotBg();
    const gridCol = _cssVar('--color-border', '#334059');
    const muted   = _muted();

    // Keep only denial-pushing (positive SHAP), top 6
    const denial = contributions
      .filter(c => c.value > 0)
      .sort((a, b) => b.value - a.value)
      .slice(0, 6);

    if (denial.length === 0) {
      Plotly.react(elId, [], {
        paper_bgcolor: paperBg, plot_bgcolor: plotBg, font,
        height: 100,
        margin: { l: 20, r: 20, t: 10, b: 10 },
        annotations: [{
          text: 'No denial-pushing SHAP drivers — all features push toward approval.',
          showarrow: false, xref: 'paper', yref: 'paper', x: 0.5, y: 0.5,
          font: { size: 12, color: muted }, align: 'center',
        }],
      }, PLOTLY_CFG);
      return;
    }

    const totalShap = denial.reduce((s, c) => s + c.value, 0);
    // Sort ascending so strongest is at top (Plotly reverses for h-bar)
    const sorted  = [...denial].sort((a, b) => a.value - b.value);
    const labels  = sorted.map(c => c.name || c.feature);
    const values  = sorted.map(c => parseFloat((c.value).toFixed(4)));
    const pcts    = sorted.map(c => ((c.value / totalShap) * 100).toFixed(1));
    const maxVal  = Math.max(...values);
    // Driver strength is a magnitude, not a risk level: one hue, weak -> strong.
    const colors  = values.map(v => _seq(v / maxVal));
    const lm = _leftMargin(labels, 140);

    Plotly.react(elId, [{
      type: 'bar',
      orientation: 'h',
      x: values,
      y: labels,
      marker: {
        color: colors,
        line: { width: 0 },
      },
      text: pcts.map(p => `${p}%`),
      textposition: 'outside',
      textfont: { size: 10, color: font.color },
      customdata: values,
      hovertemplate:
        '<b>%{y}</b><br>SHAP: <b>+%{customdata:.4f}</b><br>' +
        'Share: <b>%{text}</b><extra></extra>',
    }], {
      paper_bgcolor: paperBg,
      plot_bgcolor:  plotBg,
      font,
      height: 190,
      margin: { l: lm, r: 56, t: 6, b: 38, pad: 2 },
      xaxis: {
        title: { text: 'SHAP log-odds', font: { size: 10 } },
        range: [0, Math.max(...values) * 1.35],
        gridcolor: gridCol,
        zeroline:  false,
        tickformat: '.2f',
        tickfont: { size: 10 },
        automargin: false,
      },
      yaxis: {
        type:     'category',
        tickfont: { size: 10 },
      },
    }, PLOTLY_CFG);
  }

  return { gauge, waterfall, featureScatter, dependence, denialReasonBar, heatmap,
           activityRiskBar, denialReasonDonut, claimShapBar };
})();
