import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import SecurityAuditModal from '../components/SecurityAuditModal';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));
import { apiFetch } from '../api/client';

function respond(audit) {
  apiFetch.mockResolvedValue({ ok: true, json: async () => ({ security_score: 75, security_grade: 'C', findings: [], ...audit }) });
}

describe('Trivy Operator in the security audit (v4 item 13, part B)', () => {
  it('lists each compliance framework under its own name with its failing controls', async () => {
    respond({
      compliance: [
        {
          cluster_name: 'prod',
          framework: 'CIS Kubernetes Benchmarks v1.23',
          framework_id: 'k8s-cis-1.23',
          pass_count: 40,
          fail_count: 3,
          failed_controls: [{ id: '5.1.1', name: 'Restrict cluster-admin', severity: 'CRITICAL', total_fail: 1 }],
        },
      ],
    });
    render(<SecurityAuditModal onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByText('CIS Kubernetes Benchmarks v1.23')).toBeInTheDocument());
    expect(screen.getByText('Compliance (Trivy Operator)')).toBeInTheDocument();
    expect(screen.getByText('5.1.1 Restrict cluster-admin (CRITICAL, 1 failed)')).toBeInTheDocument();
  });

  it('says why a cluster has no Trivy Operator results', async () => {
    respond({
      trivy_operator: [
        { cluster_name: 'staging', reported: true, vulnerabilities: 'not_installed', config_audit: 'not_installed', compliance: 'not_installed' },
        { cluster_name: 'legacy', reported: false },
        { cluster_name: 'locked', reported: true, vulnerabilities: 'forbidden', config_audit: 'forbidden', compliance: 'forbidden' },
        { cluster_name: 'prod', reported: true, vulnerabilities: 'ok', config_audit: 'ok', compliance: 'ok', images_scanned: 12, failed_checks_total: 250, failed_checks_shown: 200 },
      ],
    });
    render(<SecurityAuditModal onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByText(/Trivy Operator is not installed/)).toBeInTheDocument());
    expect(screen.getByText(/older than 1.9.0/)).toBeInTheDocument();
    expect(screen.getByText(/isn't allowed to read/)).toBeInTheDocument();
    expect(screen.getByText(/scanned 12 images and reports 250 failed configuration checks \(the 200 most severe shown\)/)).toBeInTheDocument();
  });

  it('links a vulnerable image finding to its CVE pages, opened safely', async () => {
    respond({
      findings: [
        {
          id: 'trivy-01-001',
          severity: 'CRITICAL',
          category: 'Vulnerable container image',
          standard: 'Trivy Operator vulnerability scan',
          check_id: 'TRIVY_OPERATOR_VULNERABILITIES',
          namespace: 'prod',
          resource: 'deployment/api',
          title: 'nginx:1.25 has 1 critical vulnerabilities',
          description: 'CVE-1 (CRITICAL) in openssl',
          remediation: 'Rebuild the image with openssl 1.2.3',
          references: ['https://avd.aquasec.com/nvd/cve-1'],
        },
      ],
    });
    render(<SecurityAuditModal onClose={vi.fn()} />);
    const link = await screen.findByRole('link', { name: 'cve-1' });
    expect(link).toHaveAttribute('href', 'https://avd.aquasec.com/nvd/cve-1');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    expect(screen.getByText('Trivy Operator vulnerability scan')).toBeInTheDocument();
  });
});
