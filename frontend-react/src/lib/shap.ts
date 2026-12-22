// Turns the API's per-activity SHAP drivers into contribution rows for charts and chat.
import type { Contribution, Driver, Prediction, PredictResult } from '../types';

export const BASE_LOG_ODDS = -0.32; // logit of the ~42% population base rate

export const DISPLAY_NAMES: Record<string, string> = {
  activity_code: 'Activity Code', activity_quantity: 'Activity Quantity', activity_gross: 'Activity Gross Amount',
  patient_age: 'Patient Age', gender: 'Gender', nationality: 'Nationality',
  claim_gross: 'Claim Gross Amount', claim_net: 'Net Claim Amount', encounter_type: 'Encounter Type',
  length_of_stay: 'Length of Stay', clinician_profession: 'Clinician Profession', facility_type: 'Facility Type',
  payer_classification: 'Payer Classification', primary_diagnosis_code: 'Primary Diagnosis Code',
  primary_diagnosis_category: 'Primary Diagnosis Category', secondary_dx_count: 'Secondary Diagnosis Count',
  secondary_infectious: 'Secondary: Infectious Disease', secondary_oncology: 'Secondary: Oncology',
  secondary_oncology_hematology: 'Secondary: Oncology / Hematology', secondary_endocrinology: 'Secondary: Endocrinology',
  secondary_psychiatry: 'Secondary: Psychiatry', secondary_neurology: 'Secondary: Neurology',
  secondary_eye_ear: 'Secondary: Eye / Ear', secondary_cardiology: 'Secondary: Cardiology',
  secondary_pulmonology: 'Secondary: Pulmonology', secondary_gastroenterology_dental: 'Secondary: Gastroenterology / Dental',
  secondary_dermatology: 'Secondary: Dermatology', secondary_musculoskeletal: 'Secondary: Musculoskeletal',
  secondary_genitourinary: 'Secondary: Genitourinary', secondary_obgyn: 'Secondary: OB/GYN',
  secondary_pediatrics: 'Secondary: Pediatrics', secondary_congenital: 'Secondary: Congenital',
  secondary_general_symptoms: 'Secondary: General Symptoms', secondary_trauma_burns_poisoning: 'Secondary: Trauma / Burns / Poisoning',
  secondary_external_causes: 'Secondary: External Causes', secondary_factors_influencing_health_status: 'Secondary: Health Status Factors',
  secondary_unknown_icd_category: 'Secondary: Unknown ICD Category', cpt_category: 'CPT Category',
  payer_name: 'Payer Name', payer_id: 'Payer ID', receiver_id: 'Receiver ID', network: 'Network',
  service_code: 'Service Code', quantity: 'Quantity', primary_diagnosis: 'Primary Diagnosis',
  department: 'Department', claim_type: 'Claim Type', claim_subtype: 'Claim Sub-type',
  policy_name: 'Policy Name', facility: 'Facility',
  pauth_present: 'Prior Auth Present',
};

export function displayName(feature: string) {
  return DISPLAY_NAMES[feature] || feature.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
}

export const increases = (impact?: string) =>
  impact === 'increase_reason_probability' || impact === 'increase_risk';

function toContribution(d: Driver, totalAbs: number, activityCode: string | null): Contribution {
  const abs = Math.abs(d.shap_value);
  const name = displayName(d.feature);
  const act = activityCode ? ` for activity \`${activityCode}\`` : '';
  return {
    name,
    feature: d.feature,
    value: d.shap_value,
    direction: increases(d.impact) ? 'increases_denial_likelihood' : 'reduces_denial_likelihood',
    impactLevel: abs >= 0.1 ? 'HIGH' : abs >= 0.04 ? 'MODERATE' : 'LOW',
    shareP: totalAbs > 0 ? parseFloat(((abs / totalAbs) * 100).toFixed(1)) : 0,
    rawValue: null,
    explanation: `${name} is ${d.shap_value > 0 ? 'increasing' : 'reducing'} the predicted denial reason probability${act}.`,
    impact: d.impact,
  };
}

export function driversOf(p?: Prediction): Driver[] {
  if (!p) return [];
  if (p.reason_drivers?.length) return p.reason_drivers;
  if (p.top_drivers?.length) return p.top_drivers;
  return [];
}

/** Contributions for one activity, strongest first. */
export function fromActivityIndex(result: PredictResult | null, idx: number): Contribution[] {
  const pred = result?.predictions?.[idx];
  const drivers = driversOf(pred);
  if (!pred || drivers.length === 0) return [];
  const total = drivers.reduce((s, d) => s + Math.abs(d.shap_value), 0) || 1;
  return drivers.map(d => toContribution(d, total, pred.activity_code))
    .sort((a, b) => Math.abs(b.value) - Math.abs(a.value));
}

/** Claim-level view: mean driver value across denied activities (all, if none denied). */
export function fromApiResult(result: PredictResult | null): Contribution[] {
  const preds = result?.predictions ?? [];
  if (preds.length === 0) return [];
  const denied = preds.filter(p => p.predicted_denial);
  const pool = denied.length ? denied : preds;
  const acc: Record<string, { sum: number; count: number; impact?: string }> = {};
  for (const p of pool) {
    for (const d of p.reason_drivers ?? p.top_drivers ?? []) {
      const e = (acc[d.feature] ??= { sum: 0, count: 0, impact: d.impact });
      e.sum += d.shap_value;
      e.count += 1;
      if (increases(d.impact)) e.impact = d.impact;
    }
  }
  const entries: Driver[] = Object.entries(acc).map(([feature, e]) => ({
    feature, shap_value: parseFloat((e.sum / e.count).toFixed(4)), impact: e.impact,
  }));
  const total = entries.reduce((s, e) => s + Math.abs(e.shap_value), 0) || 1;
  return entries.map(d => toContribution(d, total, null))
    .sort((a, b) => Math.abs(b.value) - Math.abs(a.value));
}

function probToLogOdds(pct?: number) {
  const p = Math.min(Math.max((pct ?? 50) / 100, 0.0001), 0.9999);
  return parseFloat(Math.log(p / (1 - p)).toFixed(4));
}

export function finalLogOddsForActivity(result: PredictResult | null, idx: number) {
  const prob = result?.predictions?.[idx]?.denial_probability;
  return prob == null ? BASE_LOG_ODDS : probToLogOdds(prob * 100);
}

export function finalLogOdds(result: PredictResult | null) {
  return probToLogOdds(result?.claim_summary?.claim_denial_probability_pct);
}
