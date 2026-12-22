import { useEffect } from 'react';
import { TopNav } from './components/TopNav';
import { ChatDrawer } from './components/ChatDrawer';
import { OverviewTab } from './tabs/OverviewTab';
import { ShapTab } from './tabs/ShapTab';
import { InteractionsTab } from './tabs/InteractionsTab';
import { ThynkTab } from './tabs/ThynkTab';
import { KnowledgeBaseTab } from './tabs/KnowledgeBaseTab';
import { useApp, type TabId } from './state/AppContext';
import { REGIONS } from './lib/region';

// Every tab stays mounted (hidden when inactive) so selections, searches and
// scroll state survive tab switches. Hidden charts are not drawn until shown.
const PANELS: { id: TabId; el: JSX.Element }[] = [
  { id: 'overview', el: <OverviewTab /> },
  { id: 'knowledgebase', el: <KnowledgeBaseTab /> },
  { id: 'thynk', el: <ThynkTab /> },
  { id: 'interactions', el: <InteractionsTab /> },
  { id: 'shap', el: <ShapTab /> },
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
            <div key={p.id} role="tabpanel" hidden={tab !== p.id} className="panel">{p.el}</div>
          ))}
        </div>
      </main>
      <ChatDrawer />
    </div>
  );
}
