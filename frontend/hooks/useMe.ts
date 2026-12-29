import { useCallback, useEffect, useState } from 'react';

import { api, ApiError } from '@/lib/api';
import type { Account } from '@/types';

// me is undefined until we know, and null when nobody is logged in.
export function useMe() {
  const [me, setMe] = useState<Account | null | undefined>(undefined);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      setMe(await api.get<Account>('/me'));
    } catch (problem) {
      if ((problem as ApiError).status === 401) setMe(null);
      else setError((problem as ApiError).message);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const logIn = async (username: string) => {
    await api.post('/login', { username });
    await load();
  };

  const signIn = async (username: string, password: string) => {
    await api.post('/sign-in', { username, password });
    await load();
  };

  const logOut = async () => {
    await api.post('/logout').catch(() => {}); // back to the first page even if the server is away
    setMe(null);
  };

  return { me, error, load, logIn, signIn, logOut };
}
