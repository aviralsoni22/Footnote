import assert from 'node:assert/strict';
import { test } from 'node:test';

import { coverOf } from './cover.ts';
import { ageOf, niceName, privateRanges, splitCitations, splitFigures, splitLead, splitPage } from './text.ts';

const source = (id: string, page_index: number) => ({
  id, page_index, report_id: 1, subject: 'Acme', period: '2026', report_type: '10-K', kind: 'text' as const,
  printed_page: page_index, figures: [],
});

const answer = (text: string) => ({
  text, refused: false, partly_private: false, reads_chart: false, warnings: [], proved: [], cost: 0,
  sources: [source('ACME-2026-3-1', 3), source('ACME-2026-3-2', 3), source('KO-2025A-4-1', 4)],
  worked_out: [{ id: 'R1', formula: '', notes: [], sources: ['ACME-2026-3-1', 'KO-2025A-4-1'] }],
});

const pagesOf = (text: string) =>
  splitCitations(answer(text)).map((part) => 'text' in part ? part.text : part.sources.map((s) => s.page_index));

test('citations become pages, one for each page', () => {
  assert.deepEqual(pagesOf('Up 5% [R1].'), ['Up 5%', [3, 4], '.']);
  assert.deepEqual(pagesOf('Up [ACME-2026-3-1, ACME-2026-3-2; KO-2025A-4-1]'), ['Up', [3, 4], '']);
  assert.deepEqual(pagesOf('Up [MADE-2026-9-9].'), ['Up', [], '.']);
  assert.deepEqual(pagesOf('NOT FOUND: **no** [sic] [2026] unit count.'), ['no [sic] [2026] unit count.']);
});

test('reports of any kind can be cited', () => {
  const cited = { ...answer('Up [KAWA.SÖHNE-2026Q2-4-1].'), sources: [source('KAWA.SÖHNE-2026Q2-4-1', 4)] };
  assert.equal(splitCitations(cited).length, 3);
});

test('the age of a saved answer is in words', () => {
  assert.deepEqual([5, 60, 750, 3599, 3600, 86_399].map(ageOf), [
    'less than a minute ago', '1 minute ago', '12 minutes ago', '59 minutes ago', '1 hour ago', '23 hours ago',
  ]);
});

test('only whole figures are highlighted', () => {
  assert.deepEqual(splitFigures('5,200, 15,200 and 5,200.5', ['5,200']), ['', '5,200', ', 15,200 and 5,200.5']);
  assert.deepEqual(splitFigures('$4.5%.', ['4.5']), ['', '$4.5%', '.']);
  assert.deepEqual(splitFigures('Marge 12,5 %', ['12,5']), ['Marge ', '12,5 %', '']);
  assert.deepEqual(splitFigures('8 696, 12 696 and 696', ['8 696', '696']), ['', '8 696', ', 12 696 and ', '696', '']);
  assert.deepEqual(splitFigures('In 2026 450 left', ['450']), ['In 2026 ', '450', ' left']);
  assert.deepEqual(splitFigures('none', []), ['none']);
});

test('a page is split into text and tables', () => {
  assert.deepEqual(splitPage('Title\n|  | 2026 |\n| --- | --- |\n| Sales | $5 |\nAfter'), [
    { text: 'Title' }, { rows: [['', '2026'], ['Sales', '$5']] }, { text: 'After' },
  ]);
});

test('names in capitals are made readable', () => {
  assert.equal(niceName('COCA COLA CO'), 'Coca Cola Co');
  assert.equal(niceName('Apple Inc.'), 'Apple Inc.');
  assert.equal(niceName('ÉNERGIE ÅRE'), 'Énergie Åre');
});

test('only a long answer is cut after its first sentence', () => {
  const first = 'Sales of Acme Inc. Services were $5.2 million in 2026 [ACME-2026-3-1].';
  assert.deepEqual(splitLead(first), [first, '']);
  assert.deepEqual(splitLead(`${first} ${'More. '.repeat(40)}`)[0], first);
  assert.deepEqual(splitLead('These are the figures that were asked for, by year:\n- 2026: 5\n- 2025: 4'), [
    'These are the figures that were asked for, by year:', '- 2026: 5\n- 2025: 4',
  ]);
});

test('private pages next to each other are shown as one range', () => {
  const page = (page_index: number, readers: string, printed_page: number | null = page_index) => (
    { page_index, printed_page, readers, sections: [] }
  );
  const pages = [page(1, 'Finance'), page(2, 'Leadership'), page(3, 'Leadership'), page(4, 'Finance'), page(5, 'Leadership', null)];
  assert.deepEqual(privateRanges(pages, ['Finance']), [
    { from: 'page 2', to: 'page 3', readers: 'Leadership' },
    { from: 'sheet 5', to: 'sheet 5', readers: 'Leadership' },
  ]);
  const lines = { ...page(2, 'Leadership', null), place: 'lines 61 to 118' }; // in a file without pages
  assert.deepEqual(privateRanges([lines], ['Finance']), [{ from: lines.place, to: lines.place, readers: 'Leadership' }]);
});

test('a report keeps its cover', () => {
  assert.equal(coverOf(7), coverOf(7));
  for (let id = 1; id < 50; id++) assert.match(coverOf(id), /^colour[0-6] pattern[0-5]$/);
});
