import { useEffect, useRef } from 'react';
import { Trash2 } from 'lucide-react';
import { useClusterLoad } from '../hooks/useClusterLoad';
import { count } from '../utils/words';
import { ClustersNotice } from './FleetListParts';
import PagePanel from './PagePanel';

export interface RemoveClustersCardProps {
  /** All of them, whatever the search shows. */
  clusterCount: number;
  onRemoveAll: () => Promise<void>;
}

/** Removes every cluster of the organization at once (admins only). One is removed in its own window. */
export default function RemoveClustersCard({ clusterCount, onRemoveAll }: RemoveClustersCardProps) {
  const { loaded } = useClusterLoad();
  const none = useRef<HTMLParagraphElement>(null);
  const pressed = useRef(false);
  const clusters = count(clusterCount, 'cluster', 'clusters');
  const remove = async () => {
    if (!window.confirm(`Remove all ${clusters} from ZELQORA?\n\nTheir incidents, fixes, rules for fixes and history are deleted for good.`)) return;
    pressed.current = true;
    await onRemoveAll();
  };
  useEffect(() => {
    if (clusterCount === 0 && pressed.current) none.current?.focus(); // the button that had the focus is gone
  }, [clusterCount]);
  return (
    <PagePanel
      title="Remove all clusters" who="Only admins can do this."
      note="Deletes every cluster from ZELQORA with its incidents, fixes, rules for fixes and history, for good. The audit log stays. Nothing changes inside your clusters: an agent keeps running until you uninstall it. To remove only one, open it on the Clusters page."
    >
      {!loaded && clusterCount === 0 ? <ClustersNotice /> : (
        <div className="zq-row-actions">
          {clusterCount === 0 ? <p ref={none} tabIndex={-1} className="zq-section-note">No cluster is connected.</p> : (
            <button type="button" className="btn btn-secondary zq-btn-danger" onClick={remove}><Trash2 size={14} aria-hidden="true" /> Remove all ({clusterCount})</button>
          )}
        </div>
      )}
    </PagePanel>
  );
}
