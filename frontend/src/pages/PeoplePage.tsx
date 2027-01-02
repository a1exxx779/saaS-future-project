import { useEffect, useRef } from 'react';
import InvitationsCard from '../components/InvitationsCard';
import type { Invite } from '../components/InvitationsCard';
import MembersCard from '../components/MembersCard';
import type { Member } from '../components/MembersCard';
import NotForYou from '../components/NotForYou';
import RefreshButton from '../components/RefreshButton';
import { useAnswer } from '../hooks/useAnswer';
import type { FleetCluster } from '../hooks/useClusters';
import type { TriggerToast } from '../hooks/useToast';
import { hasRole } from '../utils/roles';
import '../styles/forms.css';
import '../styles/settings.css';

export interface PeoplePageProps {
  user?: { id?: string; role?: string } | null;
  clusters?: FleetCluster[];
  triggerToast?: TriggerToast;
}

const NO_CLUSTERS: FleetCluster[] = [];

/** Who belongs to the organization, and who is invited. Admins only: the server refuses everybody else. */
export default function PeoplePage({ user = null, clusters = NO_CLUSTERS, triggerToast }: PeoplePageProps) {
  const isAdmin = hasRole(user, 'admin');
  const members = useAnswer<{ members?: Member[] }>(isAdmin ? '/api/v1/org/members' : null);
  const invites = useAnswer<{ invites?: Invite[] }>(isAdmin ? '/api/v1/org/invites' : null);

  // "Invite a colleague" on the overview leads here: to the form, once what is above it has loaded, and only the first time.
  const inviteEmail = useRef<HTMLInputElement>(null);
  const inviteShown = useRef(false);
  const settled = isAdmin && [members, invites].every((answer) => answer.data || answer.error);
  useEffect(() => {
    if (!settled || inviteShown.current || window.location.hash !== '#invite') return;
    inviteShown.current = true;
    document.getElementById('invite')?.scrollIntoView?.({ block: 'start' });
    inviteEmail.current?.focus({ preventScroll: true });
  }, [settled]);

  if (!isAdmin) return <NotForYou title="People" what="Who belongs to your organization, and who is invited." />;
  return (
    <div className="zq-stack-lg zq-settings">
      <MembersCard userId={user?.id} members={members} clusters={clusters} triggerToast={triggerToast} actions={<RefreshButton answers={[members, invites]} />} />
      <div id="invite"><InvitationsCard invites={invites} clusters={clusters} emailRef={inviteEmail} triggerToast={triggerToast} /></div>
    </div>
  );
}
