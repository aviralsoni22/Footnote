import { Logo } from '@/components/Logo';
import { Picture } from '@/components/Login';

// The free server of the demo sleeps when nobody uses it, and the first visitor has to wait until it is up.
export function Waking() {
  return (
    <main className="login waking">
      <div className="welcome">
        <Logo />
        <h1>The demo is waking up</h1>
        <p className="intro" role="status">
          This is a demo on a free server, which sleeps when nobody uses it. Please be patient: waking up can take a
          minute or two. Then the page opens by itself.
        </p>
        <span className="busy" aria-hidden="true" />
        <a className="story" href="/about">See how FootNote works while you wait</a>
      </div>

      <Picture />
    </main>
  );
}
