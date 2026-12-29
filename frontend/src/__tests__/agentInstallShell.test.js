import { spawnSync } from 'node:child_process';
import process from 'node:process';
import { describe, it, expect } from 'vitest';
import { helmInstallCommand, proxySecretCommand, standaloneAgentCommand, tokenSecretCommand } from '../utils/agentInstall';

// Two ways to run the commands. Pasted: bash takes them from its input a line at a time, as from a terminal without
// bracketed paste, so what `read` takes is the next line. Typed: the system's sh (dash on Debian and Ubuntu) has them
// already and only the answer is its input; dash reads ahead in a pipe, unlike in a terminal, so it can't be pasted to.
// On Windows both are Git's sh, which is bash: `bash` there can be another system's (WSL).
const PASTE_SHELL = process.platform === 'win32' ? 'sh' : 'bash';
const WAYS = [
  ['pasted', (script, answer) => [PASTE_SHELL, [], `${script}\n${answer}\n`]],
  ['typed', (script, answer) => ['sh', ['-c', script], `${answer}\n`]],
];
const hasShells = [PASTE_SHELL, 'sh'].every((shell) => spawnSync(shell, ['-c', 'exit 0']).status === 0);

// kubectl, helm, curl and python3 are functions that print their arguments.
describe.skipIf(!hasShells).each(WAYS)('the install commands in a shell, %s', (_way, shellCall) => {
  const TOKEN = `zq_live_${'aB3_-xyz'.repeat(4)}`;
  const FAKES = [
    'stty() { :; }',
    'curl() { echo "RAN curl $*"; }',
    'helm() { echo "RAN helm $*"; }',
    'python3() { echo "RAN python3 $* with $CLUSTER_TOKEN and $ACTION_SIGNING_PUBLIC_KEYS"; }',
    'kubectl() { case "$*" in *"create secret"*) echo "RAN kubectl $* from $(cat)";; *) echo "RAN kubectl $*";; esac; }',
  ].join('\n');
  const paste = (command, answer) => {
    const [shell, args, input] = shellCall(`${FAKES}\n${command}`, answer);
    const { stdout, stderr } = spawnSync(shell, args, { input, encoding: 'utf8' });
    return { ran: stdout.split('\n').filter((l) => l.startsWith('RAN ')), stdout, stderr };
  };
  const agent = standaloneAgentCommand({ saasUrl: 'https://z.example.com', clusterName: "it's prod", clusterId: 'c-1', actionSigningPublicKey: 'key=' });

  it('starts the agent with the token that is typed, not with the next line', () => {
    const { ran, stderr } = paste(agent, TOKEN);
    expect(stderr).toBe('');
    expect(ran).toEqual([
      'RAN curl -fsSL https://z.example.com/agent.py -o agent.py',
      `RAN python3 agent.py --url https://z.example.com --cluster it's prod --cluster-id c-1 --interval 15 with ${TOKEN} and key=`,
    ]);
  });

  it.each(['', 'zq_live_jubA...', `${TOKEN}x`, 'export ACTION_SIGNING_PUBLIC_KEYS=key', `x${TOKEN.slice(1)}`])('does nothing with "%s"', (answer) => {
    const started = paste(agent, answer);
    expect(started.ran).toHaveLength(1); // the download
    expect(started.stdout).toContain('the agent was not started');
    const stored = paste(tokenSecretCommand([helmInstallCommand({ saasUrl: 'u', clusterName: 'c' })]), answer);
    expect(stored.ran.filter((l) => /secret|helm|restart/.test(l))).toEqual([]);
    expect(stored.stdout).toContain('nothing was stored');
  });

  it('stores the token over an earlier one, restarts an installed agent, then runs what comes next', () => {
    const { ran, stderr, stdout } = paste(tokenSecretCommand([helmInstallCommand({ saasUrl: 'u', clusterName: 'c', multiline: true })]), TOKEN);
    expect(stderr).toBe('');
    expect(stdout.split(TOKEN)).toHaveLength(2); // only what kubectl read
    expect(ran.map((l) => l.replace(/^RAN (kubectl -n zelqora-system )?/, '').slice(0, 45))).toEqual([
      'delete secret zelqora-agent-token --ignore-not-found'.slice(0, 45),
      'create secret generic zelqora-agent-token --f',
      'rollout restart deployment/zelqora-agent',
      'helm upgrade --install zelqora-agent oci://gh',
    ]);
    expect(ran[1]).toContain(`from ${TOKEN}`);
  });

  it('stores a proxy address with a password unchanged, and shows it nowhere else', () => {
    const address = 'http://agent:p%40$s`x"y\\z@proxy.example.com:3128';
    const { ran, stderr, stdout } = paste(proxySecretCommand(), address);
    expect(stderr).toBe('');
    expect(stdout.split(address)).toHaveLength(2); // only what kubectl read
    expect(ran).toEqual([
      'RAN kubectl -n zelqora-system delete secret zelqora-agent-proxy --ignore-not-found',
      `RAN kubectl -n zelqora-system create secret generic zelqora-agent-proxy --from-file=proxy-url=/dev/stdin from ${address}`,
      'RAN kubectl -n zelqora-system rollout restart deployment/zelqora-agent',
    ]);
  });

  it.each(['', 'http://proxy.example.com:3128', 'proxy.example.com', 'https://agent:p@proxy.example.com'])('stores no proxy address with "%s"', (answer) => {
    const { ran, stdout } = paste(proxySecretCommand(), answer);
    expect(ran.filter((l) => /secret|restart/.test(l))).toEqual([]);
    expect(stdout).toContain('nothing was stored');
  });
});
