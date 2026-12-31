import EncryptionKeyCard, { ENCRYPTION_KEY } from '../components/EncryptionKeyCard';
import type { EncryptionKeyStatus } from '../components/EncryptionKeyCard';
import NewCustomersCard, { NEW_CUSTOMERS } from '../components/NewCustomersCard';
import type { OrganizationInvite } from '../components/NewCustomersCard';
import NotForYou from '../components/NotForYou';
import RefreshButton from '../components/RefreshButton';
import ServerAlertsCard, { SERVER_ALERTS } from '../components/ServerAlertsCard';
import type { ServerAlerts } from '../components/ServerAlertsCard';
import { useAnswer } from '../hooks/useAnswer';
import type { TriggerToast } from '../hooks/useToast';
import { runsServer } from '../navigation';
import '../styles/forms.css';
import '../styles/settings.css';

export interface ServerPageProps {
  user?: { role?: string; can_invite_organizations?: boolean } | null;
  triggerToast?: TriggerToast;
}

/** What concerns this ZELQORA server, not an organization on it. Only for the people who run it (OPERATOR_EMAILS). */
export default function ServerPage({ user = null, triggerToast }: ServerPageProps) {
  const allowed = runsServer(user);
  const encryptionKey = useAnswer<EncryptionKeyStatus>(allowed ? ENCRYPTION_KEY : null);
  const customers = useAnswer<{ invites?: OrganizationInvite[] }>(allowed ? NEW_CUSTOMERS : null);
  const serverAlerts = useAnswer<ServerAlerts>(allowed ? SERVER_ALERTS : null);
  if (!allowed) return <NotForYou server title="This server" what="New customers, and problems of ZELQORA itself." />;
  return (
    <div className="zq-stack-lg zq-settings">
      <EncryptionKeyCard status={encryptionKey} />
      <NewCustomersCard invites={customers} triggerToast={triggerToast} actions={<RefreshButton answers={[customers, encryptionKey, serverAlerts]} />} />
      <ServerAlertsCard alerts={serverAlerts} triggerToast={triggerToast} />
    </div>
  );
}
