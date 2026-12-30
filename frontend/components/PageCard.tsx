import { useEffect, useRef, useState } from 'react';

import { usePage } from '@/hooks/usePage';
import { isSamePage, niceName, onePerPage, pageName, reportKind, splitFigures, splitPage } from '@/lib/text';
import type { Source } from '@/types';

// A line of a text file that sets its words with spaces. They mean something only if each letter is as wide.
const COLUMNS = /^\s{2,}|\S(\s{3,}|\t)\S/;

interface PageCardProps {
  sources: Source[];
  source: Source;
  onOpen: (source: Source) => void;
}

export function PageCard({ sources, source, onOpen }: PageCardProps) {
  const { page, error } = usePage(source.report_id, source.page_index);
  const paper = useRef<HTMLDivElement>(null);
  const name = pageName(source);
  const [wantsPicture, setWantsPicture] = useState(source.kind === 'chart');
  useEffect(() => setWantsPicture(source.kind === 'chart'), [source]);
  const showsPicture = wantsPicture && !!page?.has_picture;

  // Bring the first figure into view inside the desk, without moving the whole window.
  useEffect(() => {
    const figure = paper.current?.querySelector('mark');
    if (paper.current && figure) {
      // In a wide table, sideways too, just to the right of the row's label.
      const table = figure.closest('.tablebox');
      const label = figure.closest('tr')?.firstElementChild;
      if (table && label && !label.contains(figure)) {
        const beyond = figure.getBoundingClientRect().right - table.getBoundingClientRect().right;
        if (beyond > 0) table.scrollLeft += figure.getBoundingClientRect().left - label.getBoundingClientRect().right - 12;
      }
      const distance = figure.getBoundingClientRect().top - paper.current.getBoundingClientRect().top;
      paper.current.scrollTop += distance - paper.current.clientHeight / 2;
    }
  }, [page, showsPicture]);

  const figuresIn = (passageId: string) =>
    sources.find((s) => s.id === passageId && isSamePage(s, source))?.figures ?? [];

  return (
    <section className="desk" aria-label="Cited place">
      <div className="tabs" role="group" aria-label="Places behind this answer">
        {onePerPage(sources).map((other, i) => (
          <button key={other.id} aria-pressed={isSamePage(other, source)} onClick={() => onOpen(other)}>
            <span className="footnote">{i + 1}</span>
            <span>{niceName(other.subject)}, {pageName(other)}</span>
          </button>
        ))}
      </div>

      {page?.has_picture && (
        <div className="views" role="group" aria-label="How to show the page">
          <button aria-pressed={!showsPicture} onClick={() => setWantsPicture(false)}>Text</button>
          <button aria-pressed={showsPicture} onClick={() => setWantsPicture(true)}>As printed</button>
        </div>
      )}

      {/* tabIndex lets a keyboard scroll the page, and each wide table */}
      <div className="paper" ref={paper} tabIndex={0} role="region" aria-label={`${showsPicture ? 'Picture' : 'Text'} of ${name}`}>
        {showsPicture && (
          <img
            className="scan"
            src={`/api/reports/${source.report_id}/pages/${source.page_index}/picture`}
            alt={`${name} as it is printed. Its words are under "Text".`}
          />
        )}
        {!showsPicture && <article className="sheet" key={`${source.report_id} ${source.page_index}`}>
          <header className="running">
            <span>{niceName(source.subject)}, {reportKind(source)}</span>
            <span>{name}</span>
          </header>
          {error && <p role="alert">{error}</p>}
          {!page && !error && <p>Opening it</p>}
          {page?.passages.map((passage) => (
            <Passage key={passage.id} text={passage.text} figures={figuresIn(passage.id)} />
          ))}
          <footer>{source.printed_page ?? (source.place ? '' : source.page_index)}</footer>
        </article>}
        <p className="small">
          {!showsPicture && 'The text of the report. Its layout is simplified here. '}
          {!source.place && (page?.has_picture || !source.printed_page) && `This is page ${source.page_index} of the file.`}
        </p>
      </div>
    </section>
  );
}

function Passage({ text, figures }: { text: string; figures: string[] }) {
  return splitPage(text).map((block, i) => {
    if ('text' in block) return <p key={i} className={COLUMNS.test(block.text) ? 'columns' : undefined}><Marked text={block.text} figures={figures} /></p>;

    const [head, ...rows] = block.rows;
    return (
      <div key={i} className="tablebox" tabIndex={0} role="group" aria-label="Table">
        <table>
          <thead><tr>{head.map((cell, c) => <th key={c} scope="col">{cell}</th>)}</tr></thead>
          <tbody>
            {rows.map(([label, ...cells], r) => (
              <tr key={r}>
                <th scope="row"><Marked text={label} figures={figures} /></th>
                {cells.map((cell, c) => <td key={c}><Marked text={cell} figures={figures} /></td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  });
}

function Marked({ text, figures }: { text: string; figures: string[] }) {
  return splitFigures(text, figures).map((piece, i) => i % 2 ? <mark key={i}>{piece}</mark> : piece);
}
