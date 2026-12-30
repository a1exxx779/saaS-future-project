import { lazy, Suspense } from 'react';
import AuthModal from './AuthModal';
import type { Dialogs } from '../hooks/useDialogs';
import type { EmailLink } from '../hooks/useEmailLink';
import type { AddClusterResult, FleetCluster } from '../hooks/useClusters';
import type { UserResponse } from '../types/api';
import { neverReported } from '../utils/clusterState';
import { hasRole } from '../utils/roles';

// Lazy chunks: each dialog's code loads the first time it opens (PR G-3). Signing in stays in the entry chunk.
const OpenCluster = lazy(() => import('./OpenCluster'));
const AddClusterModal = lazy(() => import('./AddClusterModal'));
const SecurityAuditModal = lazy(() => import('./SecurityAuditModal'));
const TerminalModal = lazy(() => import('./TerminalModal'));
const DocsModal = lazy(() => import('./DocsModal'));
const ShortcutsModal = lazy(() => import('./ShortcutsModal'));
const ProductTour = lazy(() => import('./ProductTour'));

const clusterKey = (c: Partial<FleetCluster> | null | undefined): string | undefined => c?.cluster_id || c?.id;

export interface AppDialogsProps {
  user: UserResponse | null;
  dialogs: Dialogs;
  clusters: FleetCluster[];
  selectedCluster: FleetCluster | null;
  setSelectedCluster: (cluster: FleetCluster | null) => void;
  onAddCluster: (data: Record<string, unknown>) => Promise<AddClusterResult>;
  onDeleteCluster: (clusterId: string) => Promise<void>;
  onSignedIn: (user: UserResponse, token: string) => void;
  /** The link from an email the app was opened with: the sign-in dialog starts at its step. */
  emailLink?: EmailLink | null;
  onEmailLinkDone?: () => void;
  onOpenApprovals: () => void;
}

/** Every dialog of the app, shown from the dialog state; a cluster's detail follows the selected cluster. */
export default function AppDialogs({
  user,
  dialogs,
  clusters,
  selectedCluster,
  setSelectedCluster,
  onAddCluster,
  onDeleteCluster,
  onSignedIn,
  emailLink = null,
  onEmailLinkDone,
  onOpenApprovals,
}: AppDialogsProps) {
  const { isOpen, close } = dialogs;
  const selectedKey = clusterKey(selectedCluster);
  // The live copy of the selected cluster, so its detail follows the stream.
  const liveSelected = selectedCluster ? clusters.find((c) => clusterKey(c) === selectedKey) || selectedCluster : null;

  return (
    <>
      {/* No fallback, so nothing flashes while a dialog's code loads. */}
      <Suspense fallback={null}>
        {liveSelected && (
          <OpenCluster
            key={selectedKey}
            user={user}
            summary={liveSelected}
            onClose={() => setSelectedCluster(null)}
            onDeleteCluster={onDeleteCluster}
            onNavigateApprovals={() => {
              setSelectedCluster(null);
              onOpenApprovals();
            }}
          />
        )}

        {isOpen('addCluster') && (
          <AddClusterModal
            onClose={() => close('addCluster')}
            onSubmit={onAddCluster}
            onOpenDocs={() => dialogs.open('docs')}
          />
        )}

        {isOpen('security') && <SecurityAuditModal clusterCount={clusters.length} silentCount={clusters.filter(neverReported).length} onClose={() => close('security')} />}

        {isOpen('terminal') && <TerminalModal onClose={() => close('terminal')} />}

        {isOpen('docs') && <DocsModal onClose={() => close('docs')} />}

        {isOpen('shortcuts') && <ShortcutsModal admin={hasRole(user, 'admin')} onClose={() => close('shortcuts')} />}

        {isOpen('tour') && (
          <ProductTour
            onClose={() => close('tour')}
            onOpenDocs={() => dialogs.open('docs')}
          />
        )}
      </Suspense>

      {isOpen('auth') && (
        <AuthModal
          key={emailLink?.token || 'auth'}
          emailLink={emailLink}
          onClose={() => {
            close('auth');
            onEmailLinkDone?.();
          }}
          onAuthSuccess={onSignedIn}
        />
      )}
    </>
  );
}
