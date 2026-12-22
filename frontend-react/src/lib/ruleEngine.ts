// Local, rule-based answers used when the AI Analyst service is unavailable.
// Every answer is built from the prediction result already on screen.
import type { ClaimPayload, Contribution, Prediction, PredictResult } from '../types';
import { deriveIcdCategory, lineItems } from './codes';
import { DISPLAY_NAMES, BASE_LOG_ODDS, finalLogOdds, increases } from './shap';

export interface ChatContext {
  payload: ClaimPayload;
  result: PredictResult;
  contributions: Contribution[];
}

const name = (f: string) => DISPLAY_NAMES[f] || f;
const signed = (v: number, d = 4) => `${v >= 0 ? '+' : ''}${v.toFixed(d)}`;
const pctOf = (p: Prediction) => (p.denial_probability * 100).toFixed(1);
const plural = (n: number) => `activit${n === 1 ? 'y' : 'ies'}`;

export function secondaryDx(payload: ClaimPayload): string[] {
  const seen = new Set<string>();
  for (const a of lineItems(payload)) {
    for (const d of a.diagnoses ?? []) {
      if (d.diagnosis_type === 'secondary') seen.add(d.diagnosis_code);
    }
  }
  return [...seen];
}

function formatDrivers(p: Prediction, max = 5) {
  const drivers = (p.reason_drivers ?? p.top_drivers ?? []).slice(0, max);
  if (drivers.length === 0) return 'No SHAP driver data available.';
  return drivers.map((d, i) =>
    `${i + 1}. **${name(d.feature)}** — SHAP ${signed(d.shap_value)} · ${increases(d.impact) ? '↑ pushes toward this denial reason' : '↓ pushes away from this denial reason'}`,
  ).join('\n');
}

function activityBlock(p: Prediction, idx: number, ctx: ChatContext) {
  const a = lineItems(ctx.payload)[idx];
  const gross = a?.activity_gross != null ? `AED ${Number(a.activity_gross).toLocaleString('en', { minimumFractionDigits: 2 })}` : '—';
  const sec = (a?.diagnoses ?? []).filter(d => d.diagnosis_type === 'secondary').map(d => `\`${d.diagnosis_code}\``).join(', ') || '—';
  const reason = p.predicted_denial && p.predicted_denial_reason
    ? `Predicted denial reason: **${p.predicted_denial_reason}** (confidence: ${p.reason_confidence != null ? `${(p.reason_confidence * 100).toFixed(1)}%` : '—'})`
    : '';
  return `**Activity #${idx + 1}: \`${p.activity_code}\`** (${p.cpt_category || 'CPT'})\n\n` +
    `Denial probability: **${pctOf(p)}%** — ${p.predicted_denial ? '✗ LIKELY DENIED' : '✓ LIKELY APPROVED'}\n` +
    `Gross amount: ${gross} · Quantity: ${a?.activity_quantity ?? '—'}\n` +
    `Secondary diagnoses: ${sec}\n${reason}\n\n` +
    `**Reason model SHAP drivers (what drove this denial reason):**\n${formatDrivers(p)}`;
}

function featureDesc(fkey: string, dx: string) {
  const d: Record<string, string> = {
    activity_code: 'The specific CPT/activity code submitted. Rare or mismatched codes increase denial likelihood.',
    activity_quantity: 'Number of times the activity was performed. High quantities relative to the diagnosis raise SHAP values.',
    activity_gross: 'The billed gross amount for this activity. Higher amounts increase the denial prediction, especially for some CPT categories.',
    patient_age: 'Age is a demographic signal; some age groups have different denial patterns for specific procedures.',
    gender: 'Gender interacts with CPT category: some procedures have gender-specific medical-necessity requirements.',
    nationality: 'A mild population-level signal in the training data. Rarely the primary driver.',
    claim_gross: 'Total gross amount of the claim. High claim values draw more payer scrutiny.',
    claim_net: 'Net amount after discounts. A large gap between gross and net can be a signal.',
    encounter_type: 'OP / IP / EM. Mismatches between encounter type and procedures are flagged.',
    length_of_stay: 'For IP claims, extended stays increase denial likelihood. 0 is expected for OP.',
    clinician_profession: 'The type of clinician. Specialty–procedure alignment is checked by the model.',
    facility_type: 'Clinic, Hospital or Day Surgery. The model checks procedure–facility alignment.',
    payer_classification: 'Payer identifier. Some payers have historically higher denial rates for some claim types.',
    primary_diagnosis_code: `The primary ICD-10 code (\`${dx}\`). Drives the diagnosis category and all secondary_* interactions.`,
    primary_diagnosis_category: 'Broad clinical category from the primary ICD prefix. Interacts strongly with CPT category.',
    secondary_dx_count: 'Number of secondary diagnoses. More can increase complexity scoring.',
    cpt_category: 'Procedure category. The diagnosis–CPT pairing is one of the strongest signals in the model.',
  };
  if (fkey.startsWith('secondary_') && !d[fkey]) {
    const c = fkey.replace('secondary_', '').replace(/_/g, ' ');
    return `Binary flag (0/1): whether a secondary diagnosis in the **${c}** category is present on any activity. Some secondary categories shift denial likelihood when combined with the primary diagnosis.`;
  }
  return d[fkey] || `\`${fkey}\` is one of the model features.`;
}

