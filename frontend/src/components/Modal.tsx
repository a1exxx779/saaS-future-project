import React, { useEffect, useId, useRef, useState } from 'react';
import type { CSSProperties, MouseEvent as ReactMouseEvent, ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'area[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  'iframe',
  'object',
  'embed',
  '[contenteditable]:not([contenteditable="false"])',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

const openModalStack: symbol[] = [];
let savedBodyOverflow: string | null = null;
let modalZCounter = 4100;

export function hasOpenModal(): boolean {
  return openModalStack.length > 0;
}

function getFocusableElements(container: HTMLElement | null): HTMLElement[] {
  if (!container) return [];
  const candidates = Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR));
  return candidates.filter((el) => {
    if (el.hasAttribute('disabled') || el.getAttribute('aria-disabled') === 'true') {
      return false;
    }
    if (el.closest('[inert], [hidden], [aria-hidden="true"]')) {
      return false;
    }
    const style = window.getComputedStyle ? window.getComputedStyle(el) : null;
    if (style && (style.display === 'none' || style.visibility === 'hidden')) {
      return false;
    }
    return true;
  });
}

export interface ModalProps {
  isOpen?: boolean;
  onClose?: (() => void) | null;
  title?: ReactNode;
  ariaLabel?: string;
  ariaLabelledBy?: string;
  maxWidth?: string | number;
  overlayClassName?: string;
  contentClassName?: string;
  overlayStyle?: CSSProperties;
  contentStyle?: CSSProperties;
  headerStyle?: CSSProperties;
  closeOnBackdrop?: boolean;
  closeOnEscape?: boolean;
  showCloseButton?: boolean;
  closeButtonLabel?: string;
  headerContent?: ReactNode;
  headerActions?: ReactNode;
  children?: ReactNode;
}

/**
 * Accessible modal dialog primitive.
 * Provides role="dialog", aria-modal="true", Escape key dismissal,
 * backdrop click dismissal, Tab/Shift+Tab focus trap, modal stack
 * arbitration, and focus capture/restoration.
 */
