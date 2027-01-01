'use client';

import { useState } from 'react';

import { Login } from '@/components/Login';
import { Logo } from '@/components/Logo';
import { PasswordForm } from '@/components/PasswordForm';
import { Waking } from '@/components/Waking';
import { Workspace } from '@/components/Workspace';
import { useMe } from '@/hooks/useMe';
import { IS_DEMO } from '@/lib/demo';

export default function Home() {
  const { me, error, load, signIn, logOut } = useMe();
  // Kept here so the question stays when someone signs in as another person to compare what each one gets.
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
  if (me === undefined && IS_DEMO) return <Waking />;
  if (me === undefined) return <main className="login"><div className="welcome"><Logo /></div></main>;
  if (me === null) return <Login onSignIn={signIn} />;
  if (me.must_change_password) {
    return (
      <main className="login">
        <div className="welcome">
          <Logo />
          <h1>Choose your own password</h1>
          <p className="intro">The one you have was made by an admin, and works only for this step.</p>
          <PasswordForm username={me.username} isTemporary onDone={load}>
            <button className="button light" type="button" onClick={logOut}>Sign out</button>
          </PasswordForm>
        </div>
      </main>
    );
  }
  return <Workspace key={[me.type, me.role, ...me.groups].join()} me={me} draft={draft} onDraft={setDraft} onLeave={logOut} />;
}
