import { useEffect, useState } from 'react';

import { Logo } from '@/components/Logo';
import { SignInForm } from '@/components/SignInForm';
import { api, ApiError } from '@/lib/api';
import { EXAMPLE } from '@/lib/example';
import type { DemoAccount } from '@/types';

interface LoginProps {
  onLogIn: (username: string) => Promise<void>;
  onSignIn: (username: string, password: string) => Promise<void>;
}

export function Login({ onLogIn, onSignIn }: LoginProps) {
  const [accounts, setAccounts] = useState<DemoAccount[] | null>(null);
  const [hasPasswords, setHasPasswords] = useState(false);
  const [error, setError] = useState('');
  const [entering, setEntering] = useState('');

  useEffect(() => {
    api.get<DemoAccount[]>('/demo-accounts')
      .then(setAccounts)
      .catch((problem: ApiError) => {
        if (problem.status === 404) setHasPasswords(true); // the role picker is off
        else setError(problem.message);
      });
  }, []);

  const enter = async (username: string) => {
    setEntering(username);
    setError('');
    try {
      await onLogIn(username);
    } catch (problem) {
      setError((problem as ApiError).message);
      setEntering('');
    }
  };

  const allGroups = [...new Set(accounts?.flatMap((account) => account.groups))];

  return (
    <main className="login">
      <div className="welcome">
        <Logo />
        <h1>Every number comes with its page</h1>
        <p className="intro">
          Ask your company reports a question. FootNote answers, and opens the page that proves it.
        </p>

        {hasPasswords && <SignInForm onSignIn={onSignIn} />}
        {accounts !== null && (
          <section>
            <h2>Choose a role to enter the demo</h2>
            {accounts.map((account) => (
              <button
                key={account.username}
                className="role"
                disabled={entering !== ''}
                onClick={() => enter(account.username)}
              >
                <span className="spines" aria-hidden="true">
                  {allGroups.map((group) => (
                    <i key={group} className={account.groups.includes(group) ? 'open' : undefined} />
                  ))}
                </span>
                <span>
                  <strong>{account.role}</strong>
                  {whatTheyDo(account)} Sees reports for {account.groups.join(', ')}.
                </span>
                <span className="go"><Arrow /></span>
              </button>
            ))}
            <p className="small">The demo has no passwords, so please do not add private files.</p>
          </section>
        )}
        {error && <p className="note" role="alert">{error}</p>}
      </div>

      <Picture />
    </main>
  );
}

export function Arrow() {
  return <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 10h12M11 5l5 5-5 5" /></svg>;
}

function whatTheyDo(account: DemoAccount) {
  return account.may_manage_reports ? 'Asks questions, adds and removes reports.' : 'Asks questions.';
}

// What FootNote does, in one picture: an answer, and the page that proves it.
function Picture() {
  return (
    <div className="picture" aria-hidden="true">
      <span className="cover colour1 pattern4" />
      <span className="cover colour0 pattern0" />
      <span className="cover colour2 pattern2" />
      <div className="sheet">
        <div className="running"><span>{EXAMPLE.report}</span><span>Page {EXAMPLE.page}</span></div>
        <h2>{EXAMPLE.title}</h2>
        <table>
          <thead><tr><th />{EXAMPLE.periods.map((period) => <th key={period}>{period}</th>)}</tr></thead>
          <tbody>
            {EXAMPLE.rows.map(({ label, figures: [now, before], isProof }) => (
              <tr key={label}>
                <th>{label}</th>
                <td>{isProof ? <mark>{now}</mark> : now}</td>
                <td>{before}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="speech">{EXAMPLE.answer} <span className="footnote">1</span></p>
    </div>
  );
}
