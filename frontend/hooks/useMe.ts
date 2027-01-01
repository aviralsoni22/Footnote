import { useCallback, useEffect, useState } from 'react';

import { api, ApiError } from '@/lib/api';
import { IS_DEMO } from '@/lib/demo';
import type { Account } from '@/types';

// How long to keep asking a server that does not answer. Only the demo has one that sleeps.
const WAKING_MS = IS_DEMO ? 180_000 : 0;
const PAUSE_MS = 3_000;

// me is undefined until we know, and null when nobody is logged in.
export function useMe() {
  const [me, setMe] = useState<Account | null | undefined>(undefined);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setError('');
    const giveUpAt = Date.now() + WAKING_MS;
    while (true) {
      try {
        return setMe(await api.get<Account>('/me'));
      } catch (problem) {
        const { status, message } = problem as ApiError;
        if (status === 401) return setMe(null);

        const isAway = status === 0 || status >= 500;
        if (!isAway || Date.now() >= giveUpAt) return setError(message);
      }
      await new Promise((resolve) => setTimeout(resolve, PAUSE_MS));
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  // An admin may have changed what this person can do while the page was in the background.
  useEffect(() => {
    const look = () => { api.get<Account>('/me').then(setMe).catch(() => {}); };
    window.addEventListener('focus', look);
    return () => window.removeEventListener('focus', look);
  }, []);

  const signIn = async (username: string, password: string) => {
    await api.post('/sign-in', { username, password });
    await load();
  };

  const logOut = async () => {
    await api.post('/logout').catch(() => {}); // back to the first page even if the server is away
    setMe(null);
  };

  return { me, error, load, signIn, logOut };
}
