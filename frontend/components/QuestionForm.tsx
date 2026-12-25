import { Cover } from '@/components/Cover';
import { Arrow } from '@/components/Login';
import type { Example } from '@/types';

const MOST_COVERS = 6;

interface QuestionFormProps {
  draft: string;
  severalSteps: boolean;
  examples: Example[];
  chosenIds: number[];
  isFirst: boolean; // nothing asked yet, so the question has the screen to itself
  isWorking: boolean;
  onDraft: (draft: string) => void;
  onSeveralSteps: (severalSteps: boolean) => void;
  onAsk: () => void;
  onPick: (example: Example) => void;
  onStartOver: () => void;
}

export function QuestionForm({
  draft, severalSteps, examples, chosenIds, isFirst, isWorking,
  onDraft, onSeveralSteps, onAsk, onPick, onStartOver,
}: QuestionFormProps) {
  return (
    <form
      className={isFirst ? 'question first' : 'question'}
      onSubmit={(event) => { event.preventDefault(); onAsk(); }}
    >
      <h1 className={isFirst ? undefined : 'hidden'}>What do you want to know?</h1>
      <div className="askbox">
        <label className="hidden" htmlFor="question">Your question</label>
        <input
          id="question"
          type="text"
          autoComplete="off"
          placeholder="Ask in your own words"
          value={draft}
          onChange={(event) => onDraft(event.target.value)}
        />
        <button className="button" disabled={isWorking || !draft.trim() || !chosenIds.length}>
          {isWorking ? 'Working' : <>Ask <Arrow /></>}
        </button>
      </div>

      <div className="choices">
        {!chosenIds.length && <p role="alert">Choose at least one report. Nothing is searched until you do.</p>}
        {isFirst && chosenIds.length > 0 && (
          <p>
            <span className="fan" aria-hidden="true">
              {chosenIds.slice(0, MOST_COVERS).map((id) => <Cover key={id} reportId={id} />)}
              {chosenIds.length > MOST_COVERS && <span>+{chosenIds.length - MOST_COVERS}</span>}
            </span>
            Searching only the {chosenIds.length === 1 ? 'report' : `${chosenIds.length} reports`} you chose
          </p>
        )}
        <label className="tick">
          <input
            type="checkbox"
            checked={severalSteps}
            onChange={(event) => onSeveralSteps(event.target.checked)}
          />
          <span title="Slower, for questions that combine figures">Work in several steps</span>
        </label>
        {!isFirst && !isWorking && (
          <button type="button" className="plain" onClick={onStartOver}>New question</button>
        )}
      </div>

      {isFirst && examples.length > 0 && (
        <div className="examples" role="group" aria-label="Example questions">
          {examples.map((example) => (
            <button
              key={example.question}
              type="button"
              disabled={!chosenIds.length}
              onClick={() => onPick(example)}
            >
              <Cover reportId={example.report_id} />
              <span>{example.question}</span>
            </button>
          ))}
        </div>
      )}
    </form>
  );
}
