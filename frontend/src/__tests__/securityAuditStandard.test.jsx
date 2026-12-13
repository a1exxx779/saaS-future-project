import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import SecurityAuditModal from '../components/SecurityAuditModal';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));
import { apiFetch } from '../api/client';

describe('security audit findings (v4 item 13)', () => {
  it('shows the standard each finding comes from under its category', async () => {
    apiFetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        security_score: 88,
        security_grade: 'B',
        findings: [
          {
            id: 'pss-01-01',
            severity: 'MEDIUM',
            category: 'Root User Execution',
            standard: 'Pod Security Standards (Restricted)',
            check_id: 'PSS-RUN-AS-NON-ROOT',
            namespace: 'prod',
            resource: 'pod/api',
            title: 'Root User Execution on api',
            description: 'may run as root',
            remediation: 'Set runAsNonRoot: true',
          },
        ],
      }),
    });
    render(<SecurityAuditModal onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByText('Root User Execution')).toBeInTheDocument());
    expect(screen.getByText('Pod Security Standards (Restricted)')).toBeInTheDocument();
    expect(screen.queryByText(/CIS/)).not.toBeInTheDocument();
  });
});

describe('security score (v4 item 30)', () => {
  it('says how the score is counted and which checks cost the most', async () => {
    apiFetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        security_score: 62,
        security_grade: 'D',
        findings: [],
        score_breakdown: [
          { check_id: 'PSS-PRIVILEGED', title: 'Privileged Container', severity: 'CRITICAL', affected: 5, penalty: 17 },
          { check_id: 'ZQ-RESOURCE-LIMITS', title: 'Missing Resource Limits', severity: 'MEDIUM', affected: 100, penalty: 6 },
        ],
      }),
    });
    render(<SecurityAuditModal onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByText(/Costs the most/)).toBeInTheDocument());
    expect(screen.getByText(/Privileged Container \(critical, 5 affected\) · Missing Resource Limits \(medium, 100 affected\)/)).toBeInTheDocument();
    expect(screen.getByText(/Each failing check counts once/)).toBeInTheDocument();
  });
});
