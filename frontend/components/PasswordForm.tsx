import { useState, type FormEvent, type ReactNode } from 'react';

import { api, ApiError } from '@/lib/api';

interface PasswordFormProps {
  username: string;
  isTemporary: boolean; // the password they have now was made by an admin
  onDone: () => void;
  children?: ReactNode; // more buttons
}

export function PasswordForm({ username, isTemporary, onDone, children }: PasswordFormProps) {
  const [old, setOld] = useState('');
  const [wanted, setWanted] = useState('');
  const [isShown, setIsShown] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [error, setError] = useState('');
  const type = isShown ? 'text' : 'password';

  const send = async (event: FormEvent) => {
    event.preventDefault();
    setIsSending(true);
    setError('');
    try {
      await api.post('/password', { old, new: wanted });
      onDone();
    } catch (problem) {
      setError((problem as ApiError).message);
    }
    setIsSending(false);
  };

  return (
    <form className="signin" onSubmit={send}>
      {/* So that a password manager knows whose password this is. */}
      <input className="hidden" name="username" autoComplete="username" value={username} readOnly tabIndex={-1} aria-hidden="true" />
      <label className="field">
        {isTemporary ? 'Temporary password' : 'Password you have now'}
        <input
          type={type}
          autoComplete="current-password"
          required
          value={old}
          onChange={(event) => setOld(event.target.value)}
        />
      </label>
      <label className="field">
        New password
        <input
          type={type}
          autoComplete="new-password"
          aria-describedby="password-help"
          required
          value={wanted}
          onChange={(event) => setWanted(event.target.value)}
        />
      </label>
      <p className="small" id="password-help">Four or five words that do not belong together are strong, and easy to remember.</p>
      <label className="option">
        <input type="checkbox" checked={isShown} onChange={() => setIsShown(!isShown)} />
        Show both
      </label>
      {error && <p className="note" role="alert">{error}</p>}
      <div className="buttons">
        {children}
        <button className="button" disabled={isSending}>{isSending ? 'Saving' : 'Save my password'}</button>
      </div>
    </form>
  );
}
