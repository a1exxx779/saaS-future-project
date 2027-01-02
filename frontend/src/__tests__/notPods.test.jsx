// v5 item 27: a failed job and an almost full volume are problems too, but they aren't pods.
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';

vi.mock('../api/client', async (importOriginal) => ({ ...(await importOriginal()), apiFetch: vi.fn() }));
vi.mock('../utils/audioFx', () => ({ soundFx: new Proxy({}, { get: () => () => {} }) }));

import { apiFetch } from '../api/client';
import { ClusterIssuesTab } from '../components/cluster-detail/ClusterIssuesTab';
import { ContentsList } from '../components/FleetMapList';
import IncidentStory from '../components/IncidentStory';
import PodsPage from '../pages/PodsPage';
import { clusterContents } from '../utils/fleetMap';
import { describeCommand, otherKind } from '../utils/problemKind';

const plan = (over) => ({ kind: 'job_failed', problem: 'Job migrate failed.', action: null, automatic: false, fix: 'Look in its log.', command: 'kubectl logs job/migrate -n shop', needs_approval: false, may_not_help: false, ...over });
const JOB = { pod_name: 'migrate', namespace: 'shop', status: 'JobFailed', restart_count: 0, last_reason: 'Error (exit code 1)', log_tail: 'no such table', fix_plan: plan() };
const VOLUME = { pod_name: 'data-db-0', namespace: 'shop', status: 'VolumeAlmostFull', restart_count: 0, last_reason: '93% full', fix_plan: plan({ kind: 'volume_full', command: 'kubectl patch pvc data-db-0' }) };
const SERVICE = { pod_name: 'checkout', namespace: 'shop', status: 'ServiceWithoutPods', restart_count: 0, last_reason: 'no pod has its labels', service: { reason: 'labels' }, fix_plan: plan({ kind: 'service_without_pods', command: 'kubectl describe service checkout -n shop' }) };
const INGRESS = { pod_name: 'shop', namespace: 'shop', status: 'IngressWithoutService', restart_count: 0, last_reason: 'its Service doesn\'t exist', route: { reason: 'service' }, fix_plan: plan({ kind: 'route_without_service', problem: 'Ingress shop sends requests to a Service that doesn\'t exist.', command: 'kubectl describe ingress shop -n shop' }) };
const CERTIFICATE = { pod_name: 'shop-tls', namespace: 'shop', status: 'CertificateNotRenewed', restart_count: 0, last_reason: 'expires on 12 January 2027, 10:00 UTC', certificate: { reason: 'not_renewed' }, fix_plan: plan({ kind: 'certificate_expires', problem: 'Certificate shop-tls wasn\'t renewed in time.', command: 'kubectl describe certificates.cert-manager.io shop-tls -n shop' }) };
const SHOWN = { ...CERTIFICATE, pod_name: 'api', status: 'IngressCertificateExpires', certificate: { reason: 'expires' } };
const POD = { pod_name: 'web-1', namespace: 'shop', status: 'OOMKilled', restart_count: 4, fix_plan: plan({ action: 'scale_memory', automatic: true }) };

beforeEach(() => vi.clearAllMocks());

describe('what a problem is about', () => {
  it('names the kind, and describes that kind', () => {
    expect(['JobFailed', 'CronJobFailed', 'VolumeAlmostFull', 'ServiceWithoutPods', 'IngressWithoutService', 'HTTPRouteWithoutService', 'GRPCRouteWithoutService', 'CertificateNotRenewed', 'IngressCertificateExpires', 'GatewayCertificateExpires', 'OOMKilled', null].map(otherKind))
      .toEqual(['Job', 'Scheduled job', 'Volume', 'Service', 'Ingress', 'HTTP route', 'gRPC route', 'Certificate', 'Ingress', 'Gateway', '', '']);
    expect([JOB, { ...JOB, status: 'CronJobFailed' }, VOLUME, SERVICE, INGRESS, { ...INGRESS, status: 'HTTPRouteWithoutService' }, CERTIFICATE, SHOWN, { ...SHOWN, status: 'GatewayCertificateExpires' }, { pod_name: 'web-1' }].map(describeCommand)).toEqual([
      'kubectl describe job migrate -n shop', 'kubectl describe cronjob migrate -n shop', 'kubectl describe pvc data-db-0 -n shop',
      'kubectl describe service checkout -n shop', 'kubectl describe ingress shop -n shop', 'kubectl describe httproute shop -n shop',
      'kubectl describe certificates.cert-manager.io shop-tls -n shop', 'kubectl describe ingress api -n shop', 'kubectl describe gateways.gateway.networking.k8s.io api -n shop', 'kubectl describe pod web-1 -n default',
    ]);
  });
});

