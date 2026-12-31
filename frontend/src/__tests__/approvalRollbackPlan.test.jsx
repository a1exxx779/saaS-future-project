// v4 item 19, part B: a fix waiting for approval shows what happens if it fails and how it would be undone.
import { describe, it, expect, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ApprovalsPage from '../pages/ApprovalsPage';
import ApprovalReview from '../components/ApprovalReview';

vi.mock('../api/client', () => ({ apiFetch: vi.fn() }));
vi.mock('../utils/audioFx', () => ({ soundFx: { playSuccess: vi.fn(), playOrbitPing: vi.fn() } }));

import { apiFetch } from '../api/client';

const reply = (status, body) => Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) });

const plan = (extra = {}) => ({
  reversible: 'yes',
  on_failure: 'Not undone automatically: undoing a rollback would bring back the version that was failing.',
  watch: 'The agent waits for the new pods to be ready, then checks for about 15 s that none of them fails.',
  undo: 'Go back to the version running now (revision 7) by rolling deployment/web back to it.',
  undo_commands: ['kubectl rollout undo deployment/web -n shop --to-revision=7'],
  caveats: ['That is the version that was failing.'],
  ...extra,
});

describe('The rollback plan', () => {
  it('shows what happens if the fix fails, how to undo it and what to watch out for', () => {
    render(<ApprovalReview rollbackPlan={plan()} />);
    const part = screen.getByRole('region', { name: 'If it fails' });
    expect(within(part).getByText('Can be undone')).toHaveClass('approval-tone-ok');
    expect(within(part).getByText(/Not undone automatically/)).toBeInTheDocument();
    expect(within(part).getByText(/checks for about 15 s/)).toBeInTheDocument();
    expect(within(part).getByText('kubectl rollout undo deployment/web -n shop --to-revision=7')).toBeInTheDocument();
    expect(within(part).getByRole('listitem')).toHaveTextContent('That is the version that was failing.');
  });

  it("says when a fix can't be undone, or has nothing to undo", () => {
    const { rerender } = render(
      <ApprovalReview rollbackPlan={plan({ reversible: 'no', undo_commands: [], caveats: [], undo: "Can't be undone: pod p is gone for good." })} />,
    );
    expect(screen.getByText("Can't be undone")).toHaveClass('approval-tone-danger');
    expect(screen.queryByRole('list')).toBeNull();
    expect(document.querySelector('code')).toBeNull();
    rerender(<ApprovalReview rollbackPlan={plan({ reversible: 'nothing_to_undo', undo_commands: [], caveats: [] })} />);
    expect(screen.getByText('Nothing to undo')).toHaveClass('approval-tone-muted');
  });

  it('treats an unknown value as not undoable', () => {
    render(<ApprovalReview rollbackPlan={plan({ reversible: 'perhaps' })} />);
    expect(screen.getByText("Can't be undone")).toBeInTheDocument();
  });

  it('is shown on the Approvals page for a fix waiting for approval', async () => {
    apiFetch.mockImplementation((url) => {
      if (url === '/api/v1/remediations/approvals') {
        return reply(200, {
          approvals: [{
            action_id: 'act-1', cluster_id: 'c-1', cluster_name: 'prod-eu', namespace: 'shop',
            pod_name: 'web-7d9f8b6c5d-abcde', action_type: 'rollback', status: 'PENDING_APPROVAL',
            preview: null, dry_run: null, rollback_plan: plan(),
          }],
        });
      }
      return reply(200, {});
    });
    render(<ApprovalsPage clusters={[]} triggerToast={vi.fn()} />, { wrapper: MemoryRouter });
    expect(await screen.findByRole('region', { name: 'If it fails' })).toBeInTheDocument();
  });
});
