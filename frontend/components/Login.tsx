import { useEffect, useState } from 'react';

import { Logo } from '@/components/Logo';
import { SignInForm } from '@/components/SignInForm';
import { api } from '@/lib/api';
import { EXAMPLE } from '@/lib/example';
import type { DemoAccount } from '@/types';

interface LoginProps {
  onSignIn: (username: string, password: string) => Promise<void>;
}

export function Login({ onSignIn }: LoginProps) {
  const [accounts, setAccounts] = useState<DemoAccount[]>([]);

  // Only a demo has any. Without them the form still works.
  useEffect(() => { api.get<DemoAccount[]>('/demo-accounts').then(setAccounts).catch(() => {}); }, []);

  return (
    <main className="login">
      <div className="welcome">
        <Logo />
        <h1>Every number comes with its page</h1>
        <p className="intro">
          Ask your company reports a question. FootNote answers, and opens the page that proves it.
        </p>
        <a className="story" href="/about">See how FootNote works</a>

        <SignInForm accounts={accounts} onSignIn={onSignIn} />
      </div>

      <Picture />
    </main>
  );
}

export function Arrow() {
  return <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 10h12M11 5l5 5-5 5" /></svg>;
}

// What FootNote does, in one picture: an answer, and the page that proves it.
export function Picture() {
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
