import { describe, it, expect } from 'vitest';
import { AGENT_CHART_REF, agentChartVersion, helmInstallCommand } from '../utils/agentInstall';

describe('agent install command (v4 item 8, part A)', () => {
  it('installs the published OCI chart under the zelqora-agent name', () => {
    expect(AGENT_CHART_REF).toBe('oci://ghcr.io/a1exxx779/saas-future-project/charts/zelqora-agent');
    const cmd = helmInstallCommand({ saasUrl: 'https://z.example.com', token: 'zq_t', clusterName: 'prod', clusterId: 'c-1' });
    expect(cmd.startsWith(`helm upgrade --install zelqora-agent ${AGENT_CHART_REF} `)).toBe(true);
    expect(cmd).toContain('--namespace zelqora-system --create-namespace');
    expect(cmd).toContain('--set clusterId="c-1"');
    expect(cmd).toContain('--set rbac.profile=readonly');
    expect(cmd).not.toContain('./charts/');
    expect(cmd).not.toContain('k8s-pulse');
  });

  it('pins the chart to the server release, and only to a release', () => {
    expect(agentChartVersion('1.14.1')).toBe('1.14.1');
    expect(agentChartVersion('v2.0.0')).toBe('2.0.0');
    expect(agentChartVersion('1.14.1-dev.3+gabc1234')).toBeNull();
    expect(agentChartVersion('0.0.0-dev+abc1234')).toBeNull();
    expect(agentChartVersion(null)).toBeNull();
    expect(helmInstallCommand({ saasUrl: 'u', token: 't', clusterName: 'c', version: '1.14.1' })).toContain(' --version 1.14.1 ');
    expect(helmInstallCommand({ saasUrl: 'u', token: 't', clusterName: 'c', version: null })).not.toContain('--version');
  });

  it('puts one flag per line for docs', () => {
    const cmd = helmInstallCommand({ saasUrl: 'u', token: 't', clusterName: 'c', multiline: true });
    const lines = cmd.split('\n');
    expect(lines[0]).toBe(`helm upgrade --install zelqora-agent ${AGENT_CHART_REF} \\`);
    expect(lines.slice(1).every((l) => l.startsWith('  --'))).toBe(true);
    expect(lines[lines.length - 1]).toBe('  --set rbac.profile=readonly');
  });
});
