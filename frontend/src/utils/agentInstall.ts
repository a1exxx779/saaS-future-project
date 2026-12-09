// The agent's Helm chart, published to GHCR as a signed OCI chart for every ZELQORA release.
// A self-hosted build that publishes the chart elsewhere sets VITE_AGENT_CHART_REF.
export const AGENT_CHART_REF: string =
  (import.meta.env && import.meta.env.VITE_AGENT_CHART_REF) ||
  'oci://ghcr.io/a1exxx779/saas-future-project/charts/zelqora-agent';

export const AGENT_RELEASE_NAME = 'zelqora-agent';
export const AGENT_NAMESPACE = 'zelqora-system';
// The Secret the install commands create from a hidden prompt; the chart reads the token from it.
export const AGENT_TOKEN_SECRET = 'zelqora-agent-token';

/**
 * What the agent may change (the chart's rbac.profile). It reads every namespace in all three.
 * readonly: changes nothing. remediation: fixes in every namespace. remediation-namespaced: fixes only in the
 * listed namespaces.
 */
export type AgentProfile = 'readonly' | 'remediation' | 'remediation-namespaced';

const RELEASE_VERSION = /^\d+\.\d+\.\d+$/;
const NAMESPACE_NAME = /^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$/;

/** The chart version to pin: the server's own release, or null for a development build (installs the newest chart). */
export function agentChartVersion(serverVersion: string | null | undefined): string | null {
  const v = String(serverVersion || '').trim().replace(/^v/, '');
  return RELEASE_VERSION.test(v) ? v : null;
}

/** Namespaces typed by the user (comma or space separated), split into valid names (deduplicated) and the rest. */
export function parseNamespaces(text: string): { namespaces: string[]; invalid: string[] } {
  const names = String(text || '').split(/[\s,]+/).filter(Boolean);
  const namespaces = [...new Set(names.filter((n) => NAMESPACE_NAME.test(n)))];
  const invalid = names.filter((n) => !NAMESPACE_NAME.test(n));
  return { namespaces, invalid };
}

/** Reads a value into a shell variable without echoing it, so it stays out of the screen, history and process list. */
function hiddenPrompt(variable: string): string {
  return `printf 'Agent token: '; stty -echo; read -r ${variable}; stty echo; echo`;
}

/**
 * Creates the agent's namespace and its token Secret, the token typed at a hidden prompt (POSIX shells).
 * The token never appears in a command line, so it isn't kept in shell history, the process list or Helm's release.
 */
export function tokenSecretCommand(): string {
  return [
    `kubectl get namespace ${AGENT_NAMESPACE} >/dev/null 2>&1 || kubectl create namespace ${AGENT_NAMESPACE}`,
    hiddenPrompt('ZQ_TOKEN'),
    `printf '%s' "$ZQ_TOKEN" | kubectl -n ${AGENT_NAMESPACE} create secret generic ${AGENT_TOKEN_SECRET} --from-file=cluster-token=/dev/stdin`,
    'unset ZQ_TOKEN',
  ].join('\n');
}

export interface HelmInstallOptions {
  saasUrl: string;
  clusterName: string;
  clusterId?: string;
  profile?: AgentProfile;
  /** Required with remediation-namespaced: the namespaces the agent may fix in. */
  namespaces?: string[];
  version?: string | null;
  /** One flag per line, joined with " \\" continuations, for display in docs. */
  multiline?: boolean;
}

/** Installs or upgrades the agent; the token comes from the Secret made by tokenSecretCommand(). */
export function helmInstallCommand({
  saasUrl,
  clusterName,
  clusterId,
  profile = 'readonly',
  namespaces = [],
  version = null,
  multiline = false,
}: HelmInstallOptions): string {
  const parts = [
    `helm upgrade --install ${AGENT_RELEASE_NAME} ${AGENT_CHART_REF}`,
    ...(version ? [`--version ${version}`] : []),
    `--namespace ${AGENT_NAMESPACE}`,
    `--set saasUrl="${saasUrl}"`,
    `--set clusterTokenSecretName=${AGENT_TOKEN_SECRET}`,
    ...(clusterId ? [`--set clusterId="${clusterId}"`] : []),
    `--set clusterName="${clusterName}"`,
    `--set rbac.profile=${profile}`,
    ...(profile === 'remediation-namespaced' ? [`--set 'rbac.remediationNamespaces={${namespaces.join(',')}}'`] : []),
  ];
  return multiline ? parts.join(' \\\n  ') : parts.join(' ');
}

export interface StandaloneAgentOptions {
  saasUrl: string;
  clusterName: string;
  clusterId?: string;
  interval?: number;
}

/** Runs agent.py outside the cluster with the local kubeconfig; the token is read at a hidden prompt into CLUSTER_TOKEN. */
export function standaloneAgentCommand({ saasUrl, clusterName, clusterId, interval = 15 }: StandaloneAgentOptions): string {
  const run = [
    `python3 agent.py --url "${saasUrl}"`,
    `--cluster "${clusterName}"`,
    ...(clusterId ? [`--cluster-id "${clusterId}"`] : []),
    `--interval ${interval}`,
  ].join(' ');
  return [`curl -fsSL ${saasUrl}/agent.py -o agent.py`, `${hiddenPrompt('CLUSTER_TOKEN')}; export CLUSTER_TOKEN`, run].join('\n');
}
