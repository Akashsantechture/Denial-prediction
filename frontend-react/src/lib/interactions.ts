// Factor-combination analysis for the Interactions tab, plus the static
// population reference table.
import type { Driver } from '../types';
import { displayName, increases } from './shap';

export type Direction = 'amplifying' | 'conflicting' | 'mixed';

export const DIR_LABELS: Record<Direction, string> = {
  amplifying: '↑ All amplify denial',
  conflicting: '↓ All reduce denial',
  mixed: '↕ Mixed directions',
};

export function combinations<T>(arr: T[], k: number): T[][] {
  if (k === 0) return [[]];
  if (k > arr.length) return [];
  if (k === arr.length) return [arr.slice()];
  const [first, ...rest] = arr;
  return [...combinations(rest, k - 1).map(c => [first, ...c]), ...combinations(rest, k)];
}

export const shortLabel = (feature: string) => displayName(feature).split(' ').slice(0, 2).join(' ');

export function direction(values: number[]): Direction {
  if (values.every(v => v > 0)) return 'amplifying';
  if (values.every(v => v < 0)) return 'conflicting';
  return 'mixed';
}

export interface Combo {
  label: string;
  features: string[];
  shaps: number[];
  positive: boolean[];
  combined: number;
  direction: Direction;
}

export function rankedCombos(drivers: Driver[], k: number): Combo[] {
  return combinations(drivers, k)
    .map(group => {
      const shaps = group.map(d => d.shap_value);
      return {
        label: group.map(d => shortLabel(d.feature)).join(' × '),
        features: group.map(d => d.feature),
        shaps,
        positive: group.map(d => increases(d.impact)),
        combined: shaps.reduce((s, v) => s + v, 0),
        direction: direction(shaps),
      };
    })
    .sort((a, b) => Math.abs(b.combined) - Math.abs(a.combined));
}

/** Top drivers of an activity by |SHAP|, at most five. */
export function topDrivers(drivers: Driver[]): Driver[] {
  return drivers.slice().sort((a, b) => Math.abs(b.shap_value) - Math.abs(a.shap_value)).slice(0, 5);
}

export const PAIRS = [
  { icd: 'External_Causes', cpt: 'Pathology_Laboratory', claims: 2, icdImpact: 12.56, cptImpact: 12.65, combined: 25.21 },
  { icd: 'Dermatology', cpt: 'Pathology_Laboratory', claims: 42, icdImpact: 10.59, cptImpact: 11.52, combined: 22.11 },
  { icd: 'Infectious', cpt: 'Pathology_Laboratory', claims: 18, icdImpact: 8.91, cptImpact: 10.8, combined: 19.71 },
  { icd: 'Neurology', cpt: 'Pathology_Laboratory', claims: 25, icdImpact: 8.52, cptImpact: 9.05, combined: 17.57 },
  { icd: 'Eye_Ear', cpt: 'Pathology_Laboratory', claims: 9, icdImpact: 8.77, cptImpact: 8.44, combined: 17.21 },
  { icd: 'Trauma_Burns_Poisoning', cpt: 'Pathology_Laboratory', claims: 6, icdImpact: 2.36, cptImpact: 11.89, combined: 14.26 },
  { icd: 'General_Symptoms', cpt: 'Pathology_Laboratory', claims: 316, icdImpact: 3.22, cptImpact: 9.36, combined: 12.58 },
  { icd: 'OBGYN', cpt: 'Pathology_Laboratory', claims: 3, icdImpact: 5.22, cptImpact: 7.31, combined: 12.53 },
  { icd: 'Infectious', cpt: 'Surgery', claims: 1, icdImpact: 7.27, cptImpact: 4.53, combined: 11.8 },
  { icd: 'Psychiatry', cpt: 'Pathology_Laboratory', claims: 11, icdImpact: 3.5, cptImpact: 7.13, combined: 10.62 },
  { icd: 'Oncology_Hematology', cpt: 'Surgery', claims: 1, icdImpact: -3.68, cptImpact: 13.37, combined: 9.69 },
  { icd: 'Pulmonology', cpt: 'Pathology_Laboratory', claims: 38, icdImpact: 0.86, cptImpact: 8.8, combined: 9.66 },
  { icd: 'Gastroenterology_Dental', cpt: 'Pathology_Laboratory', claims: 87, icdImpact: 0.06, cptImpact: 9.54, combined: 9.6 },
  { icd: 'Musculoskeletal', cpt: 'Pathology_Laboratory', claims: 124, icdImpact: -1.5, cptImpact: 8.42, combined: 6.92 },
  { icd: 'Neurology', cpt: 'HCPCS_Supplies', claims: 1, icdImpact: 11.36, cptImpact: -4.76, combined: 6.6 },
  { icd: 'Dermatology', cpt: 'Surgery', claims: 3, icdImpact: 11.12, cptImpact: -4.69, combined: 6.43 },
];

export const ICD_GROUPS = [
  'Cardiology', 'Dermatology', 'Endocrinology', 'External_Causes', 'Gastroenterology_Dental', 'General_Symptoms',
  'Genitourinary', 'Infectious', 'Musculoskeletal', 'Neurology', 'OBGYN', 'Oncology_Hematology', 'Psychiatry',
  'Pulmonology', 'Trauma_Burns_Poisoning',
];
export const CPT_GROUPS = ['Anesthesia', 'Evaluation_Management', 'HCPCS_Supplies', 'Medicine', 'Pathology_Laboratory', 'Radiology', 'Surgery'];

export function populationMatrix(): number[][] {
  return ICD_GROUPS.map(icd => CPT_GROUPS.map(cpt => PAIRS.find(p => p.icd === icd && p.cpt === cpt)?.combined ?? 0));
}
