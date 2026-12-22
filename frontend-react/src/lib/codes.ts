import type { LineItem } from '../types';

// Code → category helpers (mirror the backend preprocessing).

const ICD_CATEGORY_MAP: Record<string, string> = {
  A: 'Infectious', B: 'Infectious', C: 'Oncology', D: 'Oncology_Hematology',
  E: 'Endocrinology', F: 'Psychiatry', G: 'Neurology', H: 'Eye_Ear', I: 'Cardiology',
  J: 'Pulmonology', K: 'Gastroenterology_Dental', L: 'Dermatology', M: 'Musculoskeletal',
  N: 'Genitourinary', O: 'OBGYN', P: 'Pediatrics', Q: 'Congenital', R: 'General_Symptoms',
  S: 'Trauma_Burns_Poisoning', T: 'Trauma_Burns_Poisoning', V: 'External_Causes',
  W: 'External_Causes', X: 'External_Causes', Y: 'External_Causes',
  Z: 'Factors_Influencing_Health_Status',
};

/** ICD category used by the model (preprocessing/categorial_conversion.py). */
export function deriveIcdCategory(code?: string): string {
  if (!code) return 'Unknown_ICD';
  return ICD_CATEGORY_MAP[code[0].toUpperCase()] ?? 'Unknown_ICD';
}

const ICD_GROUP_MAP: Record<string, string> = {
  A: 'Infectious', B: 'Infectious', C: 'Oncology_Hematology', D: 'Oncology_Hematology',
  E: 'Endocrinology', F: 'Psychiatry', G: 'Neurology', H: 'Eye_Ear', I: 'Cardiology',
  J: 'Pulmonology', K: 'Gastroenterology_Dental', L: 'Dermatology', M: 'Musculoskeletal',
  N: 'Genitourinary', O: 'OBGYN', P: 'Congenital', Q: 'Congenital', R: 'General_Symptoms',
  S: 'External_Causes', T: 'Trauma_Burns_Poisoning', V: 'External_Causes',
  W: 'External_Causes', X: 'External_Causes', Y: 'External_Causes', Z: 'Preventive',
};

/** ICD group used by the population interaction tables. */
export function icdGroupFromCode(code?: string): string {
  if (!code) return 'Unknown';
  return ICD_GROUP_MAP[code.trim().toUpperCase()[0]] ?? 'Unknown';
}

/** CPT category shown on activity rows. */
export function deriveCptCategory(activityCode?: string): string {
  if (!activityCode) return 'Unknown_CPT';
  const n = parseInt(String(activityCode).trim(), 10);
  if (isNaN(n)) return 'HCPCS_Supplies';
  if (n >= 100 && n <= 1999) return 'Anesthesia';
  if (n >= 10000 && n <= 69999) return 'Surgery';
  if (n >= 70000 && n <= 79999) return 'Radiology';
  if (n >= 80000 && n <= 89999) return 'Pathology_Laboratory';
  if (n >= 99202 && n <= 99499) return 'Evaluation_Management';
  if (n >= 90000) return 'Medicine';
  return 'Unknown_CPT';
}

/** CPT group used by the population interaction tables. */
export function cptGroupFromCode(code?: string): string {
  if (!code) return 'Unknown_CPT';
  const s = String(code).trim().toUpperCase();
  if (!/^\d/.test(s)) return 'HCPCS_Supplies';
  const n = parseInt(s, 10);
  if (n >= 100 && n <= 1999) return 'Anesthesia';
  if (n >= 10004 && n <= 69990) return 'Surgery';
  if (n >= 70010 && n <= 79999) return 'Radiology';
  if (n >= 80047 && n <= 89398) return 'Pathology_Laboratory';
  if (n >= 99202 && n <= 99499) return 'Evaluation_Management';
  if (n >= 90281 && n <= 99607) return 'Medicine';
  return 'Unknown_CPT';
}

export const pretty = (s: string) => s.replace(/_/g, ' ');

export function riskLevel(prob01: number): 'high' | 'medium' | 'low' {
  return prob01 >= 0.7 ? 'high' : prob01 >= 0.4 ? 'medium' : 'low';
}

export const lineItems = (p: { activities?: unknown[]; services?: unknown[] } | null | undefined) =>
  ((p?.activities ?? p?.services ?? []) as LineItem[]);

export const itemCode = (a?: LineItem) => a?.activity_code ?? a?.service_code ?? '';
export const itemGross = (a?: LineItem) => a?.activity_gross ?? a?.service_gross;
export const itemQty = (a?: LineItem) => a?.activity_quantity ?? a?.service_quantity;
