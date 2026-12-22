import { useEffect, useRef, useState } from 'react';
import { Icon } from './Icon';
import { settings } from '../lib/region';

function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <label className="switch" title={label}>
      <input type="checkbox" checked={checked} onChange={e => onChange(e.target.checked)} aria-label={label} />
      <span className="switch-track"><span className="switch-thumb" /></span>
    </label>
  );
}

/**
 * Gear button in the top bar that opens the AI Analyst pipeline settings as a
 * dropdown. Closes on outside click, Escape, or the close button.
 */
export function SettingsMenu() {
  const [open, setOpen] = useState(false);
  const [thynk, setThynk] = useState(settings.useThynk());
  const [rag, setRag] = useState(settings.useRag());
  const wrapRef = useRef<HTMLDivElement>(null);
  const btnRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { setOpen(false); btnRef.current?.focus(); }
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const status = thynk && rag
    ? { tone: 'low', text: 'Both sources active — full analysis mode.' }
    : !thynk && !rag
      ? { tone: 'high', text: 'Both sources off — model (SHAP) evidence only. Fastest session start.' }
      : !thynk
        ? { tone: 'medium', text: 'Thynk off — no rule-engine validation. Uses SHAP and the knowledge base.' }
        : { tone: 'medium', text: 'RAG off — no knowledge-base rules. Uses SHAP and Thynk findings.' };

  return (
    <div className="settings-menu" ref={wrapRef}>
      <button ref={btnRef} type="button" className={`icon-btn ${open ? 'active' : ''}`} title="Settings" aria-label="Settings"
        aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(o => !o)}>
        <Icon name="settings" size={16} />
        {(!thynk || !rag) && <span className="icon-btn-dot" aria-hidden="true" />}
      </button>
      {open && (
        <div className="settings-pop" role="dialog" aria-label="Settings">
          <div className="settings-pop-head">
            <div>
              <div className="settings-pop-title">AI Analyst — data sources</div>
              <div className="settings-pop-sub">Applies from the next claim submission.</div>
            </div>
            <button type="button" className="icon-btn sm" aria-label="Close settings" onClick={() => setOpen(false)}>
              <Icon name="x" size={14} />
            </button>
          </div>
          <div className="setting-row">
            <div>
              <div className="setting-label"><img src="assets/thynk.png" alt="" /> Thynk rule engine</div>
              <p className="setting-desc">Validates each claim against the live rule engine and adds fired rules to the AI summary.
                <br /><strong>Off:</strong> sessions start 5–15 s faster; Thynk Findings stays empty.</p>
            </div>
            <Toggle checked={thynk} label="Thynk rule engine" onChange={v => { settings.setThynk(v); setThynk(v); }} />
          </div>
          <div className="setting-row">
            <div>
              <div className="setting-label"><Icon name="book" size={14} /> Knowledge base (RAG)</div>
              <p className="setting-desc">Retrieves regulatory and payer rules so the AI can cite rule IDs, guidelines and fixes.
                <br /><strong>Off:</strong> replies 1–3 s faster, without rule citations.</p>
            </div>
            <Toggle checked={rag} label="Knowledge base retrieval" onChange={v => { settings.setRag(v); setRag(v); }} />
          </div>
          <div className={`status-bar tone-${status.tone}`}>{status.text}</div>
        </div>
      )}
    </div>
  );
}
