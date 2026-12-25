import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import AddClusterModal from '../components/AddClusterModal';
import { DEMO_CLUSTER } from '../hooks/useClusters';

vi.mock('../api/client', () => ({ apiFetch: vi.fn(async () => ({ ok: true, json: async () => ({}) })) }));

describe('Add cluster: cloud provider', () => {
  it('says that the agent replaces the choice, on the agent tab only', () => {
    render(<AddClusterModal onClose={() => {}} onSubmit={() => {}} />);
    const hint = /that replaces your choice/;
    expect(screen.getByText(hint)).toBeInTheDocument();
    fireEvent.click(screen.getByText(/demo/i, { selector: 'button, button *' }));
    expect(screen.queryByText(hint)).toBeNull();
  });

  it('asks for the same demo cluster as the overview, under the name that was typed', async () => {
    const onSubmit = vi.fn(async () => ({ success: true }));
    render(<AddClusterModal onClose={() => {}} onSubmit={onSubmit} />);
    const choice = (name) => screen.getByRole('button', { name });
    expect(choice('Outbound Agent')).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(choice('Demo Sandbox'));
    expect(choice('Demo Sandbox')).toHaveAttribute('aria-pressed', 'true');
    expect(choice('Outbound Agent')).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByLabelText('Cluster Display Name')).toHaveValue(DEMO_CLUSTER.name);
    fireEvent.change(screen.getByLabelText('Cluster Display Name'), { target: { value: 'My demo' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Launch Demo Cluster' })); });
    expect(onSubmit).toHaveBeenCalledWith({ ...DEMO_CLUSTER, name: 'My demo' });
  });
});
