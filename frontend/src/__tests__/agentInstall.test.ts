import { describe, it, expect } from 'vitest';
import {
  AGENT_CHART_REF,
  AGENT_PROXY_SECRET,
  agentChartVersion,
  agentRunCommand,
  helmInstallCommand,
  helmSetValue,
  parseNamespaces,
  proxyHasLogin,
  proxyProblem,
  shellQuote,
  standaloneAgentCommand,
  tokenSecretCommand,
} from '../utils/agentInstall';

describe('agent install command (v4 item 8)', () => {
  it('installs the published OCI chart under the zelqora-agent name', () => {
    expect(AGENT_CHART_REF).toBe('oci://ghcr.io/a1exxx779/saas-future-project/charts/zelqora-agent');
    const cmd = helmInstallCommand({ saasUrl: 'https://z.example.com', clusterName: 'prod', clusterId: 'c-1' });
    expect(cmd.startsWith(`helm upgrade --install zelqora-agent ${AGENT_CHART_REF} `)).toBe(true);
    expect(cmd).toContain('--namespace zelqora-system');
    expect(cmd).toContain('--set-string clusterId=c-1');
    expect(cmd).toContain('--set-string clusterName=prod');
    expect(cmd).toContain('--set-string saasUrl=https://z.example.com');
    expect(cmd).not.toContain('./charts/');
    expect(cmd).not.toContain('k8s-pulse');
  });

  it('installs read-only unless another profile is chosen', () => {
    expect(helmInstallCommand({ saasUrl: 'u', clusterName: 'c' })).toContain('--set rbac.profile=readonly');
    expect(helmInstallCommand({ saasUrl: 'u', clusterName: 'c', profile: 'remediation' })).toContain('--set rbac.profile=remediation');
    const scoped = helmInstallCommand({ saasUrl: 'u', clusterName: 'c', profile: 'remediation-namespaced', namespaces: ['payments', 'web'] });
    expect(scoped).toContain('--set rbac.profile=remediation-namespaced');
    expect(scoped).toContain("--set 'rbac.remediationNamespaces={payments,web}'");
    expect(helmInstallCommand({ saasUrl: 'u', clusterName: 'c', namespaces: ['web'] })).not.toContain('remediationNamespaces');
  });

  it('never puts the token on a command line', () => {
    const helm = helmInstallCommand({ saasUrl: 'u', clusterName: 'c' });
    expect(helm).toContain('--set clusterTokenSecretName=zelqora-agent-token');
    expect(helm).not.toContain('clusterToken=');
    const secret = tokenSecretCommand();
    expect(secret).toContain('stty -echo; read -r ZQ_TOKEN; stty echo');
    expect(secret).toContain(
      `printf '%s' "$ZQ_TOKEN" | kubectl -n zelqora-system create secret generic zelqora-agent-token --from-file=cluster-token=/dev/stdin`,
    );
    expect(secret).toContain('\nunset ZQ_TOKEN\n');
    const cli = standaloneAgentCommand({ saasUrl: 'https://z.example.com', clusterName: 'prod', clusterId: 'c-1' });
    expect(cli).toContain('read -r CLUSTER_TOKEN; stty echo; echo\n');
    expect(cli).toContain('\nexport CLUSTER_TOKEN\n');
    expect(cli).toContain('python3 agent.py --url https://z.example.com --cluster prod --cluster-id c-1 --interval 15');
    expect(cli).not.toContain('--token');
  });

  it('reads namespaces the user typed, keeping invalid names apart', () => {
    expect(parseNamespaces(' payments, web  web\nops ')).toEqual({ namespaces: ['payments', 'web', 'ops'], invalid: [] });
    expect(parseNamespaces('Payments, ok, -bad, a_b')).toEqual({ namespaces: ['ok'], invalid: ['Payments', '-bad', 'a_b'] });
    expect(parseNamespaces('')).toEqual({ namespaces: [], invalid: [] });
    expect(parseNamespaces('a'.repeat(64)).invalid).toHaveLength(1);
  });

  it('pins the chart to the server release, and only to a release', () => {
    expect(agentChartVersion('1.14.1')).toBe('1.14.1');
    expect(agentChartVersion('v2.0.0')).toBe('2.0.0');
    expect(agentChartVersion('1.14.1-dev.3+gabc1234')).toBeNull();
    expect(agentChartVersion('0.0.0-dev+abc1234')).toBeNull();
    expect(agentChartVersion(null)).toBeNull();
    expect(helmInstallCommand({ saasUrl: 'u', clusterName: 'c', version: '1.14.1' })).toContain(' --version 1.14.1 ');
    expect(helmInstallCommand({ saasUrl: 'u', clusterName: 'c', version: null })).not.toContain('--version');
  });

  // v4 item 26, part F: a cluster name is typed by the user and goes into a command they paste into a shell.
  it('quotes values for the shell so nothing in them expands or splits', () => {
    expect(shellQuote('prod-eu.1')).toBe('prod-eu.1');
    expect(shellQuote('')).toBe("''");
    expect(shellQuote('my cluster')).toBe("'my cluster'");
    expect(shellQuote('$(rm -rf ~)')).toBe("'$(rm -rf ~)'");
    expect(shellQuote('a`id`b')).toBe("'a`id`b'");
    expect(shellQuote("it's")).toBe("'it'\\''s'");
    expect(shellQuote('$HOME')).toBe("'$HOME'");
  });

  it('escapes what Helm --set-string would treat as syntax', () => {
    expect(helmSetValue('prod')).toBe('prod');
    expect(helmSetValue('eu,prod')).toBe('eu\\,prod');
    expect(helmSetValue('{a}')).toBe('\\{a\\}');
    expect(helmSetValue('a\\b')).toBe('a\\\\b');
  });

  it('builds commands that survive a comma, $ or quote in the cluster name', () => {
    const name = "eu,prod $(id) it's";
    const helm = helmInstallCommand({ saasUrl: 'https://z.example.com', clusterName: name, clusterId: 'c-1' });
    // One shell word, in single quotes; the comma escaped for Helm so it can't start a second key.
    expect(helm).toContain("--set-string 'clusterName=eu\\,prod $(id) it'\\''s'");
    expect(helm).not.toContain('"');
    const cli = standaloneAgentCommand({ saasUrl: 'https://z.example.com', clusterName: name });
    expect(cli).toContain("--cluster 'eu,prod $(id) it'\\''s'");
    expect(agentRunCommand({ clusterName: 'a b', interval: 10 })).toBe("python3 agent.py --cluster 'a b' --interval 10");
    expect(helmInstallCommand({ saasUrl: 'u', clusterName: '123' })).toContain('--set-string clusterName=123');
  });

  it('puts one flag per line for docs', () => {
    const cmd = helmInstallCommand({ saasUrl: 'u', clusterName: 'c', multiline: true });
    const lines = cmd.split('\n');
    expect(lines[0]).toBe(`helm upgrade --install zelqora-agent ${AGENT_CHART_REF} \\`);
    expect(lines.slice(1).every((l) => l.startsWith('  --'))).toBe(true);
    expect(lines[lines.length - 1]).toBe('  --set rbac.profile=readonly');
  });

  it('passes the server signing key so the agent runs only signed fixes (#48 Ed25519)', () => {
    const key = 'yXERNduOkmngEEZCRTqRZe5k4AD5QKTlMW6eFRiYtqg=';
    const helm = helmInstallCommand({ saasUrl: 'https://z.example.com', clusterName: 'prod', actionSigningPublicKey: key });
    expect(helm).toContain(`--set-string actionSigningPublicKey=${key}`);
    const cli = standaloneAgentCommand({ saasUrl: 'https://z.example.com', clusterName: 'prod', actionSigningPublicKey: key });
    const lines = cli.split('\n');
    expect(lines).toContain(`export ACTION_SIGNING_PUBLIC_KEYS=${key}`);
    expect(lines.indexOf(`export ACTION_SIGNING_PUBLIC_KEYS=${key}`)).toBeLessThan(lines.length - 1);
    // Without a key from the server the commands are unchanged.
    expect(helmInstallCommand({ saasUrl: 'https://z.example.com', clusterName: 'prod' })).not.toContain('actionSigningPublicKey');
    expect(standaloneAgentCommand({ saasUrl: 'https://z.example.com', clusterName: 'prod' })).not.toContain('ACTION_SIGNING');
  });
});

