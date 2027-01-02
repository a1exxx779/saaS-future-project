import { useCallback, useState } from 'react';
import GroupRolesCard, { GROUPS } from '../components/GroupRolesCard';
import NotForYou from '../components/NotForYou';
import OidcSettingsCard from '../components/OidcSettingsCard';
import RefreshButton from '../components/RefreshButton';
import RequireMfaCard, { SECURITY } from '../components/RequireMfaCard';
import SamlSettingsCard from '../components/SamlSettingsCard';
import ScimSettingsCard from '../components/ScimSettingsCard';
import { useAnswer } from '../hooks/useAnswer';
import type { FleetCluster } from '../hooks/useClusters';
import type { TriggerToast } from '../hooks/useToast';
import type { OrgGroups } from '../types/api';
import { hasRole } from '../utils/roles';
import '../styles/forms.css';
import '../styles/settings.css';

export interface SignInPageProps {
  user?: { id?: string; role?: string; org_id?: string } | null;
  clusters?: FleetCluster[];
  triggerToast?: TriggerToast;
}

/** How everybody signs in, and what an identity provider decides. Admins only: the server refuses everybody else. */
export default function SignInPage({ user = null, clusters, triggerToast }: SignInPageProps) {
  const isAdmin = hasRole(user, 'admin');
  const security = useAnswer<{ require_mfa?: boolean }>(isAdmin ? SECURITY : null);
  const groups = useAnswer<Partial<OrgGroups>>(isAdmin ? GROUPS : null);
  const [sync, setSync] = useState(false);
  const notify = useCallback<TriggerToast>((message, kind) => triggerToast?.(message, kind), [triggerToast]);

  if (!isAdmin) return <NotForYou title="Sign-in" what="How the people in your organization sign in." />;
  const orgId = user?.org_id || 'org-default';
  // Groups come from an identity provider with a token. They stay, and give their roles, when the token is revoked.
  const grouped = sync || groups.error !== '' || Boolean(groups.data?.groups?.length);
  return (
    <div className="zq-stack-lg zq-settings">
      <RequireMfaCard security={security} triggerToast={triggerToast} />
      <OidcSettingsCard orgId={orgId} triggerToast={triggerToast} />
      <SamlSettingsCard orgId={orgId} notify={notify} />
      <ScimSettingsCard notify={notify} onLoaded={setSync} />
      {grouped && <GroupRolesCard userId={user?.id} groups={groups} clusters={clusters} triggerToast={triggerToast} actions={<RefreshButton answers={[groups]} />} />}
    </div>
  );
}
