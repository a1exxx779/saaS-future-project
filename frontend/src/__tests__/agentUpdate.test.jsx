import React from 'react';
import { render, screen } from '@testing-library/react';
import { describe, it, expect } from 'vitest';
import '@testing-library/jest-dom';

import { AgentUpdateBanner } from '../components/cluster-detail/ClusterDetailBanners';
import { ClusterSecurityTab } from '../components/cluster-detail/ClusterDetailTabs';

const update = (over) => ({ state: 'outdated', severity: 'warning', current: '1.2.0', latest: '1.3.0', missing: [], ...over });

describe('out-of-date agent notice', () => {
  it('says fixes cannot be verified when the agent is below 1.2.0', () => {
    render(
      <AgentUpdateBanner
        update={update({ severity: 'critical', current: '1.1.0', missing: ['Fixes only count once the error is gone.'] })}
      />,
    );
    expect(screen.getByRole('status')).toHaveClass('zq-banner--critical');
    expect(screen.getByText(/v1\.1\.0\) is out of date: it can't run fixes/)).toBeInTheDocument();
    expect(screen.getByText('Fixes only count once the error is gone.')).toBeInTheDocument();
    expect(screen.getByText(/run the Helm install command again/)).toBeInTheDocument();
  });

  it('says how to update each kind of install, and that the Helm command shown is read-only', () => {
    render(<AgentUpdateBanner update={update()} />);
    const ways = screen.getAllByRole('listitem').map((li) => li.textContent);
    expect(ways).toHaveLength(3);
    expect(ways[0]).toMatch(/^With Helm: .*Keep the rbac\.profile you use now/);
    expect(ways[1]).toMatch(/^As a script \(agent\.py\): stop it with Ctrl\+C and run its command again/);
    expect(ways[2]).toMatch(/^With kubectl: apply/);
  });

  it('is a warning for an agent that verifies fixes but is not the latest', () => {
    render(<AgentUpdateBanner update={update({ missing: ['Memory is never raised above the largest node.'] })} />);
    expect(screen.getByRole('status')).toHaveClass('zq-banner--warning');
    expect(screen.getByText(/older than the current v1\.3\.0/)).toBeInTheDocument();
  });

  it.each([null, update({ state: 'current', severity: null }), update({ state: 'unknown', current: null })])(
    'shows nothing for %o',
    (u) => {
      const { container } = render(<AgentUpdateBanner update={u} />);
      expect(container).toBeEmptyDOMElement();
    },
  );

  it('shows the version state next to the agent version, and Unknown instead of a made-up version', () => {
    const props = { tokenInfo: null, rotatingToken: false, handleRotateToken: () => {}, freshToken: null };
    const { rerender } = render(
      <ClusterSecurityTab {...props} cluster={{ name: 'c', agent_version: '1.2.0', agent_update: update() }} />,
    );
    expect(screen.getByText('v1.2.0')).toBeInTheDocument();
    expect(screen.getByText('Update available: v1.3.0')).toBeInTheDocument();

    rerender(<ClusterSecurityTab {...props} cluster={{ name: 'c', agent_version: null, agent_update: update({ state: 'unknown', current: null }) }} />);
    expect(screen.getByText('Unknown')).toBeInTheDocument();
    expect(screen.getByText('Not reported yet')).toBeInTheDocument();
  });
});
