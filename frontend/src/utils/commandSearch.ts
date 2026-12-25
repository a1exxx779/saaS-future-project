/** Something the command palette finds: its name, and other words people may look for it by. */
export interface Searchable {
  label: string;
  keywords?: string;
}

const wordsOf = (text: string) => text.toLowerCase().split(/[\s\-_/.,:&]+/).filter(Boolean);

/** How well an entry fits what was typed: 0 is best, null is not at all. Every typed word has to be found somewhere. */
export function matchRank({ label, keywords = '' }: Searchable, query: string): number | null {
  const typed = query.trim().toLowerCase();
  const words = typed.split(/\s+/);
  const name = label.toLowerCase();
  if (name === typed) return 0;
  if (name.startsWith(typed)) return 1;
  const nameWords = wordsOf(label);
  if (words.every((word) => nameWords.some((w) => w.startsWith(word)))) return 2;
  if (words.every((word) => name.includes(word))) return 3;
  const allWords = [...nameWords, ...wordsOf(keywords)];
  if (words.every((word) => allWords.some((w) => w.startsWith(word)))) return 4;
  const all = `${name} ${keywords.toLowerCase()}`;
  return words.every((word) => all.includes(word)) ? 5 : null;
}

/** The entries that fit, best first; equally good ones keep their order. */
export function findMatches<T extends Searchable>(entries: T[], query: string): { entry: T; rank: number }[] {
  return entries
    .map((entry) => ({ entry, rank: matchRank(entry, query) }))
    .filter((match): match is { entry: T; rank: number } => match.rank !== null)
    .sort((a, b) => a.rank - b.rank);
}
