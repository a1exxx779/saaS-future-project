/** "1 finding", "3 findings". */
export const count = (n: number, one: string, many: string): string => `${n} ${n === 1 ? one : many}`;

/** The website an address leads to: "github.com". */
export function hostOf(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return 'your Git server';
  }
}
