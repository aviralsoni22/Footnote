interface StepsProps {
  steps: string[];
  sums?: string[];
  isWorking?: boolean;
}

export function Steps({ steps, sums = [], isWorking = false }: StepsProps) {
  return (
    <ol className={isWorking ? 'steps live' : 'steps'}>
      {steps.map((step, i) => <li key={i}>{step}</li>)}
      {sums.map((sum, i) => <li key={`sum ${i}`}><span className="sum">{sum}</span></li>)}
      {isWorking && !steps.length && <li aria-hidden="true">&nbsp;</li>}
    </ol>
  );
}