export default function Modal({
  isOpen = true,
  onClose,
  title = null,
  ariaLabel,
  ariaLabelledBy,
  maxWidth,
  overlayClassName = 'modal-overlay',
  contentClassName = 'modal-content',
  overlayStyle,
  contentStyle,
  headerStyle,
  closeOnBackdrop = true,
  closeOnEscape = true,
  showCloseButton = true,
  closeButtonLabel = 'Close dialog',
  headerContent = null,
  headerActions = null,
  children,
}: ModalProps) {
  const generatedTitleId = useId();
  const resolvedTitleId = ariaLabelledBy || (title ? generatedTitleId : undefined);
  const dialogRef = useRef<HTMLDivElement>(null);
  const previousFocusRef = useRef<Element | null>(null);
  const mouseDownOnBackdropRef = useRef<boolean | null>(null);
  const onCloseRef = useRef(onClose);
  const closeOnEscapeRef = useRef(closeOnEscape);
  const [stackZIndex, setStackZIndex] = useState(() => {
    modalZCounter += 10;
    return modalZCounter;
  });

  useEffect(() => {
    onCloseRef.current = onClose;
    closeOnEscapeRef.current = closeOnEscape;
  });

  useEffect(() => {
    if (!isOpen) return undefined;

    if (openModalStack.length === 0 && typeof document !== 'undefined' && document.body) {
      savedBodyOverflow = document.body.style.overflow;
      document.body.style.overflow = 'hidden';
    }
    const stackToken = Symbol('modal');
    openModalStack.push(stackToken);
    modalZCounter += 10;
    setStackZIndex(modalZCounter);

    previousFocusRef.current = document.activeElement;
    const dialogEl = dialogRef.current;
    if (dialogEl && typeof dialogEl.focus === 'function') {
      dialogEl.focus({ preventScroll: true });
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      if (openModalStack[openModalStack.length - 1] !== stackToken) {
        return;
      }

      if (
        closeOnEscapeRef.current &&
        event.key === 'Escape' &&
        !event.defaultPrevented &&
        typeof onCloseRef.current === 'function'
      ) {
        event.preventDefault();
        event.stopPropagation();
        onCloseRef.current();
        return;
      }

      if (event.key === 'Tab' && dialogEl) {
        const focusables = getFocusableElements(dialogEl);
        if (focusables.length === 0) {
          event.preventDefault();
          if (typeof dialogEl.focus === 'function') {
            dialogEl.focus({ preventScroll: true });
          }
          return;
        }

        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement;

        if (event.shiftKey) {
          if (!dialogEl.contains(active) || active === dialogEl || active === first) {
            event.preventDefault();
            last.focus({ preventScroll: true });
          }
        } else if (!dialogEl.contains(active) || active === dialogEl || active === last) {
          event.preventDefault();
          first.focus({ preventScroll: true });
        }
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      const stackIndex = openModalStack.lastIndexOf(stackToken);
      if (stackIndex !== -1) {
        openModalStack.splice(stackIndex, 1);
      }
      if (openModalStack.length === 0 && typeof document !== 'undefined' && document.body) {
        document.body.style.overflow = savedBodyOverflow ?? '';
        savedBodyOverflow = null;
        modalZCounter = 4100;
      }
      const prev = previousFocusRef.current;
      if (prev instanceof HTMLElement && document.contains(prev)) {
        prev.focus({ preventScroll: true });
      }
    };
  }, [isOpen]);

  if (!isOpen) return null;

  const resolvedZIndex = Math.max(stackZIndex, Number(overlayStyle?.zIndex) || 0);
  const mergedOverlayStyle: CSSProperties = { ...overlayStyle, zIndex: resolvedZIndex };
  const mergedContentStyle = maxWidth
    ? { maxWidth, ...contentStyle }
    : contentStyle;

  const closeButtonElement = showCloseButton && typeof onClose === 'function' ? (
    <button
      type="button"
      className="close-btn"
      onClick={() => onClose()}
      aria-label={closeButtonLabel}
    >
      <X size={20} />
    </button>
  ) : null;

  const shouldRenderHeader = Boolean(title || headerContent || headerActions || closeButtonElement);

  const handleBackdropMouseDown = (event: ReactMouseEvent<HTMLDivElement>) => {
    mouseDownOnBackdropRef.current = event.target === event.currentTarget;
  };

  const handleBackdropClick = (event: ReactMouseEvent<HTMLDivElement>) => {
    const startedOnBackdrop = mouseDownOnBackdropRef.current;
    mouseDownOnBackdropRef.current = null;
    if (
      closeOnBackdrop &&
      typeof onClose === 'function' &&
      event.target === event.currentTarget &&
      startedOnBackdrop !== false
    ) {
      onClose();
    }
  };

  const modalTree = (
    <div
      className={overlayClassName}
      style={mergedOverlayStyle}
      onMouseDown={handleBackdropMouseDown}
      onClick={handleBackdropClick}
      data-testid="modal-backdrop"
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={resolvedTitleId}
        aria-label={!resolvedTitleId ? ariaLabel : undefined}
        tabIndex={-1}
        className={contentClassName}
        style={mergedContentStyle}
        onClick={(e) => e.stopPropagation()}
      >
        {shouldRenderHeader && (
          <div className="modal-header" style={headerStyle}>
            {headerContent || (title ? <h2 id={resolvedTitleId}>{title}</h2> : <span />)}
            {headerActions ? (
              <div className="zq-row">
                {headerActions}
                {closeButtonElement}
              </div>
            ) : (
              closeButtonElement
            )}
          </div>
        )}
        {children}
      </div>
    </div>
  );

  if (typeof document !== 'undefined' && document.body) {
    return createPortal(modalTree, document.body);
  }
  return modalTree;
}
