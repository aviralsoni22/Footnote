import { useState } from 'react';

import { AnswerCard } from '@/components/AnswerCard';
import { NoPage, WaitingPage } from '@/components/EmptyDesk';
import { PageCard } from '@/components/PageCard';
import { QuestionForm } from '@/components/QuestionForm';
import { ReportList } from '@/components/ReportList';
import { Steps } from '@/components/Steps';
import { useAnswer } from '@/hooks/useAnswer';
import { useReports } from '@/hooks/useReports';
import type { Account, Example, Source } from '@/types';

interface WorkspaceProps {
  me: Account;
  draft: string;
  onDraft: (draft: string) => void;
  onLeave: () => void;
}

export function Workspace({ me, draft, onDraft, onLeave }: WorkspaceProps) {
  const library = useReports();
  const { asked, isWorking, ask, clear } = useAnswer();
  const [severalSteps, setSeveralSteps] = useState(false);
  const [openSource, setOpenSource] = useState<Source | null>(null);

  const start = (question: string, withSteps: boolean, askAgain = false) => {
    if (isWorking || !question.trim() || !library.tickedIds.length) return;
    setOpenSource(null);
    ask(question.trim(), library.tickedIds, withSteps, askAgain);
  };

  const pickExample = (example: Example) => {
    onDraft(example.question);
    setSeveralSteps(example.several_steps);
    start(example.question, example.several_steps);
  };

  // On a phone the page lies below the answer, so a tapped citation has to bring it into view.
  const openCited = (source: Source) => {
    setOpenSource(source);
    document.querySelector('.desk')?.scrollIntoView({ block: 'nearest' });
  };

  const startOver = () => {
    clear();
    onDraft('');
    document.getElementById('question')?.focus();
  };

  const hasChanged = asked !== null && !isWorking && !isSameChoice(asked.reportIds, library.tickedIds);
  const isPaused = asked !== null && !asked.mayRetry; // the budget is used up
  const otherExample = library.examples.find((example) =>
    library.tickedIds.includes(example.report_id) && example.question !== asked?.question);
  const shownSource = openSource ?? asked?.answer?.sources[0];

  return (
    <div className="workspace">
      <ReportList library={library} me={me} onLeave={onLeave} />

      <main>
        <QuestionForm
          draft={draft}
          severalSteps={severalSteps}
          examples={library.examples}
          chosenIds={library.tickedIds}
          isFirst={asked === null}
          isWorking={isWorking}
          onDraft={onDraft}
          onSeveralSteps={setSeveralSteps}
          onAsk={() => start(draft, severalSteps)}
          onPick={pickExample}
          onStartOver={startOver}
        />

        {hasChanged && (
          <section className="changed">
            <span>You changed the reports. This answer still uses the earlier choice.</span>
            <button
              className="button"
              disabled={!library.tickedIds.length}
              onClick={() => start(asked.question, asked.severalSteps)}
            >
              Ask again
            </button>
          </section>
        )}

        <div className={isPaused ? 'split paused' : asked ? 'split' : undefined}>
          {/* One live region that never goes away, so screen readers hear each step and the answer. */}
          <div className="reading" aria-live="polite">
            {asked && isWorking && (
              <section className="answer">
                <h2 className="lead">Looking for the page that proves it…</h2>
                <Steps steps={asked.steps} isWorking />
              </section>
            )}

            {asked?.error && (
              <section className="answer">
                <h2 className="lead">{asked.mayRetry ? 'There is no answer this time.' : 'Questions are taking a break.'}</h2>
                {asked.mayRetry
                  ? (
                    <div className="note">
                      <p>{asked.error}</p>
                      <button className="button outlined" onClick={() => start(asked.question, asked.severalSteps)}>
                        Try again
                      </button>
                    </div>
                  )
                  : <p className="rest">{asked.error}</p>}
              </section>
            )}

            {asked?.answer && (
              <AnswerCard
                asked={asked}
                answer={asked.answer}
                openSource={shownSource}
                otherExample={otherExample}
                onOpen={openCited}
                onPick={pickExample}
                onAskAgain={hasChanged ? undefined : () => start(asked.question, asked.severalSteps, true)}
              />
            )}
          </div>

          {isWorking && <WaitingPage />}
          {asked?.error && asked.mayRetry && <NoPage why="there is no answer yet" />}
          {asked?.answer && shownSource && (
            <PageCard sources={asked.answer.sources} source={shownSource} onOpen={setOpenSource} />
          )}
          {asked?.answer && !shownSource && (
            <NoPage why={asked.answer.refused ? 'no page answers this' : 'the answer names none'} />
          )}
        </div>
      </main>
    </div>
  );
}

function isSameChoice(a: number[], b: number[]) {
  return a.length === b.length && a.every((id) => b.includes(id));
}
