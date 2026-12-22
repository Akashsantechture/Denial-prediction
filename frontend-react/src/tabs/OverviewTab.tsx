import { KpiStrip } from './overview/KpiStrip';
import { ClaimForm } from './overview/ClaimForm';
import { OverviewResults } from './overview/OverviewResults';
import { Placeholder } from '../components/ui';
import { useApp } from '../state/AppContext';

export function OverviewTab() {
  const { claim } = useApp();
  const scrollToResults = () =>
    requestAnimationFrame(() => document.getElementById('overview-results')?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  return (
    <div className="stack">
      <KpiStrip />
      <ClaimForm onResult={scrollToResults} />
      {claim ? <OverviewResults claim={claim} /> : <Placeholder icon="bar-chart">Submit a claim above to see the denial likelihood assessment.</Placeholder>}
    </div>
  );
}
