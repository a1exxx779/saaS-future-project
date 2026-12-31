import NotForYou from '../components/NotForYou';
import PagePanel, { LoadProblem } from '../components/PagePanel';
import Placeholder, { PlanShape } from '../components/Placeholder';
import PlanCard from '../components/PlanCard';
import { useAnswer } from '../hooks/useAnswer';
import type { OrgPlan } from '../types/api';
import { hasRole } from '../utils/roles';
import '../styles/settings.css';

/** What the organization's plan allows, and how much of it is used. */
export default function PlanPage({ user = null }: { user?: { role?: string } | null }) {
  const isAdmin = hasRole(user, 'admin');
  const plan = useAnswer<OrgPlan>(isAdmin ? '/api/v1/org/plan' : null);
  if (!isAdmin) return <NotForYou title="Plan" what="How many clusters, nodes and people your organization may have." />;
  return (
    <div className="zq-stack-lg zq-settings">
      {plan.data ? <PlanCard plan={plan.data} /> : (
        <PagePanel title="Your plan">
          {plan.error ? <LoadProblem what="the plan" error={plan.error} onRetry={plan.reload} /> : <Placeholder text="Loading the plan…"><PlanShape /></Placeholder>}
        </PagePanel>
      )}
    </div>
  );
}
