import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import AddClusterModal from '../components/AddClusterModal';

vi.mock('../api/client', () => ({ apiFetch: vi.fn(async () => ({ ok: true, json: async () => ({}) })) }));

describe('Add cluster: cloud provider', () => {
  it('says that the agent replaces the choice, on the agent tab only', () => {
    render(<AddClusterModal onClose={() => {}} onSubmit={() => {}} />);
    const hint = /that replaces your choice/;
    expect(screen.getByText(hint)).toBeInTheDocument();
    fireEvent.click(screen.getByText(/demo/i, { selector: 'button, button *' }));
    expect(screen.queryByText(hint)).toBeNull();
  });
});
