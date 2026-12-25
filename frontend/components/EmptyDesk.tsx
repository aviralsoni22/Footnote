// What lies on the desk when there is no cited page: one that is still being looked for, or none.

export function WaitingPage() {
  return (
    <section className="desk" aria-hidden="true">
      <div className="sheet waiting">
        {[45, 92, 86, 96, 60, 90, 94, 72, 88, 40].map((width, i) => <i key={i} style={{ width: `${width}%` }} />)}
      </div>
    </section>
  );
}

export function NoPage({ why }: { why: string }) {
  return (
    <section className="desk">
      <div className="nopage">
        <span aria-hidden="true">?</span>
        <p>There is no page to show, because {why}.</p>
      </div>
    </section>
  );
}
