import type { AccessChange } from '@/types';

// The newest changes of access. Nobody can edit or delete them.
export function ChangeList({ changes }: { changes: AccessChange[] }) {
  if (!changes.length) return <p className="small">Nothing has been changed yet.</p>;
  return (
    <div className="tablebox">
      <table className="people">
        <thead><tr><th>Who or what</th><th>Before</th><th>After</th><th>By</th><th>When</th></tr></thead>
        <tbody>
          {changes.map((change) => (
            <tr key={change.at + change.what}>
              <th>{change.what}</th>
              <td>{change.before || 'new'}</td>
              <td>{change.after || 'deleted'}</td>
              <td>{change.who}</td>
              <td>{new Date(change.at).toLocaleString()}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
