import { useState } from 'react';

import { ApiError, ask as askServer } from '@/lib/api';
import type { Answer } from '@/types';

export interface Asked {
  question: string;
  severalSteps: boolean;
  reportIds: number[];
  steps: string[];
  answer: Answer | null;
  error: string;
  mayRetry: boolean;
  seconds: number;
}

export function useAnswer() {
  const [asked, setAsked] = useState<Asked | null>(null);
  const isWorking = asked !== null && !asked.answer && !asked.error;

  const ask = async (question: string, reportIds: number[], severalSteps: boolean, askAgain: boolean) => {
    const startedMs = performance.now();
    const update = (changes: Partial<Asked>) => {
      const seconds = (performance.now() - startedMs) / 1000;
      setAsked((now) => now && { ...now, ...changes, seconds });
    };
    setAsked({
      question, severalSteps, reportIds,
      steps: [], answer: null, error: '', mayRetry: true, seconds: 0,
    });

    try {
      const steps: string[] = [];
      for await (const event of askServer(question, reportIds, severalSteps, askAgain)) {
        if ('step' in event) {
          steps.push(event.step);
          update({ steps: [...steps] });
        }
        if ('answer' in event) return update({ answer: event.answer });
        if ('error' in event) return update({ error: event.error });
      }
      update({ error: 'The connection was lost before the answer arrived. Please ask again.' });
    } catch (problem) {
      const isApiError = problem instanceof ApiError;
      update({
        error: isApiError ? problem.message : 'The connection was lost. Please ask again.',
        mayRetry: !isApiError || problem.status !== 429, // the day's budget will not come back
      });
    }
  };

  return { asked, isWorking, ask, clear: () => setAsked(null) };
}
