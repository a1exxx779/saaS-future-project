import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import Modal from '../components/Modal';

describe('Modal', () => {
  it('renders an accessible dialog with aria-modal and labelledby title', () => {
    render(
      <Modal onClose={vi.fn()} title="Test Modal Title">
        <p>Dialog body</p>
      </Modal>
    );

    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    const heading = screen.getByText('Test Modal Title');
    expect(dialog).toHaveAttribute('aria-labelledby', heading.id);
    expect(screen.getByText('Dialog body')).toBeInTheDocument();
  });

  it('calls onClose on Escape key and backdrop click, but not content click', () => {
    const onClose = vi.fn();
    render(
      <Modal onClose={onClose} title="Dismiss Test">
        <button type="button">Inside Button</button>
      </Modal>
    );

    fireEvent.click(screen.getByText('Inside Button'));
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId('modal-backdrop'));
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it('restores focus to previously focused element on unmount', () => {
    const trigger = document.createElement('button');
    trigger.textContent = 'Open';
    document.body.appendChild(trigger);
    trigger.focus();
    expect(document.activeElement).toBe(trigger);

    const { unmount } = render(
      <Modal onClose={vi.fn()} title="Focus Test">
        <p>Content</p>
      </Modal>
    );
    expect(document.activeElement).toBe(screen.getByRole('dialog'));

    unmount();
    expect(document.activeElement).toBe(trigger);
    trigger.remove();
  });

  it('does not steal focus from child inputs when onClose identity changes on re-render', () => {
    const { rerender } = render(
      <Modal onClose={() => {}} title="Input Focus Test">
        <input aria-label="email-input" defaultValue="" />
      </Modal>
    );

    const input = screen.getByLabelText('email-input');
    input.focus();
    expect(document.activeElement).toBe(input);

    rerender(
      <Modal onClose={() => {}} title="Input Focus Test">
        <input aria-label="email-input" defaultValue="a" />
      </Modal>
    );
    expect(document.activeElement).toBe(input);
  });
});
