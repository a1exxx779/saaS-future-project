/** The server shows a saved secret only in part ("sk-p...abcd", "••••" or "****"). Such a text can't be used, only kept. */
export const isMasked = (value: string): boolean => /\.\.\.|••|\*{4}/.test(value);

/** What to send for a secret field: null leaves the saved one as it is. */
export const secretToSave = (value: string): string | null => (isMasked(value) ? null : value);
