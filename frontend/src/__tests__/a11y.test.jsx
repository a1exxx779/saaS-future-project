import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { activatableProps } from '../utils/a11y';

function Card({ onActivate }) {
  return (
    <div {...activatableProps(onActivate)}>
      Fleet Health
      <button type="button">Inner action</button>
    </div>
  );
}

describe('activatableProps: a card that works like a button (v4 item 16, part B)', () => {
  it('is a focusable button for assistive technology', () => {
    render(<Card onActivate={() => {}} />);
    const card = screen.getByRole('button', { name: /Fleet Health/ });
    expect(card).toHaveAttribute('tabindex', '0');
  });

  it('activates on click, Enter and Space, and not on other keys', () => {
    const onActivate = vi.fn();
    render(<Card onActivate={onActivate} />);
    const card = screen.getByRole('button', { name: /Fleet Health/ });
    fireEvent.click(card);
    fireEvent.keyDown(card, { key: 'Enter' });
    fireEvent.keyDown(card, { key: ' ' });
    fireEvent.keyDown(card, { key: 'a' });
    fireEvent.keyDown(card, { key: 'Tab' });
    expect(onActivate).toHaveBeenCalledTimes(3);
  });

  it('leaves keys pressed on a control inside it to that control', () => {
    const onActivate = vi.fn();
    render(<Card onActivate={onActivate} />);
    fireEvent.keyDown(screen.getByRole('button', { name: 'Inner action' }), { key: 'Enter' });
    expect(onActivate).not.toHaveBeenCalled();
  });

  it('stops the key there, so page-level shortcuts do not act on it again', () => {
    const onActivate = vi.fn();
    const pageShortcut = vi.fn();
    window.addEventListener('keydown', pageShortcut);
    try {
      render(<Card onActivate={onActivate} />);
      fireEvent.keyDown(screen.getByRole('button', { name: /Fleet Health/ }), { key: 'Enter' });
      expect(onActivate).toHaveBeenCalledTimes(1);
      expect(pageShortcut).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener('keydown', pageShortcut);
    }
  });
});
