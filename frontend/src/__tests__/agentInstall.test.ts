import { describe, it, expect } from 'vitest';
import {
  AGENT_CHART_REF,
  agentChartVersion,
  helmInstallCommand,
  parseNamespaces,
  standaloneAgentCommand,
  tokenSecretCommand,
} from '../utils/agentInstall';

describe('agent install command (v4 item 8)', () => {
  it('installs the published OCI chart under the zelqora-agent name', () => {
    expect(AGENT_CHART_REF).toBe('oci://ghcr.io/a1exxx779/saas-future-project/charts/zelqora-agent');
    const cmd = helmInstallCommand({ saasUrl: 'https://z.example.com', clusterName: 'prod', clusterId: 'c-1' });
    expect(cmd.startsWith(`helm upgrade --install zelqora-agent ${AGENT_CHART_REF} `)).toBe(true);
    expect(cmd).toContain('--namespace zelqora-system');
    expect(cmd).toContain('--set clusterId="c-1"');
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
    expect(secret.split('\n').pop()).toBe('unset ZQ_TOKEN');
    const cli = standaloneAgentCommand({ saasUrl: 'https://z.example.com', clusterName: 'prod', clusterId: 'c-1' });
    expect(cli).toContain('read -r CLUSTER_TOKEN; stty echo; echo; export CLUSTER_TOKEN');
    expect(cli).toContain('python3 agent.py --url "https://z.example.com" --cluster "prod" --cluster-id "c-1" --interval 15');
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

  it('puts one flag per line for docs', () => {
    const cmd = helmInstallCommand({ saasUrl: 'u', clusterName: 'c', multiline: true });
    const lines = cmd.split('\n');
    expect(lines[0]).toBe(`helm upgrade --install zelqora-agent ${AGENT_CHART_REF} \\`);
    expect(lines.slice(1).every((l) => l.startsWith('  --'))).toBe(true);
    expect(lines[lines.length - 1]).toBe('  --set rbac.profile=readonly');
  });
});
