import { useState, type FormEvent } from 'react';
import { Icon } from '../../components/Icon';
import { Segmented, Spinner } from '../../components/ui';
import { predict } from '../../lib/api';
import { deriveCptCategory, lineItems, itemCode } from '../../lib/codes';
import { fromApiResult } from '../../lib/shap';
import { REGIONS } from '../../lib/region';
import { useApp } from '../../state/AppContext';
import type { ClaimPayload, Diagnosis, LineItem, ValidationIssue } from '../../types';

interface ActRow { key: number; code: string; qty: string; gross: string; secondary: { key: number; code: string }[] }

const FIELDS = {
  primary_diagnosis_code: 'I10', patient_age: '52', gender: 'MALE', encounter_type: 'OP', length_of_stay: '0',
  payer_classification: 'Insurance', payer_id: '', payer_name: '', receiver_id: '', network: 'Unknown Network',
  clinician_profession: 'Internal Medicine', facility_type: 'Clinic',
};
type Fields = typeof FIELDS;

let keySeq = 1;
const newRow = (): ActRow => ({ key: keySeq++, code: '99213', qty: '1', gross: '250', secondary: [] });

type Problem = { title: string; message: string; errors: ValidationIssue[] };

export function ClaimForm({ onResult }: { onResult: () => void }) {
  const { setClaim, region } = useApp();
  const [mode, setMode] = useState<'form' | 'json'>('form');
  const [f, setF] = useState<Fields>(FIELDS);
  const [rows, setRows] = useState<ActRow[]>(() => [newRow()]);
  const [json, setJson] = useState('');
  const [jsonError, setJsonError] = useState('');
  const [problem, setProblem] = useState<Problem | null>(null);
  const [loading, setLoading] = useState(false);
  const ksa = region === 'ksa';
  const currency = REGIONS[region].currency;

  const set = (k: keyof Fields) => (e: { target: { value: string } }) => setF(s => ({ ...s, [k]: e.target.value }));
  const updateRow = (key: number, patch: Partial<ActRow>) => setRows(rs => rs.map(r => (r.key === key ? { ...r, ...patch } : r)));

  function formPayload(): ClaimPayload {
    const dx = f.primary_diagnosis_code.trim().toUpperCase();
    const items = rows.map(r => {
      const diagnoses: Diagnosis[] = [];
      if (dx) diagnoses.push({ diagnosis_code: dx, diagnosis_type: 'primary' });
      r.secondary.forEach(s => { const c = s.code.trim().toUpperCase(); if (c) diagnoses.push({ diagnosis_code: c, diagnosis_type: 'secondary' }); });
      const code = r.code.trim();
      const qty = parseFloat(r.qty) || 1;
      const gross = parseFloat(r.gross) || 0;
      return ksa
        ? { service_code: code, service_quantity: qty, service_gross: gross, diagnoses }
        : { activity_code: code, activity_quantity: qty, activity_gross: gross, diagnoses };
    });
    return {
      claim_id: `CLM-${Date.now()}`,
      primary_diagnosis_code: dx,
      patient_age: parseInt(f.patient_age, 10),
      gender: f.gender,
      encounter_type: f.encounter_type,
      length_of_stay: parseInt(f.length_of_stay, 10),
      clinician_profession: f.clinician_profession.trim(),
      facility_type: f.facility_type,
      payer_classification: f.payer_classification.trim() || 'Insurance',
      payer_id: f.payer_id.trim() || 'Unknown',
      payer_name: f.payer_name.trim() || 'Unknown',
      receiver_id: f.receiver_id.trim() || 'Unknown',
      network: f.network.trim() || 'Unknown Network',
      ...(ksa ? { services: items } : { activities: items }),
    };
  }

  function switchMode(next: 'form' | 'json') {
    setMode(next);
    setJsonError('');
    if (next === 'json' && !json.trim()) setJson(JSON.stringify(formPayload(), null, 2));
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setProblem(null);
    setJsonError('');
    let payload: ClaimPayload;
    if (mode === 'json') {
      try {
        payload = JSON.parse(json.trim());
      } catch (err) {
        setJsonError(`Invalid JSON: ${(err as Error).message}`);
        return;
      }
    } else {
      payload = formPayload();
    }
    if (!payload.primary_diagnosis_code && payload.diagnosis_code) payload.primary_diagnosis_code = payload.diagnosis_code;
    const fixDx = (items?: LineItem[]) => items?.map(a => {
      const diagnoses = Array.isArray(a.diagnoses) ? [...a.diagnoses] : [];
      if (!diagnoses.length && payload.primary_diagnosis_code) diagnoses.push({ diagnosis_code: payload.primary_diagnosis_code, diagnosis_type: 'primary' });
      return { ...a, diagnoses };
    });
    if (payload.activities) payload.activities = fixDx(payload.activities);
    if (payload.services) payload.services = fixDx(payload.services);

    const items = lineItems(payload);
    if (items.length === 0) {
      setProblem({ title: 'Submission could not be processed', message: 'At least one activity or service is required.', errors: [] });
      return;
    }

    setLoading(true);
    const result = await predict(payload);
    setLoading(false);
    if (result.ok) {
      result.predictions = result.predictions.map((p, i) => ({ ...p, cpt_category: deriveCptCategory(itemCode(items[i]) || p.activity_code) }));
      setClaim({ payload, result, contributions: fromApiResult(result) });
      onResult();
    } else {
      setClaim(null);
      if (result.kind === 'validation') setProblem({ title: 'Submission could not be processed', message: result.message, errors: result.errors });
      else setProblem({ title: result.kind === 'connection' ? 'Prediction API unreachable' : 'Request failed', message: result.detail, errors: [] });
    }
  }

  return (
    <section className="card form-card">
      {loading && <Spinner label="Evaluating claim denial likelihood…" />}
      <header className="card-head">
        <span className="card-icon" aria-hidden="true"><Icon name="stethoscope" size={16} /></span>
        <div className="card-head-text">
          <h2 className="card-title lg">Claim information</h2>
          <p className="card-caption">Enter the claim in the form, or paste a ClaimRequest JSON payload.</p>
        </div>
        <Segmented ariaLabel="Input mode" value={mode} onChange={switchMode} options={[
          { value: 'form', label: <><Icon name="sliders" size={13} /> Field form</> },
          { value: 'json', label: <><Icon name="braces" size={13} /> JSON input</> },
        ]} />
      </header>

      {problem && (
        <div className="alert alert-high" role="alert">
          <div className="alert-title"><Icon name="alert" size={14} /> {problem.title}</div>
          <div className="alert-msg">{problem.message}</div>
          {problem.errors.length > 0 && (
            <ul className="alert-list">
              {problem.errors.map((er, i) => (
                <li key={i}>
                  <strong>{er.field ?? 'Unknown field'}</strong>: {er.issue ?? 'Invalid value'}
                  {er.provided_value != null && <> · provided <code>{String(er.provided_value)}</code></>}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <form onSubmit={submit} noValidate>
        {mode === 'json' ? (
          <div className="json-panel">
            <textarea className="json-input" spellCheck={false} value={json} onChange={e => setJson(e.target.value)}
              aria-label="Claim JSON" placeholder='{ "primary_diagnosis_code": "I10", "activities": [ … ] }' />
            {jsonError && <div className="field-error" role="alert">{jsonError}</div>}
            <p className="hint">Must include <code>primary_diagnosis_code</code> and an <code>{ksa ? 'services' : 'activities'}</code> array; each line needs a <code>diagnoses</code> array.</p>
          </div>
        ) : (
          <>
            <div className="form-sections">
              <fieldset className="form-section">
                <legend>Clinical &amp; patient</legend>
                <div className="field-grid">
                  <label className="field">
                    <span>Primary ICD-10 code *</span>
                    <input value={f.primary_diagnosis_code} onChange={set('primary_diagnosis_code')} placeholder="e.g. I10, E11.22" />
                    <small>Letter + 2 digits + optional decimal</small>
                  </label>
                  <label className="field">
                    <span>Patient age *</span>
                    <input type="number" min={0} max={120} value={f.patient_age} onChange={set('patient_age')} />
                  </label>
                  <label className="field">
                    <span>Gender</span>
                    <select value={f.gender} onChange={set('gender')}>
                      <option value="MALE">Male</option><option value="FEMALE">Female</option><option value="UNKNOWN">Unknown</option>
                    </select>
                  </label>
                  <label className="field">
                    <span>Encounter type</span>
                    <select value={f.encounter_type} onChange={set('encounter_type')}>
                      <option value="OP">OP — Outpatient</option><option value="IP">IP — Inpatient</option><option value="EM">EM — Emergency</option>
                    </select>
                  </label>
                  <label className="field">
                    <span>Length of stay (days)</span>
                    <input type="number" min={0} value={f.length_of_stay} onChange={set('length_of_stay')} />
                    <small>0 for outpatient</small>
                  </label>
                </div>
              </fieldset>
              <fieldset className="form-section">
                <legend>Provider &amp; insurance</legend>
                <div className="field-grid">
                  <label className="field"><span>Payer classification</span><input value={f.payer_classification} onChange={set('payer_classification')} placeholder="e.g. Insurance" /></label>
                  <label className="field"><span>Payer ID</span><input value={f.payer_id} onChange={set('payer_id')} placeholder="e.g. E001" /></label>
                  <label className="field span-2"><span>Payer name</span><input value={f.payer_name} onChange={set('payer_name')} placeholder="e.g. NATIONAL HEALTH INSURANCE COMPANY (DAMAN)" /></label>
                  <label className="field"><span>Receiver ID</span><input value={f.receiver_id} onChange={set('receiver_id')} placeholder="e.g. INS026" /></label>
                  <label className="field"><span>Network</span><input value={f.network} onChange={set('network')} /></label>
                  <label className="field"><span>Clinician profession</span><input value={f.clinician_profession} onChange={set('clinician_profession')} /></label>
                  <label className="field">
                    <span>Facility type</span>
                    <select value={f.facility_type} onChange={set('facility_type')}>
                      <option>Clinic</option><option>Hospital</option><option>Day Surgery</option>
                    </select>
                  </label>
                </div>
              </fieldset>
            </div>

            <fieldset className="form-section">
              <div className="section-row">
                <legend>{ksa ? 'Services' : 'Activities'}</legend>
                <button type="button" className="btn btn-ghost" onClick={() => setRows(rs => [...rs, newRow()])}>
                  <Icon name="plus" size={13} /> Add {ksa ? 'service' : 'activity'}
                </button>
              </div>
              <p className="hint">One row per CPT / activity line on the claim.</p>
              <div className="table-wrap">
                <table className="table act-table">
                  <thead>
                    <tr><th>Code *</th><th>Qty</th><th>Gross ({currency}) *</th><th>Secondary diagnoses</th><th aria-label="Remove" /></tr>
                  </thead>
                  <tbody>
                    {rows.map((r, i) => (
                      <tr key={r.key}>
                        <td><input className="cell-input" value={r.code} placeholder="e.g. 99213" aria-label={`Activity ${i + 1} code`} onChange={e => updateRow(r.key, { code: e.target.value })} /></td>
                        <td><input className="cell-input narrow" type="number" min={1} value={r.qty} aria-label={`Activity ${i + 1} quantity`} onChange={e => updateRow(r.key, { qty: e.target.value })} /></td>
                        <td><input className="cell-input" type="number" min={0} step={10} value={r.gross} aria-label={`Activity ${i + 1} gross`} onChange={e => updateRow(r.key, { gross: e.target.value })} /></td>
                        <td>
                          <div className="dx-list">
                            {r.secondary.map(s => (
                              <span key={s.key} className="dx-chip">
                                <input value={s.code} placeholder="E11.9" aria-label="Secondary diagnosis"
                                  onChange={e => updateRow(r.key, { secondary: r.secondary.map(x => (x.key === s.key ? { ...x, code: e.target.value } : x)) })} />
                                <button type="button" aria-label="Remove diagnosis" onClick={() => updateRow(r.key, { secondary: r.secondary.filter(x => x.key !== s.key) })}>
                                  <Icon name="x" size={11} />
                                </button>
                              </span>
                            ))}
                            <button type="button" className="btn-link" onClick={() => updateRow(r.key, { secondary: [...r.secondary, { key: keySeq++, code: '' }] })}>
                              <Icon name="plus" size={12} /> Secondary DX
                            </button>
                          </div>
                        </td>
                        <td>
                          <button type="button" className="icon-btn sm" aria-label="Remove activity" disabled={rows.length === 1}
                            onClick={() => setRows(rs => rs.filter(x => x.key !== r.key))}><Icon name="x" size={13} /></button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </fieldset>
          </>
        )}
        <div className="form-actions">
          <button type="submit" className="btn btn-primary" disabled={loading}>Evaluate claim likelihood</button>
        </div>
      </form>
    </section>
  );
}