export function ruleAnswer(msg: string, ctx: ChatContext): string {
  const m = msg.toLowerCase();
  const cs = ctx.result.claim_summary;
  const preds = ctx.result.predictions;
  const acts = lineItems(ctx.payload);
  const p0 = ctx.payload;
  const dx = p0.primary_diagnosis_code ?? '?';
  const prob = cs.claim_denial_probability_pct ?? 0;
  const level = (cs.claim_risk_level ?? '?').toUpperCase();
  const los = p0.length_of_stay ?? 0;
  const enc = p0.encounter_type ?? 'OP';
  const top = ctx.contributions[0] ?? { name: 'unknown', value: 0 };
  const topP = [...preds].sort((a, b) => b.denial_probability - a.denial_probability)[0];

  const findPred = (token: string) => {
    const n = parseInt(token, 10);
    if (!isNaN(n) && n >= 1 && n <= preds.length) return { pred: preds[n - 1], idx: n - 1 };
    const idx = preds.findIndex(p => p.activity_code.toLowerCase() === token.toLowerCase());
    return idx >= 0 ? { pred: preds[idx], idx } : null;
  };

  const actMatch = m.match(/\b(?:activity|act|line|cpt)\s+([a-z0-9]+)\b/i);
  if (actMatch) {
    const f = findPred(actMatch[1]);
    if (f) return activityBlock(f.pred, f.idx, ctx);
    return `No activity matching **"${actMatch[1]}"** on this claim.\n\nAvailable: ${preds.map((p, i) => `#${i + 1} \`${p.activity_code}\``).join(', ')}.`;
  }

  if (/\b(highest|worst|most.?(dangerous|risk|denial|denied)|top.?activit)\b/.test(m)) {
    if (!topP) return 'No predictions available yet.';
    const idx = preds.indexOf(topP);
    return activityBlock(topP, idx, ctx) +
      `\n\nThis is the highest-risk activity. Its **${pctOf(topP)}%** is the main driver of the claim score of **${prob.toFixed(1)}%**.`;
  }

  if (/\b(compare|all.?activit|each activit|list activit|every activit)\b/.test(m)) {
    const rows = preds.map((p, i) => {
      const drivers = (p.reason_drivers ?? p.top_drivers ?? []).slice(0, 3).map(d => `${name(d.feature)} (${signed(d.shap_value, 3)})`).join(', ') || '—';
      return `- **#${i + 1} \`${p.activity_code}\`** (${p.cpt_category || 'CPT'}): **${pctOf(p)}%** ${p.predicted_denial ? '✗ Denied' : '✓ Approved'} · Drivers: ${drivers}`;
    }).join('\n');
    return `**All ${preds.length} ${plural(preds.length)} on this claim:**\n\n${rows}\n\nClaim score: **${prob.toFixed(1)}%** (${level}) = 0.7 × max + 0.3 × avg.`;
  }

  if (/\b(shap.?driver|shap.?analys|feature.?break|feature.?import|shap.?value)\b/.test(m)) {
    const sections = preds.map((p, i) => `**Activity #${i + 1} \`${p.activity_code}\`** — ${pctOf(p)}%\n${formatDrivers(p)}`).join('\n\n');
    return `**SHAP drivers by activity:**\n\n${sections}\n\nPositive SHAP pushes toward denial; negative pushes toward approval.`;
  }

  if (/\b(fix|resolv|appeal|action|recommend|improv|reduc|prevent)\b/.test(m)) {
    const fm = m.match(/\b(?:fix|resolv|appeal)\s+(?:activity\s+)?([a-z0-9]+)\b/i);
    const f = fm ? findPred(fm[1]) : null;
    if (f) {
      const d = (f.pred.reason_drivers ?? f.pred.top_drivers ?? [])[0];
      return `**Remediation for Activity #${f.idx + 1} \`${f.pred.activity_code}\`** (${f.pred.cpt_category || 'CPT'}):\n\n` +
        `Current denial probability: **${pctOf(f.pred)}%**\n\n` +
        `Top driver to address: **${d ? name(d.feature) : 'unknown'}** (SHAP ${d ? signed(d.shap_value) : '—'})\n\n` +
        `Steps:\n- Verify primary ICD \`${dx}\` is clinically consistent with CPT \`${f.pred.activity_code}\`.\n` +
        `- Confirm CPT category **${f.pred.cpt_category || 'Unknown'}** matches the service rendered.\n` +
        `- Confirm encounter type \`${enc}\` is correct for this service.\n- Ensure all secondary diagnoses are accurate and documented.`;
    }
    const denied = preds.filter(p => p.predicted_denial);
    if (denied.length === 0) return `No activities are predicted denied. Claim score is **${prob.toFixed(1)}%** (${level}).`;
    const steps = denied.map((p, i) => {
      const d = (p.reason_drivers ?? p.top_drivers ?? [])[0];
      return `${i + 1}. \`${p.activity_code}\` (${pctOf(p)}%): review documentation · top driver **${d ? name(d.feature) : '—'}**`;
    }).join('\n');
    const revised = Math.max(prob - Math.abs(top.value) * 30, 5).toFixed(0);
    return `**${denied.length} of ${preds.length} ${plural(preds.length)} predicted denied.** Estimated claim score if top drivers are resolved: **~${revised}%**.\n\n${steps}\n\n` +
      `For all: verify primary ICD \`${dx}\` (${deriveIcdCategory(dx)}) aligns with every CPT code, and that encounter type \`${enc}\` matches the setting.`;
  }

  if (/\b(why|reason|driver|cause|explain|factor|what.?push)\b/.test(m)) {
    const ranked = [...preds].sort((a, b) => b.denial_probability - a.denial_probability).map((p, r) => {
      const d = (p.reason_drivers ?? p.top_drivers ?? [])[0];
      return `${r + 1}. \`${p.activity_code}\` **${pctOf(p)}%** — top driver: **${d ? name(d.feature) : '—'}** (${d ? signed(d.shap_value, 3) : '—'})`;
    }).join('\n');
    const net = parseFloat((finalLogOdds(ctx.result) - BASE_LOG_ODDS).toFixed(3));
    return `**Why is this claim flagged?**\n\nClaim score: **${prob.toFixed(1)}%** (${level})\n` +
      `Formula: 0.7 × highest activity (${(cs.highest_activity_risk * 100).toFixed(1)}%) + 0.3 × average (${(cs.average_activity_risk * 100).toFixed(1)}%)\n` +
      `Net SHAP shift from base: **${net >= 0 ? '+' : ''}${net}**\n\n**Activities ranked by denial probability:**\n${ranked}\n\n` +
      `Top claim-level driver: **${top.name}** (${signed(top.value, 3)}) — ${top.value > 0 ? 'pushes toward denial' : 'pushes toward approval'}.`;
  }

  const feat = Object.entries(DISPLAY_NAMES).find(([k, v]) => m.includes(k.replace(/_/g, ' ')) || m.includes(v.toLowerCase()));
  if (feat) {
    const [fkey, fname] = feat;
    const hits = preds.flatMap(p => (p.reason_drivers ?? p.top_drivers ?? []).filter(d => d.feature === fkey).map(d => ({ code: p.activity_code, d })));
    if (hits.length) {
      const lines = hits.map(({ code, d }) => `- \`${code}\`: SHAP **${signed(d.shap_value)}** · ${d.shap_value > 0 ? '↑ toward denial' : '↓ toward approval'}`).join('\n');
      return `**${fname}**\n\n${featureDesc(fkey, dx)}\n\n**Impact on this claim:**\n${lines}`;
    }
    return `**${fname}** is a model feature, but it is not among the SHAP drivers of any activity on this claim.`;
  }

  if (/\b(icd|diagnos|dx|secondary)\b/.test(m)) {
    const sec = secondaryDx(p0);
    const cpts = [...new Set(preds.map(p => p.cpt_category).filter(Boolean))].join(', ');
    return `**Primary ICD: \`${dx}\`** → category **${deriveIcdCategory(dx)}**\n\n` +
      (sec.length ? `Secondary diagnoses: **${sec.join(', ')}**\n\n` : 'No secondary diagnoses submitted.\n\n') +
      `CPT categories on this claim: **${cpts || '—'}**\n\nSecondary diagnoses are encoded as binary \`secondary_*\` features; some combinations raise denial likelihood.`;
  }

  if (/\b(los|length.of.stay|stay)\b/.test(m)) {
    const f = ctx.contributions.find(c => c.feature === 'length_of_stay');
    const v = f?.value ?? 0;
    return `**Length of stay: ${los} day${los !== 1 ? 's' : ''}**\n\n` +
      (los <= 5 ? `${los} days is within the typical 0–5 day range — little SHAP effect.` : `${los} days is an outlier; long stays raise denial likelihood.`) +
      `\n\nClaim-level LOS SHAP: **${signed(v)}**`;
  }

  if (/\b(amount|gross|net|cost|financial|aed|sar|money)\b/.test(m)) {
    const fmt = (v?: number) => Number(v || 0).toLocaleString('en', { minimumFractionDigits: 2 });
    const rows = acts.map((a, i) => `- \`${a.activity_code ?? a.service_code}\`: ${fmt(a.activity_gross ?? a.service_gross)} × ${a.activity_quantity ?? a.service_quantity ?? 1} → ${preds[i] ? pctOf(preds[i]) + '%' : '—'}`).join('\n');
    return `**Claim financials**\n\n**Activity breakdown:**\n${rows}\n\nHigher activity gross values push the model toward denial.`;
  }

  if (/\b(score|probabilit|likelihood|percent|risk|band|high|medium|low)\b/.test(m)) {
    return `**Claim denial score: ${prob.toFixed(1)}%** — risk level **${level}**\n\n` +
      `Claim score = **0.7 × max activity** + **0.3 × average activity**\n\n` +
      `- Highest activity: **${(cs.highest_activity_risk * 100).toFixed(1)}%** (\`${topP?.activity_code ?? '—'}\`)\n` +
      `- Average activity: **${(cs.average_activity_risk * 100).toFixed(1)}%**\n- Activities evaluated: **${cs.activity_count}**\n\n` +
      `Bands: **LOW < 40%** · **MEDIUM 40–70%** · **HIGH ≥ 70%**`;
  }

  if (/\b(interact|combination|pair|together|icd.?cpt)\b/.test(m)) {
    const cpts = [...new Set(preds.map(p => p.cpt_category).filter(Boolean))].join(', ');
    return `**ICD–CPT interaction**\n\nPrimary ICD \`${dx}\` (${deriveIcdCategory(dx)}) × CPT categories **${cpts || '—'}**.\n\n` +
      `Mismatches between diagnosis domain and procedure category are one of the strongest denial signals. See the **Interactions** tab.`;
  }

  if (/\b(clinician|doctor|physician|facility|hospital|clinic|payer|insurance)\b/.test(m)) {
    const pick = (f: string, label: string, val?: string) => {
      const c = ctx.contributions.find(x => x.feature === f);
      return c ? `**${label}** (${val ?? '—'}): SHAP ${signed(c.value)}` : '';
    };
    const lines = [pick('clinician_profession', 'Clinician', p0.clinician_profession), pick('facility_type', 'Facility', p0.facility_type), pick('payer_classification', 'Payer', p0.payer_classification)].filter(Boolean).join('\n');
    return `**Provider & payer signals:**\n\n${lines || 'No provider features among the SHAP drivers.'}\n\nSpecialty–procedure alignment is the key check.`;
  }

  if (/\b(model|algorithm|xgboost|feature|train|accuracy|auc)\b/.test(m)) {
    return `**Model: XGBoost + Target Encoder**, 38 features (activity, claim, patient, provider, primary and secondary diagnosis categories, CPT category).\n\n` +
      `Claim score = **0.7 × max activity risk + 0.3 × average activity risk**.`;
  }

  const list = preds.map((p, i) => `#${i + 1} \`${p.activity_code}\` ${pctOf(p)}% ${p.predicted_denial ? '✗' : '✓'}`).join(' · ');
  return `This claim scores **${prob.toFixed(1)}%** (${level}) across ${preds.length} ${plural(preds.length)}:\n${list}\n\n**Try asking:**\n` +
    `- *"activity 99213"* or *"activity 2"*\n- *"highest risk"*\n- *"compare activities"*\n- *"shap drivers"*\n- *"why denied"*\n- *"fix 99213"* or *"fix all"*\n- *"model info"*`;
}

