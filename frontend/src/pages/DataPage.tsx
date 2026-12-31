import { useCallback } from 'react';
import OldDataCard from '../components/OldDataCard';
import OrganizationDataCard from '../components/OrganizationDataCard';
import PagePanel from '../components/PagePanel';
import RemoveClustersCard from '../components/RemoveClustersCard';
import type { TriggerToast } from '../hooks/useToast';
import { hasRole } from '../utils/roles';
import '../styles/forms.css';
import '../styles/settings.css';

export interface DataPageProps {
  user?: { role?: string; org_id?: string } | null;
  clusterCount?: number;
  onRemoveAllClusters?: () => Promise<void>;
  /** After an import, so the cluster list shows what came back. */
  onImported?: () => void;
  /** After the deletion: this browser forgets the session. */
  onDeleted?: () => void;
  triggerToast?: TriggerToast;
}

/** What ZELQORA keeps and for how long, taking it out, and deleting it. */
export default function DataPage({ user = null, clusterCount = 0, onRemoveAllClusters, onImported, onDeleted, triggerToast }: DataPageProps) {
  const isAdmin = hasRole(user, 'admin');
  const notify = useCallback<TriggerToast>((message, kind) => triggerToast?.(message, kind), [triggerToast]);
  return (
    <div className="zq-stack-lg zq-settings">
      <OldDataCard canDelete={isAdmin} triggerToast={triggerToast} />
      {isAdmin ? (
        <>
          <OrganizationDataCard orgId={user?.org_id || 'org-default'} notify={notify} onImported={onImported} onDeleted={() => onDeleted?.()} />
          {onRemoveAllClusters && <RemoveClustersCard clusterCount={clusterCount} onRemoveAll={onRemoveAllClusters} />}
        </>
      ) : <PagePanel title="Your organization’s data" note="Only an admin of your organization can download it, bring it back or delete it." />}
    </div>
  );
}
