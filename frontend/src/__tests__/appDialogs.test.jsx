// v4 item 16, part D: AppDialogs shows each dialog from the dialog state and wires its callbacks back to it.
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { useState } from 'react';
import { render, screen, fireEvent, act, waitFor } from '@testing-library/react';

// Each dialog is a stub: a region named after it, a button per callback prop, and its data props as JSON.
const { stub } = vi.hoisted(() => ({
  stub: (name) =>
    function StubDialog(props) {
      const callbacks = Object.entries(props).filter(([, v]) => typeof v === 'function');
      const data = Object.fromEntries(Object.entries(props).filter(([, v]) => typeof v !== 'function'));
      return (
        <section aria-label={name}>
          {callbacks.map(([key, fn]) => (
            <button key={key} type="button" onClick={() => fn()}>{`${name}.${key}`}</button>
          ))}
          <pre data-testid={`${name}-props`}>{JSON.stringify(data)}</pre>
        </section>
      );
    },
}));

vi.mock('../components/AuthModal', () => ({ default: stub('AuthModal') }));
vi.mock('../components/ClusterDetailModal', () => ({ default: stub('ClusterDetailModal') }));
vi.mock('../components/AddClusterModal', () => ({ default: stub('AddClusterModal') }));
vi.mock('../components/IncidentHistoryModal', () => ({ default: stub('IncidentHistoryModal') }));
vi.mock('../components/CostRadarModal', () => ({ default: stub('CostRadarModal') }));
vi.mock('../components/ScorecardModal', () => ({ default: stub('ScorecardModal') }));
vi.mock('../components/SecurityAuditModal', () => ({ default: stub('SecurityAuditModal') }));
vi.mock('../components/TerminalModal', () => ({ default: stub('TerminalModal') }));
vi.mock('../components/DocsModal', () => ({ default: stub('DocsModal') }));
vi.mock('../components/SplashScreenModal', () => ({ default: stub('SplashScreenModal') }));
vi.mock('../components/InteractiveDemoShowcase', () => ({ default: stub('InteractiveDemoShowcase') }));
vi.mock('../components/GitOpsDriftModal', () => ({ default: stub('GitOpsDriftModal') }));
vi.mock('../components/FleetReportModal', () => ({ default: stub('FleetReportModal') }));

import AppDialogs from '../components/AppDialogs';
import { useDialogs } from '../hooks/useDialogs';

const CLUSTERS = [
  { cluster_id: 'c-1', name: 'alpha', overall_status: 'Healthy' },
  { cluster_id: 'c-2', name: 'beta', overall_status: 'Warning' },
];

let api;
function Harness({ clusters = CLUSTERS, initialSelected = null, handlers }) {
  const dialogs = useDialogs();
  const [selected, setSelected] = useState(initialSelected);
  api = { dialogs, setSelected };
  return (
    <AppDialogs
      dialogs={dialogs}
      clusters={clusters}
      user={{ email: 'ana@example.com', role: 'admin' }}
      selectedCluster={selected}
      setSelectedCluster={setSelected}
      {...handlers}
    />
  );
}

const handlers = () => ({
  onAddCluster: vi.fn(),
  onDeleteCluster: vi.fn(),
  onSignedIn: vi.fn(),
  onOpenApprovals: vi.fn(),
  triggerToast: vi.fn(),
});

const dialog = (name) => screen.queryByRole('region', { name });
const propsOf = async (name) => JSON.parse((await screen.findByTestId(`${name}-props`)).textContent);

