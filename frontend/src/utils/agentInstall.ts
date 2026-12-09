// The agent's Helm chart, published to GHCR as a signed OCI chart for every ZELQORA release.
// A self-hosted build that publishes the chart elsewhere sets VITE_AGENT_CHART_REF.
export const AGENT_CHART_REF: string =
  (import.meta.env && import.meta.env.VITE_AGENT_CHART_REF) ||
  'oci://ghcr.io/a1exxx779/saas-future-project/charts/zelqora-agent';

export const AGENT_RELEASE_NAME = 'zelqora-agent';
export const AGENT_NAMESPACE = 'zelqora-system';

const RELEASE_VERSION = /^\d+\.\d+\.\d+$/;

/** The chart version to pin: the server's own release, or null for a development build (installs the newest chart). */
export function agentChartVersion(serverVersion: string | null | undefined): string | null {
  const v = String(serverVersion || '').trim().replace(/^v/, '');
  return RELEASE_VERSION.test(v) ? v : null;
}

export interface HelmInstallOptions {
  saasUrl: string;
  token: string;
  clusterName: string;
  clusterId?: string;
  profile?: 'readonly' | 'remediation';
  version?: string | null;
  /** One flag per line, joined with " \\" continuations, for display in docs. */
  multiline?: boolean;
}

export function helmInstallCommand({
  saasUrl,
  token,
  clusterName,
  clusterId,
  profile = 'readonly',
  version = null,
  multiline = false,
}: HelmInstallOptions): string {
  const parts = [
    `helm upgrade --install ${AGENT_RELEASE_NAME} ${AGENT_CHART_REF}`,
    ...(version ? [`--version ${version}`] : []),
    `--namespace ${AGENT_NAMESPACE} --create-namespace`,
    `--set saasUrl="${saasUrl}"`,
    `--set clusterToken="${token}"`,
    ...(clusterId ? [`--set clusterId="${clusterId}"`] : []),
    `--set clusterName="${clusterName}"`,
    `--set rbac.profile=${profile}`,
  ];
  return multiline ? parts.join(' \\\n  ') : parts.join(' ');
}
