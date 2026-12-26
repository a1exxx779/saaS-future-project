/** "1 finding", "3 findings". */
export const count = (n: number, one: string, many: string): string => `${n} ${n === 1 ? one : many}`;