describe('AppDialogs', () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem('zelqora_hide_splash', 'true');
  });

  it.each([
    ['addCluster', 'AddClusterModal'],
    ['incidents', 'IncidentHistoryModal'],
    ['costRadar', 'CostRadarModal'],
    ['scorecard', 'ScorecardModal'],
    ['security', 'SecurityAuditModal'],
    ['terminal', 'TerminalModal'],
    ['docs', 'DocsModal'],
    ['presentation', 'InteractiveDemoShowcase'],
    ['gitops', 'GitOpsDriftModal'],
    ['report', 'FleetReportModal'],
    ['auth', 'AuthModal'],
  ])('opens %s as %s and closes it', async (name, component) => {
    render(<Harness handlers={handlers()} />);
    expect(dialog(component)).toBeNull();
    act(() => api.dialogs.open(name));
    fireEvent.click(await screen.findByRole('button', { name: `${component}.onClose` }));
    expect(dialog(component)).toBeNull();
    expect(api.dialogs.isOpen(name)).toBe(false);
  });

  it('shows nothing when no dialog is open and no cluster is selected', () => {
    const { container } = render(<Harness handlers={handlers()} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('passes the user, the fleet and the toast to the dialogs that need them', async () => {
    const h = handlers();
    render(<Harness handlers={h} />);
    act(() => api.dialogs.open('incidents'));
    expect((await propsOf('IncidentHistoryModal')).user.email).toBe('ana@example.com');
    act(() => api.dialogs.open('report'));
    expect((await propsOf('FleetReportModal')).clusters).toHaveLength(2);
    act(() => api.dialogs.open('gitops'));
    await screen.findByRole('region', { name: 'GitOpsDriftModal' });
    act(() => api.dialogs.open('addCluster'));
    fireEvent.click(await screen.findByRole('button', { name: 'AddClusterModal.onSubmit' }));
    expect(h.onAddCluster).toHaveBeenCalled();
    act(() => api.dialogs.open('auth'));
    fireEvent.click(screen.getByRole('button', { name: 'AuthModal.onAuthSuccess' }));
    expect(h.onSignedIn).toHaveBeenCalled();
  });

  it('opens the docs from the add-cluster dialog, on top of it', async () => {
    render(<Harness handlers={handlers()} />);
    act(() => api.dialogs.open('addCluster'));
    fireEvent.click(await screen.findByRole('button', { name: 'AddClusterModal.onOpenDocs' }));
    expect(await screen.findByRole('region', { name: 'DocsModal' })).toBeInTheDocument();
    expect(dialog('AddClusterModal')).not.toBeNull();
  });

  it('scores the selected cluster, or the first one when none is selected', async () => {
    render(<Harness handlers={handlers()} />);
    act(() => api.dialogs.open('scorecard'));
    expect((await propsOf('ScorecardModal')).clusterId).toBe('c-1');
    act(() => api.setSelected(CLUSTERS[1]));
    // Selecting a cluster mounts the cluster view, a lazy chunk in the same Suspense boundary: until it loads, React
    // keeps the open dialogs hidden with their previous props. Wait for the update instead of reading the old copy.
    await waitFor(() => expect(JSON.parse(screen.getByTestId('ScorecardModal-props').textContent).clusterId).toBe('c-2'));
  });

  it('goes from the tour to the docs or the presentation, and back', async () => {
    localStorage.removeItem('zelqora_hide_splash');
    render(<Harness handlers={handlers()} />);
    fireEvent.click(await screen.findByRole('button', { name: 'SplashScreenModal.onOpenDocs' }));
    fireEvent.click(await screen.findByRole('button', { name: 'DocsModal.onClose' }));
    fireEvent.click(await screen.findByRole('button', { name: 'SplashScreenModal.onOpenPresentation' }));
    expect(dialog('SplashScreenModal')).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: 'InteractiveDemoShowcase.onClose' }));
    fireEvent.click(await screen.findByRole('button', { name: 'SplashScreenModal.onClose' }));
    expect(dialog('SplashScreenModal')).toBeNull();
  });

  it("shows the selected cluster's live copy, and closes it", async () => {
    const stale = { cluster_id: 'c-2', name: 'beta', overall_status: 'Healthy' };
    render(<Harness handlers={handlers()} initialSelected={stale} />);
    expect((await propsOf('ClusterDetailModal')).cluster.overall_status).toBe('Warning');
    fireEvent.click(screen.getByRole('button', { name: 'ClusterDetailModal.onClose' }));
    expect(dialog('ClusterDetailModal')).toBeNull();
  });

  it('keeps showing a selected cluster that left the fleet', async () => {
    const gone = { id: 'old', name: 'gone' };
    render(<Harness handlers={handlers()} initialSelected={gone} />);
    expect((await propsOf('ClusterDetailModal')).cluster.name).toBe('gone');
  });

  it("goes from a cluster's detail to the approvals, closing the detail", async () => {
    const h = handlers();
    render(<Harness handlers={h} initialSelected={CLUSTERS[0]} />);
    fireEvent.click(await screen.findByRole('button', { name: 'ClusterDetailModal.onDeleteCluster' }));
    expect(h.onDeleteCluster).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'ClusterDetailModal.onNavigateApprovals' }));
    expect(h.onOpenApprovals).toHaveBeenCalledTimes(1);
    expect(dialog('ClusterDetailModal')).toBeNull();
  });
});
