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

  it('traps Tab forward and Shift+Tab backward inside the modal', () => {
    render(
      <Modal onClose={vi.fn()} title="Focus Trap Test">
        <button type="button">First Action</button>
        <input aria-label="middle-input" />
        <button type="button">Last Action</button>
      </Modal>
    );

    const dialog = screen.getByRole('dialog');
    const closeBtn = screen.getByLabelText('Close dialog');
    const firstAction = screen.getByText('First Action');
    const lastAction = screen.getByText('Last Action');

    expect(document.activeElement).toBe(dialog);

    // Tab from dialog container moves into first focusable (close button in header)
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(closeBtn);

    // Shift+Tab from first focusable wraps to last focusable
    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(lastAction);

    // Tab from last focusable wraps back to first focusable
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(closeBtn);

    // Explicitly move to first action and check dialog containment still holds
    firstAction.focus();
    expect(dialog.contains(document.activeElement)).toBe(true);
  });

  it('keeps Tab focus on the dialog container when no focusable descendants exist', () => {
    render(
      <Modal onClose={vi.fn()} showCloseButton={false} title="No Focusables">
        <p>Read-only content</p>
        <button type="button" disabled>
          Disabled Button
        </button>
      </Modal>
    );

    const dialog = screen.getByRole('dialog');
    expect(document.activeElement).toBe(dialog);

    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(dialog);

    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(dialog);
  });

  it('handles stacked modals so Escape and Tab affect only the topmost modal', () => {
    const onCloseBottom = vi.fn();
    const onCloseTop = vi.fn();

    render(
      <>
        <Modal onClose={onCloseBottom} title="Bottom Modal">
          <button type="button">Bottom Button</button>
        </Modal>
        <Modal onClose={onCloseTop} title="Top Modal">
          <button type="button">Top Button</button>
        </Modal>
      </>
    );

    const topClose = screen.getAllByLabelText('Close dialog')[1];
    const topButton = screen.getByText('Top Button');

    // Tab wraps within Top Modal only
    topButton.focus();
    fireEvent.keyDown(document, { key: 'Tab' });
    expect(document.activeElement).toBe(topClose);

    // Escape closes only Top Modal, not Bottom Modal
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onCloseTop).toHaveBeenCalledTimes(1);
    expect(onCloseBottom).not.toHaveBeenCalled();
  });

  it('does not dismiss on backdrop click when mousedown originated inside dialog content', () => {
    const onClose = vi.fn();
    render(
      <Modal onClose={onClose} title="Drag Selection Test">
        <input aria-label="drag-input" defaultValue="kubeconfig" />
      </Modal>
    );

    const input = screen.getByLabelText('drag-input');
    const backdrop = screen.getByTestId('modal-backdrop');

    // Simulate user starting text selection inside input and releasing mouse over backdrop
    fireEvent.mouseDown(input);
    fireEvent.click(backdrop);
    expect(onClose).not.toHaveBeenCalled();

    // Subsequent clean click directly on backdrop dismisses normally
    fireEvent.mouseDown(backdrop);
    fireEvent.click(backdrop);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('locks document.body overflow while open and restores on unmount', () => {
    document.body.style.overflow = 'auto';
    const { unmount } = render(
      <Modal onClose={vi.fn()} title="Scroll Lock Test">
        <p>Locked body</p>
      </Modal>
    );

    expect(document.body.style.overflow).toBe('hidden');
    unmount();
    expect(document.body.style.overflow).toBe('auto');
    document.body.style.overflow = '';
  });
});
