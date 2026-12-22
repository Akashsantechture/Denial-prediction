import { useState, type ReactNode } from 'react';
import { Icon, type IconName } from './Icon';
import type { RiskLevel } from '../types';

export function Card({ title, caption, actions, children, className, id, icon }: {
  title?: ReactNode; caption?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; id?: string; icon?: IconName;
}) {
  return (
    <section className={`card ${className ?? ''}`} id={id}>
      {(title || actions) && (
        <header className="card-head">
          {icon && <span className="card-icon" aria-hidden="true"><Icon name={icon} size={16} /></span>}
          <div className="card-head-text">
            {title && <h3 className="card-title">{title}</h3>}
            {caption && <p className="card-caption">{caption}</p>}
          </div>
          {actions && <div className="card-actions">{actions}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export type Tone = RiskLevel | 'neutral' | 'accent';

export function Kpi({ label, value, sub, tone = 'neutral', title, icon }: {
  label: string; value: ReactNode; sub?: ReactNode; tone?: Tone; title?: string; icon?: IconName;
}) {
  return (
    <div className={`kpi kpi-${tone}`}>
      <div className="kpi-top">
        <div className="kpi-label">{label}</div>
        {icon && <span className="kpi-icon" aria-hidden="true"><Icon name={icon} size={15} /></span>}
      </div>
      <div className={`kpi-value tone-${tone}`} title={title}>{value}</div>
      {sub && <div className="kpi-sub">{sub}</div>}
    </div>
  );
}

const SEV_TONE: Record<string, RiskLevel> = {
  CRITICAL: 'high', HIGH: 'high', SEVERE: 'high', MEDIUM: 'medium', WARNING: 'medium', LOW: 'low', INFO: 'low',
};

export function SevBadge({ severity }: { severity?: string }) {
  const s = (severity || 'INFO').toUpperCase();
  return <span className={`badge tone-${SEV_TONE[s] ?? 'low'}`}>{s}</span>;
}

export function Badge({ tone = 'neutral', children, title, icon }: { tone?: Tone; children: ReactNode; title?: string; icon?: IconName }) {
  return <span className={`badge tone-${tone}`} title={title}>{icon && <Icon name={icon} size={11} />}{children}</span>;
}

export function Chip({ children, title }: { children: ReactNode; title?: string }) {
  return <span className="chip" title={title}>{children}</span>;
}

export function Verdict({ denied, short = false }: { denied: boolean; short?: boolean }) {
  return (
    <span className={`verdict ${denied ? 'denied' : 'approved'}`}>
      <Icon name={denied ? 'alert' : 'check'} size={12} />
      {denied ? (short ? 'Denied' : 'Likely denied') : short ? 'Approved' : 'Likely approved'}
    </span>
  );
}

export function ShapPill({ value, positive, label }: { value?: number; positive: boolean; label?: string }) {
  const text = label ?? `${(value ?? 0) >= 0 ? '+' : ''}${(value ?? 0).toFixed(3)}`;
  const t = value != null ? `SHAP ${value >= 0 ? '+' : ''}${value.toFixed(3)}` : undefined;
  return <span className={`shap-pill ${positive ? 'pos' : 'neg'}`} title={t}>{text}</span>;
}

export function Expander({ title, children, defaultOpen = false }: { title: ReactNode; children: ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className={`expander ${open ? 'open' : ''}`}>
      <button type="button" className="expander-trigger" onClick={() => setOpen(o => !o)} aria-expanded={open}>
        <span>{title}</span>
        <Icon name={open ? 'chevron-up' : 'chevron-down'} size={14} />
      </button>
      {open && <div className="expander-body">{children}</div>}
    </div>
  );
}

export function Placeholder({ icon, children }: { icon: IconName; children: ReactNode }) {
  return (
    <div className="placeholder">
      <span className="placeholder-icon" aria-hidden="true"><Icon name={icon} size={28} /></span>
      <p>{children}</p>
    </div>
  );
}

export function Spinner({ label }: { label: string }) {
  return (
    <div className="spinner-overlay" role="status" aria-live="polite">
      <div className="spinner" />
      <div className="spinner-label">{label}</div>
    </div>
  );
}

export function Segmented<T extends string | number>({ options, value, onChange, ariaLabel }: {
  options: { value: T; label: ReactNode; title?: string }[]; value: T; onChange: (v: T) => void; ariaLabel: string;
}) {
  return (
    <div className="segmented" role="group" aria-label={ariaLabel}>
      {options.map(o => (
        <button key={String(o.value)} type="button" title={o.title} className={o.value === value ? 'active' : ''}
          aria-pressed={o.value === value} onClick={() => onChange(o.value)}>{o.label}</button>
      ))}
    </div>
  );
}
