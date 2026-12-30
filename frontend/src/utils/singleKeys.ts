const STORED = 'zelqora_single_keys';

/** Whether keys without Ctrl do something. Speech input types letters too, so a person can turn them off (WCAG 2.1.4). */
export function singleKeysOn(): boolean {
  try {
    return localStorage.getItem(STORED) !== 'off';
  } catch {
    return true; // a browser that keeps nothing
  }
}

export function setSingleKeys(on: boolean): void {
  try {
    if (on) localStorage.removeItem(STORED);
    else localStorage.setItem(STORED, 'off');
  } catch { /* nothing is kept: it holds until the page is left */ }
}

/** Where letters are text, or where a control has keys of its own. */
const OWN_KEYS = 'input:not([type="checkbox"]):not([type="radio"]), textarea, select, [contenteditable]:not([contenteditable="false"]), [role="menu"], [role="listbox"], [role="textbox"], .copilot-window';
export const takesKeys = (target: EventTarget | null): boolean => target instanceof Element && target.closest(OWN_KEYS) !== null;

/** What opens each row of the page's lists, from top to bottom: an element with `data-row`, one in each row. */
const openers = (): HTMLElement[] => [...document.querySelectorAll<HTMLElement>('main [data-row]')]
  .filter((el) => !el.closest('[hidden], [inert], details:not([open])'));
const rowOf = (el: Element) => el.closest('tr, li');

let last: HTMLElement | null = null;

/** Moves the keyboard to the next or previous row; it stays at the ends. False when the page has no rows. */
export function moveToRow(step: 1 | -1): boolean {
  const rows = openers();
  if (rows.length === 0) return false;
  const focused = document.activeElement;
  // From wherever the focus is in a row. Back from an opened incident nothing has it: the row that was open is where one was.
  let at = rows.findIndex((el) => focused !== null && rowOf(el)?.contains(focused));
  const nowhere = focused === null || focused === document.body || focused.contains(rows[0]);
  if (at === -1 && nowhere && last) at = rows.indexOf(last);
  last = rows[at === -1 ? 0 : Math.min(Math.max(at + step, 0), rows.length - 1)];
  last.focus();
  return true;
}
