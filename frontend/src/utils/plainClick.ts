import type { MouseEvent } from 'react';

/** Whether a click on a link stays in the app. With Ctrl, ⌘, Shift or Alt the browser opens it in a new tab or window. */
export const isPlainClick = (e: MouseEvent): boolean => !(e.metaKey || e.ctrlKey || e.shiftKey || e.altKey);