describe('a cluster behind a proxy (v5 item 14)', () => {
  it.each(['', 'http://proxy.example.com:3128', 'http://10.0.0.8:8080/', 'http://[fd00::1]:3128'])('accepts "%s"', (address) => {
    expect(proxyProblem(address)).toBe('');
    expect(proxyHasLogin(address)).toBe(false);
  });

  it('accepts one with a password, which has to go into a Secret', () => {
    expect(proxyProblem('http://me:p%40ss@proxy.example.com:3128')).toBe('');
    expect(proxyHasLogin('http://me:p%40ss@proxy.example.com:3128')).toBe(true);
  });

  it.each([
    ['proxy.example.com:3128', 'starts with http://'],
    ['https://proxy.example.com:3128', 'starts with http://'],
    ['http://proxy.example.com:3128/path', 'nothing after the port'],
    ["http://proxy.example.com' && rm x", 'starts with http://'],
    ['http://me@proxy.example.com:3128', 'http://user:password@'],
    ['http://me:p@ss@proxy.example.com:3128', '%40 for @'],
    ['http://me:secret@', 'http://user:password@'],
    ['https://me:secret@proxy.example.com:3128', 'http://user:password@'],
  ])('refuses "%s"', (address, said) => {
    expect(proxyProblem(address)).toContain(said);
  });

  it('is in the Helm command only when asked for', () => {
    const options = { saasUrl: 'https://z.example.com', clusterName: 'prod' };
    expect(helmInstallCommand(options)).not.toContain('proxy');
    expect(helmInstallCommand({ ...options, proxyUrl: 'http://proxy.example.com:3128' })).toMatch(/ --set-string proxyUrl=http:\/\/proxy\.example\.com:3128$/);
    expect(helmInstallCommand({ ...options, proxySecret: AGENT_PROXY_SECRET })).toMatch(/ --set proxyUrlSecretName=zelqora-agent-proxy$/);
  });
});