/** Opening message shown while the AI summary loads (or instead of it). */
export function greeting(ctx: ChatContext): string {
  const cs = ctx.result.claim_summary;
  const preds = ctx.result.predictions;
  const top = [...preds].sort((a, b) => b.denial_probability - a.denial_probability)[0];
  const top3 = ctx.contributions.slice(0, 3).map(c => `**${c.name}** (${signed(c.value, 3)}, ${c.value >= 0 ? '↑ denial' : '↓ approval'})`).join(', ');
  const denied = preds.filter(p => p.predicted_denial).length;
  const sec = secondaryDx(ctx.payload);
  return `Claim analysed — **${cs.claim_denial_probability_pct.toFixed(1)}% denial score** (${cs.claim_risk_level}).\n\n` +
    `**${preds.length} ${plural(preds.length)} evaluated** — **${denied} predicted denied**:\n` +
    preds.map((p, i) => `#${i + 1} \`${p.activity_code}\` **${pctOf(p)}%** ${p.predicted_denial ? '✗' : '✓'}`).join(' · ') + '\n\n' +
    (top ? `Highest risk: \`${top.activity_code}\` at **${pctOf(top)}%**.\n\n` : '') +
    (sec.length ? `Secondary diagnoses submitted: **${sec.join(', ')}**.\n\n` : '') +
    `Top claim-level drivers: ${top3 || '—'}.\n\nAsk about any activity, diagnosis, feature or fix.`;
}

