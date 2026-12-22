// Shapes shared by the API layer and the UI.

export type RegionCode = 'uae' | 'ksa';
export type Theme = 'dark' | 'light';
export type RiskLevel = 'high' | 'medium' | 'low';

export interface Diagnosis { diagnosis_code: string; diagnosis_type: string }

export interface LineItem {
  activity_code?: string;
  activity_quantity?: number;
  activity_gross?: number;
  service_code?: string;
  service_quantity?: number;
  service_gross?: number;
  diagnoses?: Diagnosis[];
  [key: string]: unknown;
}

/** Claim payload: the form fields, or whatever JSON the user pasted. */
export interface ClaimPayload {
  claim_id?: string;
  primary_diagnosis_code?: string;
  diagnosis_code?: string;
  patient_age?: number;
  gender?: string;
  encounter_type?: string;
  length_of_stay?: number;
  claim_gross?: number;
  claim_net?: number;
  clinician_profession?: string;
  clinician_category?: string;
  facility_type?: string;
  facility?: string;
  payer_classification?: string;
  payer_id?: string;
  payer_name?: string;
  receiver_id?: string;
  network?: string;
  activities?: LineItem[];
  services?: LineItem[];
  [key: string]: unknown;
}

export interface Driver {
  feature: string;
  shap_value: number;
  impact?: string;
}

export interface Prediction {
  activity_code: string;
  denial_probability: number;
  predicted_denial: boolean;
  predicted_denial_reason?: string | null;
  reason_confidence?: number | null;
  reason_drivers?: Driver[];
  top_drivers?: Driver[];
  cpt_category?: string;
  recommendation?: string;
}

export interface ClaimSummary {
  claim_denial_probability?: number;
  claim_denial_probability_pct: number;
  claim_risk_level: string;
  highest_activity_risk: number;
  average_activity_risk: number;
  activity_count: number;
}

export interface PredictResult {
  ok: true;
  claim_id?: string;
  claim_summary: ClaimSummary;
  predictions: Prediction[];
}

export interface ValidationIssue { field?: string; issue?: string; provided_value?: unknown }

export type PredictFailure =
  | { ok: false; kind: 'validation'; message: string; errors: ValidationIssue[] }
  | { ok: false; kind: 'http' | 'timeout' | 'connection'; detail: string };

export interface Contribution {
  name: string;
  feature: string;
  value: number;
  direction: string;
  impactLevel: 'HIGH' | 'MODERATE' | 'LOW';
  shareP: number;
  rawValue: number | null;
  explanation: string;
  impact?: string;
}

export interface ThynkItem {
  severity?: string;
  ruleId?: string;
  packageName?: string;
  objectType?: string;
  objectId?: string;
  shortMessage?: string;
  longMessage?: string;
}

export interface ThynkValidation {
  found?: boolean;
  summary?: { critical?: number; severe?: number; warning?: number; info?: number };
  all?: ThynkItem[];
}

export interface Finding {
  rule_id: string;
  violation?: boolean;
  applicability?: string;
  severity?: string;
  explanation?: string;
  evidence?: string[];
  affected_object?: string;
}

export interface Gap {
  condition: string;
  confidence?: number;
  existing_rule_coverage?: string;
  risk_reason?: string;
  affected_fields?: string[];
}

export interface ProposedRule { condition_name?: string; severity?: string; business_problem?: string }

export interface AgentAnalysis {
  status: 'pending' | 'failed' | 'completed';
  error?: string;
  retrieved_rules?: number;
  rule_matching?: { findings?: Finding[] };
  gap_analysis?: { gaps?: Gap[] };
  sme_analysis?: {
    corrective_actions?: string[];
    uncovered_conditions?: ProposedRule[];
    approval_status?: string;
  };
}
