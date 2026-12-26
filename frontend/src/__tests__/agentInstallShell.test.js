import { spawnSync } from 'node:child_process';
import { describe, it, expect } from 'vitest';
import { helmInstallCommand, standaloneAgentCommand, tokenSecretCommand } from '../utils/agentInstall';

// The commands run in a real shell that gets them line by line, as a terminal without bracketed paste does: what
// `read` takes is the next line of the paste. kubectl, helm, curl and python3 are functions that print their arguments.
describe.skipIf(spawnSync('sh', ['-c', 'exit 0']).status !== 0)('the pasted commands in a shell', () => {
  const TOKEN = `zq_live_${'aB3_-xyz'.repeat(4)}`;
  const FAKES = [
    'stty() { :; }',
    'curl() { echo "RAN curl $*"; }',
    'helm() { echo "RAN helm $*"; }',
    'python3() { echo "RAN python3 $* with $CLUSTER_TOKEN and $ACTION_SIGNING_PUBLIC_KEYS"; }',
    'kubectl() { case "$*" in *"create secret"*) echo "RAN kubectl $* from $(cat)";; *) echo "RAN kubectl $*";; esac; }',
  ].join('\n');
  const paste = (command, answer) => {
    const { stdout, stderr, status } = spawnSync('sh', [], { input: `${FAKES}\n${command}\n${answer}\n`, encoding: 'utf8' });
    return { ran: stdout.split('\n').filter((l) => l.startsWith('RAN ')), stdout, stderr, status };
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
});
