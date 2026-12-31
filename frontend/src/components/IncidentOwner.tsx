import { useState } from 'react';
import type { TriggerToast } from '../hooks/useToast';
import type { Incident, UserResponse } from '../types/api';
import { callIncidentsApi, isOwned, messageOf } from '../utils/incidents';

export interface IncidentOwnerProps {
  incident: Pick<Incident, 'id' | 'assigned_to' | 'pod_name'>;
  user: UserResponse | null;
  onChanged: () => void;
  triggerToast?: TriggerToast;
  /** The id of the text that says what the button does. */
  says?: string;
}

/** Who has the incident, and for those who may (operators and admins) a button to claim it, take it over or release it. */
export default function IncidentOwner({ incident, user, onChanged, triggerToast, says }: IncidentOwnerProps) {
  const [saving, setSaving] = useState(false);
  const owner = incident.assigned_to;
  const mine = Boolean(user && owner === user.email);
  const canAct = Boolean(user && user.role !== 'viewer');
  const label = mine ? 'Release' : isOwned(owner) ? 'Take over' : 'Claim';

  const change = async () => {
    if (!user) return;
    setSaving(true);
    try {
      await callIncidentsApi(`/${encodeURIComponent(incident.id)}/assign`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ assigned_to: mine ? 'unassigned' : user.email }),
      });
      onChanged();
    } catch (err) {
      triggerToast?.(`Couldn't change the owner: ${messageOf(err)}`, 'error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="zq-inc-owner">
      <span className={isOwned(owner) ? '' : 'zq-inc-muted'}>{mine ? 'You' : isOwned(owner) ? owner : 'Unassigned'}</span>
      {canAct && (
        <button
          type="button"
          className="btn btn-secondary zq-btn-sm"
          onClick={change}
          disabled={saving}
          aria-describedby={says}
          aria-label={`${label} the incident on ${incident.pod_name || 'the cluster'}`}
        >
          {label}
        </button>
      )}
    </div>
  );
}
