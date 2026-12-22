import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useApp, type TabId } from '../state/AppContext';
import { Icon } from './Icon';
import { SettingsMenu } from './SettingsMenu';
import { analystHealth, predictHealth } from '../lib/api';
import { REGIONS, switchRegion } from '../lib/region';
import type { RegionCode } from '../types';

const TABS: { id: TabId; label: string; img: string }[] = [
  { id: 'overview', label: 'Overview', img: 'assets/overview.png' },
  { id: 'knowledgebase', label: 'Knowledge Base', img: 'assets/shapanalysis.png' },
  { id: 'thynk', label: 'Thynk Findings', img: 'assets/thynk.png' },
  { id: 'interactions', label: 'Interactions', img: 'assets/interactions.png' },
  { id: 'shap', label: 'Model Explainability', img: 'assets/icddrilldown.png' },
];

type Health = { state: 'loading' | 'online' | 'partial' | 'offline'; text: string };

function useHealth(): Health {
  const [h, setH] = useState<Health>({ state: 'loading', text: 'Checking…' });
  useEffect(() => {
    let alive = true;
    Promise.all([predictHealth(), analystHealth()]).then(([m, a]) => {
      if (!alive) return;
      const modelOk = m.status === 'healthy' && !!m.model_loaded && !!m.encoder_loaded;
      const analystOk = !!a.analyst_service_loaded && !!a.llm_loaded;
      if (modelOk && analystOk) setH({ state: 'online', text: 'Backend online · Model loaded' });
      else if (modelOk) setH({ state: 'partial', text: 'Backend online · AI Analyst offline' });
      else setH({ state: 'offline', text: 'Backend offline' });
    });
    return () => { alive = false; };
  }, []);
  return h;
}

/**
 * Icon-only tabs when the labelled tabs would not fit, so no tab is ever
 * pushed out of view. The labelled width is measured once (and again after
 * web fonts load) and compared with the space the tab strip has.
 */
function useCompactTabs() {
  const ref = useRef<HTMLDivElement>(null);
  const fullWidth = useRef(0);
  const [compact, setCompact] = useState(false);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      const wasCompact = el.classList.contains('compact');
      el.classList.remove('compact');
      fullWidth.current = el.scrollWidth;
      if (wasCompact) el.classList.add('compact');
    };
    const check = () => setCompact(el.clientWidth < fullWidth.current - 1);
    measure();
    check();
    const ro = new ResizeObserver(check);
    ro.observe(el);
    document.fonts?.ready.then(() => { measure(); check(); });
    return () => ro.disconnect();
  }, []);
  return { ref, compact };
}

export function TopNav() {
  const { tab, setTab, theme, toggleTheme, region, chatOpen, setChatOpen, chat } = useApp();
  const health = useHealth();
  const { ref: tabsRef, compact } = useCompactTabs();

  return (
    <nav className="topnav">
      <a className="brand" href="#" onClick={e => { e.preventDefault(); setTab('overview'); }}>
        <img src="assets/santechture-logo.png" alt="" className="brand-logo" />
        <span className="brand-name">Santechture</span>
        <span className="brand-pill"><img src="assets/insights-logo.png" alt="" /><span>Insight</span></span>
      </a>
      <span className="nav-divider" aria-hidden="true" />
      <span className="product-label">ClaimAI <span>· Denial Prediction</span></span>

      <div ref={tabsRef} className={`nav-tabs ${compact ? 'compact' : ''}`} role="tablist" aria-label="Sections">
        {TABS.map(t => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} className={`nav-tab ${tab === t.id ? 'active' : ''}`}
            onClick={() => setTab(t.id)} title={t.label}>
            <img src={t.img} alt="" className={t.id === 'thynk' ? 'wide' : ''} />
            <span className="nav-tab-label">{t.label}</span>
          </button>
        ))}
      </div>

      <div className="nav-right">
        <div className="region-toggle" role="group" aria-label="Region">
          {(Object.keys(REGIONS) as RegionCode[]).map(code => (
            <button key={code} type="button" className={region === code ? 'active' : ''} aria-pressed={region === code}
              title={`${REGIONS[code].fullName} (${REGIONS[code].regulator})`} onClick={() => switchRegion(code)}>
              {REGIONS[code].name}
            </button>
          ))}
        </div>
        <div className={`health health-${health.state}`} title={health.text}>
          <span className="health-dot" /><span className="health-text">{health.text}</span>
        </div>
        <SettingsMenu />
        <button className="icon-btn" onClick={toggleTheme} title={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'} aria-label="Toggle theme">
          <Icon name={theme === 'light' ? 'moon' : 'sun'} size={16} />
        </button>
        <button className={`chat-btn ${chatOpen ? 'active' : ''}`} onClick={() => setChatOpen(!chatOpen)} aria-expanded={chatOpen}>
          <img src="assets/bot.png" alt="" />
          <span className="chat-btn-label">AI Analyst</span>
          {chat.mode !== 'INACTIVE' && !chatOpen && <span className="chat-btn-dot" aria-label="Claim loaded" />}
        </button>
      </div>
    </nav>
  );
}
