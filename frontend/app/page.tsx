'use client';

import { useState } from 'react';

import { Login } from '@/components/Login';
import { Logo } from '@/components/Logo';
import { Workspace } from '@/components/Workspace';
import { useMe } from '@/hooks/useMe';

export default function Home() {
  const { me, error, load, logIn, logOut } = useMe();
  // Kept here so the question stays when someone switches role to compare what each one gets.
  const [draft, setDraft] = useState('');

  if (error) {
    return (
      <main className="login">
        <div className="welcome">
          <Logo />
          <p className="intro" role="alert">{error}</p>
          <button className="button light" onClick={load}>Try again</button>
        </div>
      </main>
    );
  }
  if (me === undefined) return <main className="login"><div className="welcome"><Logo /></div></main>;
  if (me === null) return <Login onLogIn={logIn} />;
  return <Workspace me={me} draft={draft} onDraft={setDraft} onLeave={logOut} />;
}
