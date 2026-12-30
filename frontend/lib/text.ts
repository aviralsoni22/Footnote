// Turns the server's plain text into pieces the page can draw.

import type { Answer, PageToMark, Report, Source } from '@/types';

export type AnswerPart = { text: string } | { sources: Source[] };
export type PageBlock = { text: string } | { rows: string[][] };

// One or more ids in brackets: a result such as R1, or a passage as the server names them.
const ID = '(?:R\\d+|[\\p{L}\\p{N}.]+-\\d+[\\p{L}\\p{N}]*-\\d+-\\d+)';
const LONG_ANSWER = 220; // characters
const SHORTEST_LEAD = 40;
const GAP = "[ \\u00a0\\u2009\\u202f'’]"; // what can part the thousands, besides a comma or a point
const CITATION = new RegExp(`\\s*\\[(${ID}(?:\\s*[,;]\\s*${ID})*)\\]`, 'gu');

// "Sales rose 5% [R1]." becomes the words, and the pages behind [R1].
export function splitCitations(answer: Answer): AnswerPart[] {
  const words = answer.text.replace(/^NOT FOUND:\s*/, '').replaceAll('**', '').replace(/^[-*] /gm, '• ');
  const parts: AnswerPart[] = [];
  let end = 0;

  for (const match of words.matchAll(CITATION)) {
    parts.push({ text: words.slice(end, match.index) });
    end = match.index + match[0].length;

    const cited = match[1].split(/\s*[,;]\s*/).flatMap((id) => {
      const calculation = answer.worked_out.find((result) => result.id === id);
      return calculation ? calculation.sources : [id];
    });
    parts.push({ sources: onePerPage(answer.sources.filter((source) => cited.includes(source.id))) });
  }
  return [...parts, { text: words.slice(end) }];
}

// A long answer opens with its first sentence in large type. A sentence ends at a full stop before a
// capital letter or a new line, and not too early, so that "Acme Inc. Services" stays whole.
export function splitLead(text: string): [string, string] {
  if (text.length <= LONG_ANSWER && !text.includes('\n')) return [text, ''];
  const end = text.slice(SHORTEST_LEAD).match(/(?<=[.!?:](?:\s*\[[^\]]*\])*)\s+(?=\p{Lu})|\n+/u);
  if (!end) return [text, ''];
  const at = SHORTEST_LEAD + end.index!;
  return [text.slice(0, at), text.slice(at).trim()];
}

export function onePerPage(sources: Source[]): Source[] {
  return sources.filter((source, i) => sources.findIndex((s) => isSamePage(s, source)) === i);
}

export function isSamePage(a: Source, b: Source): boolean {
  return a.report_id === b.report_id && a.page_index === b.page_index;
}

// Lines that start with "|" are table rows. The rest is ordinary text.
export function splitPage(text: string): PageBlock[] {
  const blocks: PageBlock[] = [];
  for (const line of text.split('\n')) {
    if (!line.startsWith('|')) {
      if (line.trim()) blocks.push({ text: line });
      continue;
    }
    if (/^[|\s-]+$/.test(line) && line.includes('---')) continue; // the rule under a heading

    const cells = line.replace(/^\||\|$/g, '').split('|').map((cell) => cell.trim());
    const last = blocks.at(-1);
    if (last && 'rows' in last) last.rows.push(cells);
    else blocks.push({ rows: [cells] });
  }
  return blocks;
}

// Cuts text around the figures. Every second piece is a figure: "in 2026, 5,200 units" with
// "5,200" gives ["in 2026, ", "5,200", " units"], and leaves 15,200 alone, and the 696 of 8 696. A "$"
// before it or a "%" after it belongs to the figure.
export function splitFigures(text: string, figures: string[]): string[] {
  if (!figures.length) return [text];
  const longestFirst = [...figures].sort((a, b) => b.length - a.length); // 8 696 before 8
  const either = longestFirst.map((figure) => figure.replaceAll('.', '\\.')).join('|');
  const start = `(?<![\\d.,]|(?<!\\d)\\d{1,3}${GAP}(?=\\d{3}(?!\\d)))`;
  const end = `(?!\\d|[.,]\\d|${GAP}\\d{3}(?!\\d))`;
  return text.split(new RegExp(`((?:\\p{Sc}\\s?)?${start}(?:${either})${end}(?:\\s?%)?)`, 'u'));
}

// Official reports often print names in capitals.
export function niceName(name: string): string {
  if (name !== name.toUpperCase()) return name;
  return name.toLowerCase().replace(/(?<![\p{L}'])\p{L}/gu, (letter) => letter.toUpperCase());
}

export function pageName(source: Pick<Source, 'printed_page' | 'page_index' | 'place'>): string {
  if (source.place) return source.place; // the file has no pages
  return source.printed_page ? `page ${source.printed_page}` : `sheet ${source.page_index}`;
}

// How long ago an answer was saved, such as "12 minutes ago".
export function ageOf(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 1) return 'less than a minute ago';
  const [count, unit] = minutes < 60 ? [minutes, 'minute'] : [Math.floor(minutes / 60), 'hour'];
  return `${count} ${unit}${count === 1 ? '' : 's'} ago`;
}

// The private pages of a report as runs, such as pages 12 to 15 for one group.
export function privateRanges(pages: PageToMark[], reportGroups: string[]) {
  const ranges: { from: string; to: string; readers: string }[] = [];
  pages.forEach((page, i) => {
    if (reportGroups.includes(page.readers)) return;
    const name = pageName(page);
    const goesOn = i > 0 && pages[i - 1].readers === page.readers;
    if (goesOn) ranges.at(-1)!.to = name;
    else ranges.push({ from: name, to: name, readers: page.readers });
  });
  return ranges;
}

export function reportKind(report: Pick<Report, 'report_type' | 'period'>): string {
  return [report.report_type, report.period].filter(Boolean).join(', '); // some give no period
}
