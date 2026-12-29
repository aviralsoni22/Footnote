import { useState, type FormEvent } from 'react';

import { ApiError } from '@/lib/api';

interface SignInFormProps {
  onSignIn: (username: string, password: string) => Promise<void>;
}

export function SignInForm({ onSignIn }: SignInFormProps) {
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
      <p className="small">No account, or a forgotten password? Ask an admin in your office.</p>
    </form>
  );
}
