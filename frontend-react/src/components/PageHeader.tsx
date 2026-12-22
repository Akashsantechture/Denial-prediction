import { Icon, type IconName } from './Icon';
import { useApp } from '../state/AppContext';
import { REGIONS } from '../lib/region';
import type { RiskLevel } from '../types';

/**
 * Page heading shown above every tab: icon, title, one-line purpose, and a
 * compact summary of the claim currently loaded (shared by all tabs).
 */
export function PageHeader({ icon, title, description }: { icon: IconName; title: string; description: string }) {
  const { claim, region, setTab, tab } = useApp();
  const cs = claim?.result.claim_summary;
  const level = (cs?.claim_risk_level || 'low').toLowerCase() as RiskLevel;
  const claimId = claim ? String(claim.result.claim_id || claim.payload.claim_id || '') : '';

  return (
    <header className="page-head">
      <div className="page-head-icon" aria-hidden="true"><Icon name={icon} size={20} /></div>
      <div className="page-head-text">
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      <div className="page-head-aside">
        {cs ? (
          <div className={`claim-ctx tone-${level}`} title="Claim currently loaded">
            <span className="claim-ctx-dot" aria-hidden="true" />
            <span className="claim-ctx-label">Active claim</span>
            {claimId && <code>{claimId}</code>}
            <strong>{cs.claim_denial_probability_pct.toFixed(1)}%</strong>
            <span className="claim-ctx-level">{cs.claim_risk_level} risk</span>
          </div>
        ) : (
          <div className="claim-ctx idle">
            <Icon name="file-text" size={13} />
            <span>No claim loaded</span>
            {tab !== 'overview' && tab !== 'knowledgebase' && (
              <button type="button" className="btn-link" onClick={() => setTab('overview')}>Submit a claim</button>
            )}
          </div>
        )}
        <span className="region-chip" title={REGIONS[region].fullName}>{REGIONS[region].name} · {REGIONS[region].regulator}</span>
      </div>
    </header>
  );
}
