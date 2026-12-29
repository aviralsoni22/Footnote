import { Steps } from '@/components/Steps';
import type { Asked } from '@/hooks/useAnswer';
import { ageOf, isSamePage, niceName, onePerPage, pageName, splitCitations, splitFigures, splitLead } from '@/lib/text';
import type { Answer, Example, Source } from '@/types';

interface AnswerCardProps {
  asked: Asked;
  answer: Answer;
  openSource: Source | undefined;
  otherExample: Example | undefined;
  onOpen: (source: Source) => void;
  onPick: (example: Example) => void;
  onAskAgain?: () => void; // for a saved answer
}

export function AnswerCard({ asked, answer, openSource, otherExample, onOpen, onPick, onAskAgain }: AnswerCardProps) {
  const [lead, rest] = answer.refused ? ['', answer.text] : splitLead(answer.text);
  const sums = answer.worked_out.map((result) => result.formula);
  // The sums are listed on their own, so the longer sentences about them are left out here.
  const steps = asked.steps.filter((step) => !step.startsWith('Calculated'));

  const text = (words: string) => (
    <AnswerText answer={{ ...answer, text: words }} openSource={openSource} onOpen={onOpen} />
  );

  return (
    <section className="answer">
      {answer.refused
        ? <h2 className="lead">Not found in the reports you chose.</h2>
        : <><h2 className="hidden">Answer</h2><p className="lead">{text(lead)}</p></>}
      {rest && <p className="rest">{text(rest)}</p>}

      {answer.proved.length > 0 && (
        <p className="checked">
          <svg viewBox="0 0 22 22" aria-hidden="true"><circle cx="11" cy="11" r="11" /><path d="M6.5 11.5l3 3 6-6.5" /></svg>
          Figures checked against the cited pages
        </p>
      )}

      {answer.reads_chart && (
        <p className="note">This answer reads a chart. Compare it with the picture of the page.</p>
      )}

      {answer.refused && (
        <div className="note">
          <p>No guess was made. Try another wording, or choose more reports.</p>
          {otherExample && (
            <button className="button outlined" onClick={() => onPick(otherExample)}>Try: {otherExample.title}</button>
          )}
        </div>
      )}

      {answer.partly_private && <p className="small">Some parts of these reports are not open to you.</p>}

      {answer.warnings.length > 0 && (
        <div className="note">
          <h3>Check this before you use it</h3>
          <ul>{answer.warnings.map((warning) => <li key={warning}>The answer {warning}.</li>)}</ul>
        </div>
      )}

      {steps.length + sums.length > 0 && (
        <div>
          <h3>How it got there</h3>
          <Steps steps={steps} sums={sums} />
        </div>
      )}

      {answer.saved_seconds_ago !== undefined && (
        <p className="saved">
          Saved answer from {ageOf(answer.saved_seconds_ago)}.
          {onAskAgain && <button className="plain" onClick={onAskAgain}>Ask again</button>}
        </p>
      )}

      <p className="small">
        {asked.seconds.toFixed(1)} seconds, {answer.cost === null ? 'cost unknown' : `$${answer.cost.toFixed(4)}`}
      </p>
    </section>
  );
}

interface AnswerTextProps {
  answer: Answer;
  openSource: Source | undefined;
  onOpen: (source: Source) => void;
}

function AnswerText({ answer, openSource, onOpen }: AnswerTextProps) {
  const pages = onePerPage(answer.sources);
  const parts = splitCitations(answer);

  return parts.map((part, i) => {
    if ('sources' in part) return null; // drawn with the words before it
    const next = parts[i + 1];
    const cited = next && 'sources' in next ? next.sources : [];

    // The last word stays on the same line as the page numbers after it.
    const pieces = splitFigures(part.text, answer.proved);
    const isMarked = pieces.length > 1 && !pieces.at(-1);
    const [, before, lastWord] = isMarked ? [] : pieces.at(-1)!.match(/^(.*?)(\S*)$/s)!;
    const start = cited.length ? pieces.slice(0, isMarked ? -2 : -1) : pieces;

    return (
      <span key={i}>
        {start.map((piece, p) => p % 2 ? <mark key={p}>{piece}</mark> : piece)}
        {cited.length > 0 && (
          <>
            {before}
            <span className="together">
              {isMarked ? <mark>{pieces.at(-2)}</mark> : lastWord}
              {cited.map((source) => (
                <button
                  key={source.id}
                  className="footnote"
                  aria-label={`Show ${pageName(source)} of ${niceName(source.subject)}`}
                  aria-pressed={openSource !== undefined && isSamePage(source, openSource)}
                  onClick={() => onOpen(source)}
                >
                  {pages.findIndex((page) => isSamePage(page, source)) + 1}
                </button>
              ))}
            </span>
          </>
        )}
      </span>
    );
  });
}
