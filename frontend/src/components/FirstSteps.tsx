import { useState } from 'react';
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { BookOpen, FlaskConical, Plus, UserPlus } from 'lucide-react';
import type { UserResponse } from '../types/api';
import { canConnectClusters, hasRole, LIMITED } from '../utils/roles';

export interface FirstStepsProps {
  user: UserResponse;
  onConnectCluster: () => void;
  onAddDemo: () => Promise<void>;
  onOpenDocs: () => void;
}

/** The overview of an organization without a cluster: what to do first, as far as this person may do it. */
export default function FirstSteps({ user, onConnectCluster, onAddDemo, onOpenDocs }: FirstStepsProps) {
  const [adding, setAdding] = useState(false);
  const addDemo = async () => {
    setAdding(true);
    await onAddDemo();
    setAdding(false);
  };
  const guide = (
    <button type="button" className="btn btn-secondary" onClick={onOpenDocs}><BookOpen size={16} aria-hidden="true" /> Open the setup guide</button>
  );
  const step = (title: string, text: string, actions: ReactNode) => (
    <li className="zq-first-step">
      <h3>{title}</h3>
      <p>{text}</p>
      <div className="zq-first-step-actions">{actions}</div>
    </li>
  );

  if (user.limited_to_clusters) {
    return (
      <section className="zq-page-card" aria-labelledby="first-steps-title">
        <h2 id="first-steps-title" className="zq-page-title">There is no cluster for you to see</h2>
        <p className="zq-section-note">{LIMITED} None of them is connected now. Ask an admin to give you another one.</p>
      </section>
    );
  }
  return (
    <section className="zq-page-card" aria-labelledby="first-steps-title">
      <h2 id="first-steps-title" className="zq-page-title">No cluster is connected yet</h2>
      <p className="zq-section-note">
        Once a cluster reports, this page shows what needs attention, the state of the fleet and how fresh the data is.
        {!canConnectClusters(user) && ' An operator or admin of your organization can connect one.'}
      </p>
      {!canConnectClusters(user) ? <div className="zq-overview-start">{guide}</div> : (
        <ol className="zq-first-steps">
          {step(
            'Connect a cluster',
            'Install a small agent in it. It only sends data out, so nothing has to reach into your cluster, and it can only read unless you let it apply fixes.',
            <>
              <button type="button" className="btn btn-primary" onClick={onConnectCluster}><Plus size={16} aria-hidden="true" /> Connect a cluster</button>
              {guide}
            </>,
          )}
          {step(
            'Or look around with a demo',
            'Adds a made-up, healthy cluster, to see how the pages look with data in them. It is marked as demo data, and you can remove it at any time.',
            <button type="button" className="btn btn-secondary" onClick={addDemo} disabled={adding}>
              <FlaskConical size={16} aria-hidden="true" /> {adding ? 'Adding the demo cluster…' : 'Add a demo cluster'}
            </button>,
          )}
          {hasRole(user, 'admin') && step(
            'Invite a colleague',
            'You choose which clusters they see, and whether they can only look, also run and approve fixes, or manage everything.',
            <Link className="btn btn-secondary" to="/organization#invite"><UserPlus size={16} aria-hidden="true" /> Invite a colleague</Link>,
          )}
        </ol>
      )}
    </section>
  );
}
