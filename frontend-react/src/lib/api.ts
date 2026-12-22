// HTTP layer: prediction API (port 8000) and AI Analyst service (port 8060).
import type {
  AgentAnalysis, ClaimPayload, PredictFailure, PredictResult, ThynkValidation,
} from '../types';
import { currentRegion, settings } from './region';

export const PREDICT_BASE = 'http://127.0.0.1:8000';
export const ANALYST_BASE = 'http://127.0.0.1:8060';

async function fetchTimeout(url: string, options: RequestInit = {}, timeoutMs = 25_000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const headers = { 'X-Region': currentRegion(), ...(options.headers as Record<string, string> | undefined) };
  try {
    return await fetch(url, { ...options, headers, signal: controller.signal });
  } finally {
    clearTimeout(timer);
  }
}

const fallbackDx = (p: ClaimPayload) => [{ diagnosis_code: p.primary_diagnosis_code || '', diagnosis_type: 'Principal' }];

function uaeRequest(p: ClaimPayload) {
  return {
    claim_id: p.claim_id || `CLM-${Date.now()}`,
    patient_age: p.patient_age,
    gender: p.gender,
    encounter_type: p.encounter_type,
    length_of_stay: p.length_of_stay,
    claim_gross: p.claim_gross,
    claim_net: p.claim_net,
    clinician_profession: p.clinician_profession,
    facility_type: p.facility_type,
    payer_classification: p.payer_classification || 'Insurance',
    payer_name: p.payer_name || 'Unknown',
    payer_id: p.payer_id || 'Unknown',
    receiver_id: p.receiver_id || 'Unknown',
    network: p.network || 'Unknown Network',
    primary_diagnosis_code: p.primary_diagnosis_code || '',
    activities: (p.activities || []).map(a => ({
      activity_code: a.activity_code,
      activity_quantity: a.activity_quantity,
      activity_gross: a.activity_gross,
      diagnoses: a.diagnoses?.length ? a.diagnoses : fallbackDx(p),
    })),
  };
}

function ksaRequest(p: ClaimPayload) {
  const s = (k: string) => (p[k] as string | undefined) || 'Unknown';
  return {
    claim_id: p.claim_id || `CLM-${Date.now()}`,
    patient_age: p.patient_age,
    gender: p.gender,
    encounter_type: p.encounter_type,
    length_of_stay: p.length_of_stay,
    claim_gross: p.claim_gross,
    claim_net: p.claim_net,
    facility: s('facility'),
    facility_type: p.facility_type,
    clinician_category: s('clinician_category'),
    department: s('department'),
    claim_type: s('claim_type'),
    claim_subtype: s('claim_subtype'),
    payer_classification: s('payer_classification'),
    payer_id: s('payer_id'),
    receiver_id: s('receiver_id'),
    policy_name: s('policy_name'),
    provider_id: (p.provider_id as string) || null,
    member_id: (p.member_id as string) || null,
    primary_diagnosis_code: p.primary_diagnosis_code || '',
    services: (p.services || []).map(x => ({
      service_code: x.service_code,
      service_quantity: x.service_quantity,
      service_gross: x.service_gross,
      diagnoses: x.diagnoses?.length ? x.diagnoses : fallbackDx(p),
    })),
  };
}

