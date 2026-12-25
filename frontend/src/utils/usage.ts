// CPU and memory usage are what metrics-server measured; null when nothing measured them. Show that, never a guess.
export const NOT_MEASURED = 'Not measured';

export function isMeasured(value: number | string | null | undefined): boolean {
  return value !== null && value !== undefined && value !== '';
}

export function formatUsage(value: number | string | null | undefined, unit: string): string {
  return isMeasured(value) ? `${value} ${unit}` : NOT_MEASURED;
}

/** "1 core", "0.4 cores". */
export const formatCores = (cores: number): string => `${cores} core${cores === 1 ? '' : 's'}`;

/** A size in MiB as people read it: "62.8 GiB". */
export function formatMemory(mib: number): string {
  const units = ['MiB', 'GiB', 'TiB'];
  let size = mib;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${Number(size.toFixed(1))} ${units[unit]}`;
}

export function withoutRequestsNote(count: number | null | undefined): string {
  if (!count) return '';
  return ` (${count} pod${count === 1 ? '' : 's'} without requests)`;
}