describe('the window of a cluster', () => {
  const show = (cluster, view = 'failing') => render(
    <ClusterIssuesTab cluster={{ cluster_id: 'c1', issues: [], workloads: [], ...cluster }} workloadView={view} setWorkloadView={vi.fn()} workloadSearch="" setWorkloadSearch={vi.fn()} handleSelfHeal={vi.fn()} />,
  );
  const card = (name) => within(screen.getByRole('heading', { name }).closest('li'));

  it('says what each is, and asks no pod metrics for what has none', () => {
    show({ issues: [JOB, VOLUME, SERVICE, INGRESS, CERTIFICATE, SHOWN, POD] });
    expect(screen.getByRole('button', { name: 'Failing (7)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'All pods (1)' })).toBeInTheDocument();
    expect(card('migrate').getByText('Job, in shop')).toBeInTheDocument();
    expect(card('data-db-0').getByText('Volume, in shop')).toBeInTheDocument();
    expect(card('checkout').getByText('Service, in shop')).toBeInTheDocument();
    expect(card('checkout').queryByRole('button', { name: /Restart|Roll back/ })).toBeNull();
    expect(card('shop').getByText('Ingress, in shop')).toBeInTheDocument();
    expect(card('shop').queryByRole('button', { name: /Restart|Roll back/ })).toBeNull();
    expect(card('shop-tls').getByText('Certificate, in shop')).toBeInTheDocument();
    expect(card('api').getByText('Ingress, in shop')).toBeInTheDocument();
    for (const name of ['shop-tls', 'api']) expect(card(name).queryByRole('button', { name: /Restart|Roll back/ })).toBeNull();
    expect(card('web-1').getByText('in shop, 4 restarts')).toBeInTheDocument();
    expect(card('migrate').getByText('no such table')).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /Metrics and logs/ })).toHaveLength(1);
  });

  it('lists only pods as pods', () => {
    show({ issues: [JOB, VOLUME, SERVICE, INGRESS, POD] }, 'all');
    expect(within(screen.getByRole('table', { name: 'Pods' })).getAllByRole('row').slice(1).map((r) => r.cells[0].textContent)).toEqual(['web-1']);
  });

  it('says what the agent can’t check, also when nothing fails', () => {
    show({ not_checked: ['How full volumes are, on 1 of 1 node: the agent isn’t allowed to read it.'] });
    expect(screen.getByText('Nothing is failing')).toBeInTheDocument();
    expect(screen.getByText('Not checked in this cluster').closest('div')).toHaveTextContent('How full volumes are, on 1 of 1 node');
  });

  it('says nothing about checks for a silent cluster, or when everything is checked', () => {
    const { unmount } = show({ not_checked: ['x'], issues: [{ pod_name: 'outbound-daemon', namespace: 'zelqora-agent', status: 'Offline' }] });
    expect(screen.queryByText('Not checked in this cluster')).toBeNull();
    unmount();
    show({ issues: [JOB], not_checked: [] });
    expect(screen.queryByText('Not checked in this cluster')).toBeNull();
  });
});

it('the list of what fails names jobs and volumes, without a node or restarts', async () => {
  const row = (issue, state) => ({ ...issue, cluster_id: 'east', cluster_name: 'east', state, node_name: null });
  apiFetch.mockImplementation(async () => new Response(JSON.stringify({ total: 3, counts: { critical: 1, warning: 2, offline: 0 }, items: [row(JOB, 'warning'), row(VOLUME, 'warning'), row(POD, 'critical')] })));
  render(<PodsPage clusters={[{ cluster_id: 'east', name: 'east', problematic_pods_count: 3 }]} searchQuery="" setSearchQuery={vi.fn()} setSelectedCluster={vi.fn()} />);
  expect(await screen.findByRole('heading', { name: 'What is failing' })).toBeInTheDocument();
  await screen.findByText('migrate');
  fireEvent.click(screen.getByRole('button', { name: 'Show all details' }));
  const cells = (name) => [...screen.getByText(name).closest('tr').cells].map((c) => c.textContent);
  expect(cells('migrate')).toEqual(['migrateJob', 'WarningJob failedError (exit code 1)', 'east', 'shop', '', '', ' kubectl describe']);
  expect(cells('data-db-0').slice(0, 2)).toEqual(['data-db-0Volume', 'WarningVolume almost full93% full']);
  expect(cells('web-1').slice(3, 6)).toEqual(['shop', 'Not known', '4']);
});

