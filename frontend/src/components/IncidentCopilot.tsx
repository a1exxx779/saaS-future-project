import { Bot } from 'lucide-react';
import { useCopilotChat, useCopilotProvider } from '../hooks/useCopilotChat';
import type { FleetCluster } from '../hooks/useClusters';
import type { TriggerToast } from '../hooks/useToast';
import type { IncidentDetail } from '../types/api';
import { inferDeploymentName } from '../utils/deploymentName';
import CopilotConversation from './CopilotConversation';

export interface IncidentCopilotProps {
  incident: IncidentDetail;
  clusters: FleetCluster[];
  canAct: boolean;
  onChanged: () => void;
  triggerToast?: TriggerToast;
}

const OPEN = ['Why is it failing?', 'What changed before it failed?', 'Will users notice the fix?', 'How do I check it myself?'];
const RESOLVED = ['What happened here?', 'What changed before it failed?'];

/** The copilot next to an incident. The server tells it what is recorded about this one. */
export default function IncidentCopilot({ incident, clusters, canAct, onChanged, triggerToast }: IncidentCopilotProps) {
  const provider = useCopilotProvider(true);
  const chat = useCopilotChat({
    greeting: 'Ask me about this incident. I know its error, its last log lines, what changed before it and the fixes so far.',
    clusters, incidentId: incident.id,
  });
  const pod = incident.pod_name;
  const known = pod ? {
    clusterId: incident.cluster_id, namespace: incident.namespace || 'default', podName: pod, names: [pod, inferDeploymentName(pod)],
  } : undefined;

  return (
    <section className="zq-inc-copilot" aria-labelledby="incident-copilot-title">
      <h3 id="incident-copilot-title"><Bot size={16} aria-hidden="true" /> Ask the copilot</h3>
      {provider && <p className="zq-section-note">{provider}</p>}
      <CopilotConversation
        chat={chat}
        suggestions={incident.status === 'ACTIVE' ? OPEN : RESOLVED}
        placeholder="Ask about this incident"
        clusters={clusters}
        known={known}
        canSend={canAct}
        onFixSent={onChanged}
        triggerToast={triggerToast}
      />
    </section>
  );
}
