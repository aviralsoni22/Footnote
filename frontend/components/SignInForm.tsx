import { useState, type FormEvent } from 'react';

import { ApiError } from '@/lib/api';
import type { DemoAccount } from '@/types';

interface SignInFormProps {
  accounts: DemoAccount[]; // of a demo, for anyone to use
  onSignIn: (username: string, password: string) => Promise<void>;
}

export function SignInForm({ accounts, onSignIn }: SignInFormProps) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [isSending, setIsSending] = useState(false);
  const [error, setError] = useState('');

  const send = async (event: FormEvent) => {
    event.preventDefault();
    setIsSending(true);
    setError('');
    try {
      await onSignIn(username, password);
    } catch (problem) {
      setError((problem as ApiError).message);
      setIsSending(false);
    }
  };

  return (
    <form className="signin" onSubmit={send}>
      <h2>Sign in</h2>
      <label className="field">
        Username
        <input
          name="username"
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          required
          value={username}
          onChange={(event) => setUsername(event.target.value)}
        />
      </label>
      <label className="field">
        Password
        <input
          name="password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
      </label>
      {error && <p className="note" role="alert">{error}</p>}
      <button className="button" disabled={isSending}>{isSending ? 'Signing in' : 'Sign in'}</button>
      {accounts.length > 0 ? (
        <div className="accounts" role="group" aria-labelledby="demo-accounts">
          <p id="demo-accounts">Demo accounts</p>
          {accounts.map((account) => (
            <button
              key={account.username}
              type="button"
              aria-label={`Fill in ${account.username}, ${account.type}`}
              onClick={() => { setUsername(account.username); setPassword(account.password); setError(''); }}
            >
              <strong>{account.username}</strong>
              <span>{account.password}</span>
              <span>{account.type}</span>
            </button>
          ))}
          <p className="small">Click one to fill it in. Anyone can use them, so please do not add private files.</p>
        </div>
      ) : (
        <p className="small">No account, or a forgotten password? Ask an admin in your office.</p>
      )}
    </form>
  );
}