it('the 3D view draws only pods, and its list has the rest', () => {
  const contents = clusterContents({
    overall_status: 'Warning', last_checked_at: '2026-12-28 12:00:00 UTC', nodes: [], issues: [JOB, VOLUME, SERVICE, INGRESS, POD],
    namespaces: [{ namespace: 'shop', pod_count: 2 }], deployments: [],
  });
  expect(contents.failing.map((p) => p.name)).toEqual(['web-1']);
  expect(contents.namespaces).toMatchObject([{ name: 'shop', pods: 2, failing: 1 }]);
  const { rerender } = render(<ContentsList contents={contents} />);
  const others = within(screen.getByRole('heading', { name: 'Jobs, volumes, Services, routes and certificates with a problem (4)' }).closest('section'));
  expect(others.getAllByRole('row').slice(1).map((r) => r.textContent)).toEqual(['migrateJobJobFailedshop', 'data-db-0VolumeVolumeAlmostFullshop', 'checkoutServiceServiceWithoutPodsshop', 'shopIngressIngressWithoutServiceshop']);
  rerender(<ContentsList contents={{ ...contents, others: [] }} />);
  expect(screen.queryByText(/with a problem/)).toBeNull();
});

describe('its incident', () => {
  const incident = (issue, over) => ({
    id: 'i', cluster_id: 'c', cluster_name: 'prod', issue_type: 'VolumeAlmostFull', namespace: 'shop', pod_name: 'data-db-0', severity: 'WARNING', message: 'It is 93% full.',
    status: 'ACTIVE', assigned_to: 'unassigned', created_at: new Date().toISOString(), resolved_at: null, timeline: [], changes_before: [], fixes: [],
    pod_report: { reported_at: new Date().toISOString(), is_demo: false, out_of_date: false, issue }, postmortem_markdown: '', ...over,
  });
  const show = (inc) => render(<IncidentStory incident={inc} canAct onChanged={vi.fn()} />);

  it('says why a Service leads nowhere, in words', () => {
    show(incident(SERVICE, { issue_type: 'ServiceWithoutPods', pod_name: 'checkout', message: 'No pod has the labels it looks for: app=chekout.' }));
    expect(screen.getByText(/Now: service leads to no ready pod, no pod has its labels\./)).toBeInTheDocument();
    expect(screen.queryByText(/restart/)).toBeNull();
  });

  it('says where an Ingress leads, in words', () => {
    show(incident(INGRESS, { issue_type: 'IngressWithoutService', pod_name: 'shop', message: 'shop.example.com/ leads to Service chekout, which doesn\'t exist.' }));
    expect(screen.getByText(/Now: ingress points to a missing Service or port, its Service doesn't exist\./)).toBeInTheDocument();
    expect(screen.queryByText(/restart/)).toBeNull();
  });

  it('says when a certificate expires, in words', () => {
    show(incident(SHOWN, { issue_type: 'IngressCertificateExpires', pod_name: 'api', message: 'api.example.com shows a certificate that expires on 12 January 2027, 10:00 UTC.' }));
    expect(screen.getByText(/Now: certificate needs replacing, expires on 12 January 2027, 10:00 UTC\./)).toBeInTheDocument();
    expect(screen.queryByText(/restart/)).toBeNull();
  });

  it('says how full it is, not how often it restarted', () => {
    show(incident(VOLUME));
    expect(screen.getByText(/Now: volume almost full, 93% full\./)).toBeInTheDocument();
    expect(screen.queryByText(/restart/)).toBeNull();
  });

  it('doesn’t speak of a pod when the report no longer has it, or none arrives', () => {
    const { unmount } = show(incident(null));
    expect(screen.getByText(/no longer lists this problem/)).toBeInTheDocument();
    unmount();
    show(incident(null, { pod_report: { reported_at: new Date().toISOString(), is_demo: false, out_of_date: true, issue: null } }));
    expect(screen.getByText(/can’t tell whether this is still so/)).toBeInTheDocument();
  });
});