export async function predict(payload: ClaimPayload): Promise<PredictResult | PredictFailure> {
  const ksa = currentRegion() === 'ksa';
  const url = `${PREDICT_BASE}${ksa ? '/ksa/predict' : '/predict'}`;
  const body = ksa ? ksaRequest(payload) : uaeRequest(payload);
  let res: Response;
  try {
    res = await fetchTimeout(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
  } catch (err) {
    if ((err as Error).name === 'AbortError') {
      return { ok: false, kind: 'timeout', detail: 'The request timed out after 25 s. SHAP can be slow on the first run; please try again.' };
    }
    return { ok: false, kind: 'connection', detail: `Cannot reach the prediction API at ${PREDICT_BASE}. Make sure it is running on port 8000.` };
  }
  const data = await res.json().catch(() => ({}));
  if (res.status === 200) {
    return {
      ok: true,
      claim_id: data.claim_id,
      claim_summary: data.claim_summary,
      predictions: data.activity_predictions ?? data.predictions ?? [],
    };
  }
  if (res.status === 422) {
    return {
      ok: false, kind: 'validation',
      message: data.message || (typeof data.detail === 'string' ? data.detail : '') || 'One or more fields failed validation.',
      errors: Array.isArray(data.errors) ? data.errors : [],
    };
  }
  return { ok: false, kind: 'http', detail: (typeof data.detail === 'string' && data.detail) || `Unexpected HTTP ${res.status} from the API.` };
}

export async function predictHealth(): Promise<{ status?: string; model_loaded?: boolean; encoder_loaded?: boolean }> {
  try {
    const r = await fetchTimeout(`${PREDICT_BASE}/health`);
    return r.ok ? r.json() : { status: 'unhealthy' };
  } catch {
    return { status: 'unreachable' };
  }
}

export interface ModelMetrics { roc_auc?: number; pr_auc?: number; accuracy?: number; precision?: number }

export async function modelMetrics(): Promise<ModelMetrics | null> {
  try {
    const r = await fetchTimeout(`${PREDICT_BASE}/model-metrics?region=${currentRegion()}`);
    if (!r.ok) return null;
    const d = await r.json();
    return d.roc_auc != null ? d : null;
  } catch {
    return null;
  }
}

// ── AI Analyst ────────────────────────────────────────────────────────
const AT = 30_000;

export interface SessionResult {
  ok: boolean;
  detail?: string;
  session_id?: string;
  initial_summary?: string | null;
  rag_used?: boolean;
  thynk_validation?: ThynkValidation | null;
}

export async function createSession(claimIntelligence: unknown): Promise<SessionResult> {
  try {
    const r = await fetchTimeout(`${ANALYST_BASE}/analyst/session`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ claim_intelligence: claimIntelligence, use_thynk: settings.useThynk(), use_rag: settings.useRag() }),
    }, AT);
    const d = await r.json().catch(() => ({}));
    if (r.ok) {
      return { ok: true, session_id: d.session_id, initial_summary: d.initial_summary ?? null, rag_used: d.rag_used ?? false, thynk_validation: d.thynk_validation ?? null };
    }
    return { ok: false, detail: d.detail ?? `HTTP ${r.status}` };
  } catch (err) {
    return { ok: false, detail: (err as Error).name === 'AbortError' ? 'Session request timed out.' : `Cannot reach AI Analyst at ${ANALYST_BASE}.` };
  }
}

export async function chat(sessionId: string, message: string): Promise<{ ok: boolean; answer?: string; rag_used?: boolean; detail?: string }> {
  try {
    const r = await fetchTimeout(`${ANALYST_BASE}/analyst/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId, message, use_rag: settings.useRag() }),
    }, AT);
    const d = await r.json().catch(() => ({}));
    if (r.ok) return { ok: true, answer: d.answer, rag_used: d.rag_used ?? false };
    return { ok: false, detail: d.detail ?? `HTTP ${r.status}` };
  } catch (err) {
    return { ok: false, detail: (err as Error).name === 'AbortError' ? 'Analyst response timed out.' : `Cannot reach AI Analyst at ${ANALYST_BASE}.` };
  }
}

export function deleteSession(sessionId: string | null) {
  if (!sessionId) return;
  fetch(`${ANALYST_BASE}/analyst/session/${sessionId}`, { method: 'DELETE' }).catch(() => undefined);
}

export async function analystHealth(): Promise<{ analyst_service_loaded?: boolean; llm_loaded?: boolean }> {
  try {
    const r = await fetchTimeout(`${ANALYST_BASE}/health`, {}, AT);
    return r.ok ? r.json() : {};
  } catch {
    return {};
  }
}

export async function agentAnalysis(sessionId: string): Promise<AgentAnalysis | null> {
  try {
    const r = await fetchTimeout(`${ANALYST_BASE}/analyst/session/${sessionId}/agent-analysis`, {}, AT);
    return r.ok ? r.json() : null;
  } catch {
    return null;
  }
}

// ── Knowledge base (global RAG), independent of claim sessions ────────
export type KbFilters = Record<string, string>;

async function getJson<T>(url: string, init?: RequestInit): Promise<T | null> {
  try {
    const r = await fetchTimeout(url, init, AT);
    return r.ok ? r.json() : null;
  } catch {
    return null;
  }
}

export const kb = {
  search: (query: string, page: number, limit: number, filters: KbFilters) =>
    getJson<any>(`${ANALYST_BASE}/analyst/global-rag/search`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, page, limit, ...filters }),
    }),
  browse: (page: number, limit: number, filters: KbFilters) => {
    const params = new URLSearchParams({ page: String(page), limit: String(limit) });
    Object.entries(filters).forEach(([k, v]) => { if (v) params.set(k, v); });
    return getJson<any>(`${ANALYST_BASE}/analyst/global-rag/rules?${params}`);
  },
  detail: (ruleId: string) => getJson<any>(`${ANALYST_BASE}/analyst/global-rag/rules/${encodeURIComponent(ruleId)}`),
  facets: () => getJson<Record<string, Record<string, number>>>(`${ANALYST_BASE}/analyst/global-rag/facets`),
};
