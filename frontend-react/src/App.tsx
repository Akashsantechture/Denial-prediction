import { useEffect } from 'react';
import { TopNav } from './components/TopNav';
import { ChatDrawer } from './components/ChatDrawer';
import { PageHeader } from './components/PageHeader';
import type { IconName } from './components/Icon';
import { OverviewTab } from './tabs/OverviewTab';
import { ShapTab } from './tabs/ShapTab';
import { InteractionsTab } from './tabs/InteractionsTab';
import { ThynkTab } from './tabs/ThynkTab';
import { KnowledgeBaseTab } from './tabs/KnowledgeBaseTab';
import { useApp, type TabId } from './state/AppContext';
import { REGIONS } from './lib/region';

// Every tab stays mounted (hidden when inactive) so selections, searches and
// scroll state survive tab switches. Hidden charts are not drawn until shown.
const PANELS: { id: TabId; icon: IconName; title: string; description: string; el: JSX.Element }[] = [
  { id: 'overview', icon: 'heart-pulse', title: 'Claim denial risk assessment',
    description: 'Score a claim before submission: overall denial likelihood, per-activity risk and the factors behind it.', el: <OverviewTab /> },
  { id: 'knowledgebase', icon: 'book', title: 'Rule knowledge base',
    description: 'Search regulatory and payer rules by rule ID, medical code or topic, with guidelines and fixes.', el: <KnowledgeBaseTab /> },
  { id: 'thynk', icon: 'shield-check', title: 'Thynk findings',
    description: 'Rule-engine validation of the active claim: what fired, at which severity, and on which line.', el: <ThynkTab /> },
  { id: 'interactions', icon: 'layers', title: 'Feature interactions',
    description: 'How claim factors combine to push an activity toward denial, from pairs up to four-way combinations.', el: <InteractionsTab /> },
  { id: 'shap', icon: 'target', title: 'Model explainability',
    description: 'SHAP breakdown of each activity’s prediction: which features raise or lower the denial risk, and by how much.', el: <ShapTab /> },
];

export default function App() {
  const { tab, chatOpen, region } = useApp();
  useEffect(() => { document.title = `ClaimAI — Denial Prediction (${REGIONS[region].regulator})`; }, [region]);
  useEffect(() => { window.scrollTo({ top: 0 }); }, [tab]);

  return (
    <div className={`app ${chatOpen ? 'drawer-open' : ''}`}>
      <TopNav />
      <main className="main">
        <div className="content">
          {PANELS.map(p => (
            <div key={p.id} role="tabpanel" hidden={tab !== p.id} className="panel">
              <PageHeader icon={p.icon} title={p.title} description={p.description} />
              {p.el}
            </div>
          ))}
        </div>
        <footer className="app-footer">
          <span>ClaimAI · Denial Prediction — Santechture</span>
          <span>Decision support only. Predictions do not replace payer adjudication or clinical judgement.</span>
        </footer>
      </main>
      <ChatDrawer />
    </div>
  );
}
