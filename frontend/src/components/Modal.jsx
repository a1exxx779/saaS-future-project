import React, { useEffect, useId, useRef } from 'react';
import { X } from 'lucide-react';

/**
 * Accessible modal dialog primitive.
 * Provides role="dialog", aria-modal="true", Escape key dismissal,
 * backdrop click dismissal, and focus capture/restoration.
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
  closeOnBackdrop = true,
  closeOnEscape = true,
  showCloseButton = true,
  closeButtonLabel = 'Close dialog',
  headerContent = null,
  children,
}) {
  const generatedTitleId = useId();
  const resolvedTitleId = ariaLabelledBy || (title ? generatedTitleId : undefined);
  const dialogRef = useRef(null);
  const previousFocusRef = useRef(null);
  const onCloseRef = useRef(onClose);
  const closeOnEscapeRef = useRef(closeOnEscape);

  useEffect(() => {
    onCloseRef.current = onClose;
    closeOnEscapeRef.current = closeOnEscape;
  });

  useEffect(() => {
    if (!isOpen) return undefined;

    previousFocusRef.current = document.activeElement;
    const dialogEl = dialogRef.current;
    if (dialogEl && typeof dialogEl.focus === 'function') {
      dialogEl.focus({ preventScroll: true });
    }

    const handleKeyDown = (event) => {
      if (closeOnEscapeRef.current && event.key === 'Escape' && typeof onCloseRef.current === 'function') {
        event.stopPropagation();
        onCloseRef.current();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      const prev = previousFocusRef.current;
      if (prev && typeof prev.focus === 'function' && document.contains(prev)) {
        prev.focus({ preventScroll: true });
      }
    };
  }, [isOpen]);

  if (!isOpen) return null;

  const mergedContentStyle = maxWidth
    ? { maxWidth, ...contentStyle }
    : contentStyle;

  return (
    <div
      className={overlayClassName}
      style={overlayStyle}
      onClick={closeOnBackdrop && typeof onClose === 'function' ? onClose : undefined}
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
        {(title || headerContent || showCloseButton) && (
          <div className="modal-header">
            {headerContent || (title ? <h2 id={resolvedTitleId}>{title}</h2> : <span />)}
            {showCloseButton && typeof onClose === 'function' && (
              <button
                type="button"
                className="close-btn"
                onClick={onClose}
                aria-label={closeButtonLabel}
              >
                <X size={20} />
              </button>
            )}
          </div>
        )}
        {children}
      </div>
    </div>
  );
}
