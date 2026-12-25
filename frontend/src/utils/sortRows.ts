export type SortValue = string | number | null;

const collator = new Intl.Collator('en', { numeric: true, sensitivity: 'base' }); // node-2 before node-10
export const compareWords = (a: string, b: string) => collator.compare(a, b);
const compare = (a: SortValue, b: SortValue) => (typeof a === 'string' && typeof b === 'string' ? compareWords(a, b) : Number(a) - Number(b));

/** A sorted copy: rows without a value (null) come last either way, and `ties` orders the equal ones. */
export function sortRows<T>(rows: readonly T[], value: (row: T) => SortValue, desc: boolean, ties: (a: T, b: T) => number = () => 0): T[] {
  return [...rows].sort((a, b) => {
    const [x, y] = [value(a), value(b)];
    if ((x === null) !== (y === null)) return x === null ? 1 : -1;
    const order = x === null ? 0 : compare(x, y);
    return (desc ? -order : order) || ties(a, b);
  });
}
