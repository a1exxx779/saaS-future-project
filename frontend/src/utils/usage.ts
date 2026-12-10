// CPU and memory usage are what metrics-server measured; null when nothing measured them. Show that, never a guess.
export const NOT_MEASURED = 'Not measured';

export function isMeasured(value: number | string | null | undefined): boolean {
  return value !== null && value !== undefined && value !== '';
}

export function formatUsage(value: number | string | null | undefined, unit: string): string {
  return isMeasured(value) ? `${value} ${unit}` : NOT_MEASURED;
}

export function withoutRequestsNote(count: number | null | undefined): string {
  if (!count) return '';
  return ` (${count} pod${count === 1 ? '' : 's'} without requests)`;
}
