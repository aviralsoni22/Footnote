// Gives each report its own cover, from its id alone, so that it looks the same every time.
// The colours and patterns are in globals.css.

const COLOURS = 7;
const PATTERNS = 6;

export function coverOf(reportId: number): string {
  let hash = 2166136261;
  for (const letter of String(reportId)) hash = Math.imul(hash ^ letter.charCodeAt(0), 16777619);
  hash = Math.imul(hash ^ (hash >>> 15), 2246822507);
  hash = (hash ^ (hash >>> 13)) >>> 0;
  return `colour${hash % COLOURS} pattern${(hash >>> 5) % PATTERNS}`;
}