/** Claim intelligence sent to the AI Analyst when a session starts. */
export function buildClaimIntelligence(ctx: ChatContext) {
  const p = ctx.payload;
  const cs = ctx.result.claim_summary;
  const dx = p.primary_diagnosis_code ?? '?';
  const get = (k: string) => (p[k] as unknown) ?? null;
  return {
    claim: {
      claim_id: ctx.result.claim_id,
      primary_diagnosis_code: dx,
      icd_category: deriveIcdCategory(dx),
      patient_age: p.patient_age, gender: p.gender, encounter_type: p.encounter_type,
      length_of_stay: p.length_of_stay, claim_gross: p.claim_gross, claim_net: p.claim_net,
      clinician_profession: p.clinician_profession, facility_type: p.facility_type,
      payer_classification: p.payer_classification, payer_name: p.payer_name, payer_id: p.payer_id,
      receiver_id: p.receiver_id, network: p.network,
      provider_id: get('provider_id'), member_id: get('member_id'), regulator: get('regulator'),
      facility_id: get('facility_id'), patient_id: get('patient_id'), emirates_id: get('emirates_id'),
      date_of_birth: get('date_of_birth'), nationality: get('nationality_code') ?? get('nationality'),
      clinician_id: get('clinician_id'), encounter_id: get('encounter_id'), encounter_type_id: get('encounter_type_id'),
      encounter_start: get('encounter_start'), encounter_end: get('encounter_end'),
      // actual_denial_code is the real outcome (evaluation only): never sent.
      activities: lineItems(p).map(({ actual_denial_code: _omit, ...a }) => a),
    },
    prediction: {
      claim_denial_probability_pct: cs.claim_denial_probability_pct,
      claim_risk_level: cs.claim_risk_level,
      highest_activity_risk_pct: (cs.highest_activity_risk ?? 0) * 100,
      average_activity_risk_pct: (cs.average_activity_risk ?? 0) * 100,
      activity_count: cs.activity_count,
      activity_predictions: ctx.result.predictions.map(x => ({
        activity_code: x.activity_code, cpt_category: x.cpt_category, denial_probability: x.denial_probability,
        predicted_denial: x.predicted_denial, predicted_denial_reason: x.predicted_denial_reason ?? null,
        reason_confidence: x.reason_confidence ?? null, reason_drivers: x.reason_drivers ?? [],
      })),
    },
    top_shap_contributions: ctx.contributions.slice(0, 10).map(c => ({
      feature: c.name, shap_value: c.value, direction: c.value >= 0 ? 'increases_denial' : 'reduces_denial',
    })),
  };
}
