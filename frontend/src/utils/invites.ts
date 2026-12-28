export type InviteState = 'Open' | 'Used' | 'Expired';

/** The order invites are listed in. */
export const INVITE_STATES: InviteState[] = ['Open', 'Expired', 'Used'];

export const inviteState = (invite: { used_at?: string | null; expires_at?: string | null }, now: number): InviteState => {
  if (invite.used_at) return 'Used';
  return invite.expires_at && Date.parse(invite.expires_at) <= now ? 'Expired' : 'Open';
};

/** The part of the answer to a new invite that says how it reaches the person. */
export interface InviteDelivery {
  email?: string | null;
  emailed?: boolean;
  email_problem?: string | null;
}

export const inviteDelivery = ({ emailed, email_problem: problem, email }: InviteDelivery): string => {
  if (emailed) return `Invite emailed to ${email}. You don't need to send them this token.`;
  return problem ? `${problem} Send ${email} this token yourself.` : 'Send this token to the person you are inviting. They enter it when they register.';
};
