// The agent's Helm chart, published to GHCR as a signed OCI chart for every ZELQORA release.
// A self-hosted build that publishes the chart elsewhere sets VITE_AGENT_CHART_REF.
export const AGENT_CHART_REF: string =
  (import.meta.env && import.meta.env.VITE_AGENT_CHART_REF) ||
  'oci://ghcr.io/a1exxx779/saas-future-project/charts/zelqora-agent';

export const AGENT_RELEASE_NAME = 'zelqora-agent';
export const AGENT_NAMESPACE = 'zelqora-system';
// The Secret the install commands create from a hidden prompt; the chart reads the token from it.
export const AGENT_TOKEN_SECRET = 'zelqora-agent-token';
// The Secret for a proxy's address when it holds a password; the chart reads it from there.
export const AGENT_PROXY_SECRET = 'zelqora-agent-proxy';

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

// Words a POSIX shell passes through unchanged, as Python's shlex.quote leaves them bare.
const SHELL_SAFE = /^[A-Za-z0-9_@%+=:,./-]+$/;

/**
 * One shell word for any value (POSIX shells): bare when nothing in it is special, otherwise in single quotes,
 * where nothing expands ($, backticks, ! and \ stay literal). A ' inside is written as '\''.
 */
export function shellQuote(value: string): string {
  const s = String(value ?? '');
  if (SHELL_SAFE.test(s)) return s;
  return `'${s.replace(/'/g, `'\\''`)}'`;
}

/**
 * A value for Helm's --set-string: a comma would start the next key and a leading { a list, so commas, braces and
 * backslashes are escaped with a backslash, which Helm removes.
 */
export function helmSetValue(value: string): string {
  return String(value ?? '').replace(/[\\,{}]/g, (c) => `\\${c}`);
}

/** One --set-string flag, quoted for the shell. --set-string keeps the value a string ("123", "true", "null"). */
function helmSetString(key: string, value: string): string {
  return `--set-string ${shellQuote(`${key}=${helmSetValue(value)}`)}`;
}

// zq_live_ and 32 characters, as the server makes them (backend/app/api/cluster_routes.py).
const AGENT_TOKEN_LENGTH = 40;

interface HiddenAnswer {
  ask: string;
  variable: string;
  /** What `case` looks at, and the pattern it must fit. */
  subject: string;
  pattern: string;
  before: string;
  onAnswer: string[];
  otherwise: string;
}

/**
 * Asks for a secret without showing it, so it stays out of the screen, history and process list, and runs `onAnswer`
 * only with something that looks like one.
 *
 * All of it is in braces: the shell then reads every line before it runs the first. Without them, a terminal that
 * passes on a paste line by line gives the line after the question as the answer.
 */
function withHiddenAnswer({ ask, variable, subject, pattern, before, onAnswer, otherwise }: HiddenAnswer): string {
  return [
    '{',
    before,
    `printf '${ask}: '; stty -echo; read -r ${variable}; stty echo; echo`,
    `case "${subject}" in`,
    `${pattern})`,
    ...onAnswer,
    ';;',
    `*) echo '${otherwise}' ;;`,
    'esac',
    '}',
  ].join('\n');
}

function withAgentToken(variable: string, { before, onToken, otherwise }: { before: string; onToken: string[]; otherwise: string }): string {
  return withHiddenAnswer({
    ask: 'Agent token',
    variable,
    subject: `\${#${variable}} $${variable}`,
    pattern: `"${AGENT_TOKEN_LENGTH} zq_live_"*`,
    before,
    onAnswer: onToken,
    otherwise: `That is not an agent token (zq_live_ and 32 more characters): ${otherwise}. Copy it again and paste these lines again.`,
  });
}

const KUBECTL = `kubectl -n ${AGENT_NAMESPACE}`;
/** Whether an agent installed with Helm runs, and what it says. */
export const AGENT_PODS_COMMAND = `${KUBECTL} get pods`;
export const AGENT_LOG_COMMAND = `${KUBECTL} logs deployment/${AGENT_RELEASE_NAME} --tail=20`;
const MAKE_NAMESPACE = `kubectl get namespace ${AGENT_NAMESPACE} >/dev/null 2>&1 || kubectl create namespace ${AGENT_NAMESPACE}`;

/** Stores a shell variable as a Secret, over an earlier one, and restarts an agent that is already installed. */
const storeSecret = (secret: string, key: string, variable: string): string[] => [
  `${KUBECTL} delete secret ${secret} --ignore-not-found`,
  `printf '%s' "$${variable}" | ${KUBECTL} create secret generic ${secret} --from-file=${key}=/dev/stdin`,
  `unset ${variable}`,
  `${KUBECTL} get deployment ${AGENT_RELEASE_NAME} >/dev/null 2>&1 && ${KUBECTL} rollout restart deployment/${AGENT_RELEASE_NAME}`,
];

/**
 * Creates the agent's namespace and its token Secret, the token typed at a hidden prompt (POSIX shells).
 * The token never appears in a command line, so it isn't kept in shell history, the process list or Helm's release.
 * An earlier token is replaced, and an agent that is already installed restarts with the new one.
 * `next` is what to run once the token is stored.
 */
export function tokenSecretCommand(next: string[] = []): string {
  return withAgentToken('ZQ_TOKEN', {
    before: MAKE_NAMESPACE,
    onToken: [...storeSecret(AGENT_TOKEN_SECRET, 'cluster-token', 'ZQ_TOKEN'), ...next],
    otherwise: 'nothing was stored',
  });
}

