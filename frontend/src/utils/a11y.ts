import type { KeyboardEvent } from 'react';

/**
 * Props that make a non-button element (a card, a row) work like a button: reachable with Tab,
 * announced as a button, and activated with Enter or Space as well as a click.
 * Prefer a real <button>; use this where the element holds block content a button can't.
 */
export function activatableProps(onActivate: () => void) {
  return {
    role: 'button' as const,
    tabIndex: 0,
    onClick: onActivate,
    onKeyDown: (event: KeyboardEvent<HTMLElement>) => {
      if (event.target !== event.currentTarget) return;
      if (event.key === 'Enter' || event.key === ' ') {
        // Consumed here, so page-level shortcuts (the orbit's Enter) don't act on it a second time.
        event.preventDefault();
        event.stopPropagation();
        onActivate();
      }
    },
  };
}
