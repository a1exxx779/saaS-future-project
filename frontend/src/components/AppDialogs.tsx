import { lazy, Suspense } from 'react';
import AuthModal from './AuthModal';
import type { Dialogs } from '../hooks/useDialogs';
import type { EmailLink } from '../hooks/useEmailLink';
import type { AddClusterResult, FleetCluster } from '../hooks/useClusters';
import type { TriggerToast } from '../hooks/useToast';
import type { UserResponse } from '../types/api';

// Lazy chunks: each dialog's code loads the first time it opens (PR G-3). The sign-in dialog stays in the entry chunk.
const ClusterDetailModal = lazy(() => import('./ClusterDetailModal'));
const AddClusterModal = lazy(() => import('./AddClusterModal'));
const IncidentHistoryModal = lazy(() => import('./IncidentHistoryModal'));
const CostRadarModal = lazy(() => import('./CostRadarModal'));
const ScorecardModal = lazy(() => import('./ScorecardModal'));
const SecurityAuditModal = lazy(() => import('./SecurityAuditModal'));
const TerminalModal = lazy(() => import('./TerminalModal'));
const DocsModal = lazy(() => import('./DocsModal'));
const SplashScreenModal = lazy(() => import('./SplashScreenModal'));
const InteractiveDemoShowcase = lazy(() => import('./InteractiveDemoShowcase'));
const GitOpsDriftModal = lazy(() => import('./GitOpsDriftModal'));
const FleetReportModal = lazy(() => import('./FleetReportModal'));

const clusterKey = (c: Partial<FleetCluster> | null | undefined): string | undefined => c?.cluster_id || c?.id;

export interface AppDialogsProps {
  dialogs: Dialogs;
  clusters: FleetCluster[];
  user: UserResponse | null;
  selectedCluster: FleetCluster | null;
  setSelectedCluster: (cluster: FleetCluster | null) => void;
  onAddCluster: (data: Record<string, unknown>) => Promise<AddClusterResult>;
  onDeleteCluster: (clusterId: string) => Promise<void>;
  onSignedIn: (user: UserResponse, token: string) => void;
  /** The link from an email the app was opened with: the sign-in dialog starts at its step. */
  emailLink?: EmailLink | null;
  onEmailLinkDone?: () => void;
  onOpenApprovals: () => void;
  triggerToast: TriggerToast;
}

/** Every dialog of the app, shown from the dialog state; a cluster's detail follows the selected cluster. */
export default function AppDialogs({
  dialogs,
  clusters,
  user,
  selectedCluster,
  setSelectedCluster,
  onAddCluster,
  onDeleteCluster,
  onSignedIn,
  emailLink = null,
  onEmailLinkDone,
  onOpenApprovals,
  triggerToast,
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
          <ClusterDetailModal
            cluster={liveSelected}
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

        {isOpen('incidents') && <IncidentHistoryModal user={user} onClose={() => close('incidents')} />}

        {isOpen('costRadar') && <CostRadarModal onClose={() => close('costRadar')} />}

        {isOpen('scorecard') && (
          <ScorecardModal
            clusterId={selectedKey || clusterKey(clusters[0])}
            onClose={() => close('scorecard')}
          />
        )}

        {isOpen('security') && <SecurityAuditModal onClose={() => close('security')} />}

        {isOpen('terminal') && <TerminalModal onClose={() => close('terminal')} />}

        {isOpen('docs') && <DocsModal onClose={() => close('docs')} />}

        {isOpen('presentation') && <InteractiveDemoShowcase onClose={() => close('presentation')} />}

        {isOpen('tour') && (
          <SplashScreenModal
            onClose={() => close('tour')}
            onOpenDocs={() => dialogs.openFromTour('docs')}
            onOpenPresentation={() => dialogs.openFromTour('presentation')}
          />
        )}

        {isOpen('gitops') && <GitOpsDriftModal onClose={() => close('gitops')} triggerToast={triggerToast} />}

        {isOpen('report') && <FleetReportModal clusters={clusters} onClose={() => close('report')} />}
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