/** Creates the Secret with the address of a proxy that needs a password, typed at a hidden prompt like the token. */
export function proxySecretCommand(): string {
  return withHiddenAnswer({
    ask: 'Proxy address with user name and password',
    variable: 'ZQ_PROXY',
    subject: '$ZQ_PROXY',
    pattern: 'http://?*:?*@?*',
    before: MAKE_NAMESPACE,
    onAnswer: storeSecret(AGENT_PROXY_SECRET, 'proxy-url', 'ZQ_PROXY'),
    otherwise: 'That is not like http://user:password@proxy.example.com:3128, so nothing was stored. Paste these lines again.',
  });
}

const PROXY_ADDRESS = /^http:\/\/[\][A-Za-z0-9_.:-]+\/?$/; // as the chart checks it (templates/_helpers.tpl)
const PROXY_LOGIN = /^http:\/\/[^\s/@:]+:[^\s/@]+@/;

/**
 * Whether a proxy's address holds a user name and password. It then belongs in a Secret (proxySecretCommand): in the Helm
 * command, anybody who can read the agent's Deployment would see them, and the chart refuses it.
 */
export function proxyHasLogin(address: string): boolean {
  return address.includes('@');
}

/** What is wrong with a proxy's address, or empty. */
export function proxyProblem(address: string): string {
  if (!address || PROXY_ADDRESS.test(address.replace(PROXY_LOGIN, 'http://'))) return '';
  if (proxyHasLogin(address)) {
    return 'Write it like http://user:password@proxy.example.com:3128, with special characters as in any web address (%40 for @).';
  }
  return 'The address starts with http:// and has nothing after the port, for example http://proxy.example.com:3128.';
}

export interface HelmInstallOptions {
  saasUrl: string;
  clusterName: string;
  clusterId?: string;
  profile?: AgentProfile;
  /** Required with remediation-namespaced: the namespaces the agent may fix in. */
  namespaces?: string[];
  version?: string | null;
  /** The server's Ed25519 public key: the agent then runs only fixes signed with it. */
  actionSigningPublicKey?: string | null;
  /** The proxy through which the cluster reaches ZELQORA, if it needs one (without a password: see proxySecretCommand). */
  proxyUrl?: string;
  /** Instead of proxyUrl: the Secret with the proxy's address. */
  proxySecret?: string;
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
  actionSigningPublicKey = null,
  proxyUrl = '',
  proxySecret = '',
  multiline = false,
}: HelmInstallOptions): string {
  const parts = [
    `helm upgrade --install ${AGENT_RELEASE_NAME} ${AGENT_CHART_REF}`,
    ...(version ? [`--version ${version}`] : []),
    `--namespace ${AGENT_NAMESPACE}`,
    helmSetString('saasUrl', saasUrl),
    `--set clusterTokenSecretName=${AGENT_TOKEN_SECRET}`,
    ...(clusterId ? [helmSetString('clusterId', clusterId)] : []),
    helmSetString('clusterName', clusterName),
    `--set rbac.profile=${profile}`,
    ...(profile === 'remediation-namespaced' ? [`--set 'rbac.remediationNamespaces={${namespaces.join(',')}}'`] : []),
    ...(actionSigningPublicKey ? [helmSetString('actionSigningPublicKey', actionSigningPublicKey)] : []),
    ...(proxyUrl ? [helmSetString('proxyUrl', proxyUrl)] : []),
    ...(proxySecret ? [`--set proxyUrlSecretName=${proxySecret}`] : []),
  ];
  return multiline ? parts.join(' \\\n  ') : parts.join(' ');
}

export interface StandaloneAgentOptions {
  saasUrl: string;
  clusterName: string;
  clusterId?: string;
  interval?: number;
  /** The server's Ed25519 public key: the agent then runs only fixes signed with it. */
  actionSigningPublicKey?: string | null;
}

/** The agent.py command line (without the token, which it reads from CLUSTER_TOKEN). */
export function agentRunCommand({ saasUrl, clusterName, clusterId, interval = 15 }: Partial<StandaloneAgentOptions>): string {
  return [
    'python3 agent.py',
    ...(saasUrl ? [`--url ${shellQuote(saasUrl)}`] : []),
    `--cluster ${shellQuote(clusterName || '')}`,
    ...(clusterId ? [`--cluster-id ${shellQuote(clusterId)}`] : []),
    `--interval ${Math.trunc(Number(interval)) || 15}`,
  ].join(' ');
}

/** Downloads agent.py from the server. */
export function agentDownloadCommand(saasUrl: string): string {
  return `curl -fsSL ${shellQuote(`${saasUrl}/agent.py`)} -o agent.py`;
}

/** Runs agent.py outside the cluster with the local kubeconfig; the token is read at a hidden prompt into CLUSTER_TOKEN. */
export function standaloneAgentCommand({
  saasUrl,
  clusterName,
  clusterId,
  interval = 15,
  actionSigningPublicKey = null,
}: StandaloneAgentOptions): string {
  return withAgentToken('CLUSTER_TOKEN', {
    before: agentDownloadCommand(saasUrl),
    onToken: [
      'export CLUSTER_TOKEN',
      ...(actionSigningPublicKey ? [`export ACTION_SIGNING_PUBLIC_KEYS=${shellQuote(actionSigningPublicKey)}`] : []),
      agentRunCommand({ saasUrl, clusterName, clusterId, interval }),
    ],
    otherwise: 'the agent was not started',
  });
}
