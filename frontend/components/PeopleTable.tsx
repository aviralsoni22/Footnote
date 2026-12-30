import { useState, type FormEvent } from 'react';

import type { OfficePartProps } from '@/components/PeopleDialog';
import { explainChange } from '@/lib/access';
import { api } from '@/lib/api';
import type { Person, Type } from '@/types';

// Everyone in one table. An admin changes somebody's type in the row.
export function PeopleTable({ me, office, isBusy, onSave }: OfficePartProps & { me: string }) {
  const [made, setMade] = useState<{ username: string; temporary_password: string } | null>(null);
  const [username, setUsername] = useState('');
  const [type, setType] = useState('');

  const add = async (event: FormEvent) => {
    event.preventDefault();
    const worked = await onSave(async () => setMade(await api.post('/people', { username, type })));
    if (worked) { setUsername(''); setType(''); }
  };

  return (
    <>
      {made && (
        <div className="made" role="status">
          <p>Give this temporary password to <strong>{made.username}</strong>. It is shown only now, and they choose their own when they sign in.</p>
          <code>{made.temporary_password}</code>
        </div>
      )}
      <div className="tablebox">
        <table className="people">
          <thead><tr><th>Name</th><th>Type</th><th>Role</th><th>Reads</th><th>On</th><th>Last login</th></tr></thead>
          <tbody>
            {office.people.map((person) => (
              <PersonRow
                key={`${person.username} ${person.type} ${person.active}`}
                person={person}
                isMe={person.username === me}
                office={office}
                isBusy={isBusy}
                onSave={onSave}
                onNewPassword={() => onSave(async () =>
                  setMade(await api.post(`/people/${encodeURIComponent(person.username)}/temporary-password`)))}
              />
            ))}
          </tbody>
        </table>
      </div>
      <form className="addrow" onSubmit={add}>
        <label className="field">
          Add a person: username, not an email
          <input autoCapitalize="none" autoComplete="off" spellCheck={false} required value={username} onChange={(event) => setUsername(event.target.value)} />
        </label>
        <label className="field">
          Type
          <TypeChoice types={office.types} value={type} onChange={setType} />
        </label>
        <button className="button outlined" disabled={isBusy}>Add</button>
      </form>
    </>
  );
}

function TypeChoice({ types, value, label, isOff, onChange }: {
  types: Type[]; value: string; label?: string; isOff?: boolean; onChange: (name: string) => void;
}) {
  return (
    <select aria-label={label} required disabled={isOff} value={value} onChange={(event) => onChange(event.target.value)}>
      <option value="" disabled>Choose a type</option>
      {[...new Set(types.map((type) => type.role))].map((role) => (
        <optgroup key={role} label={role}>
          {types.filter((type) => type.role === role).map((type) => <option key={type.id}>{type.name}</option>)}
        </optgroup>
      ))}
    </select>
  );
}

interface PersonRowProps extends OfficePartProps {
  person: Person;
  isMe: boolean;
  onNewPassword: () => void;
}

function PersonRow({ person, isMe, office, isBusy, onSave, onNewPassword }: PersonRowProps) {
  const [type, setType] = useState(person.type);
  const [active, setActive] = useState(person.active);

  const named = (name: string) => office.types.find((one) => one.name === name)!;
  const isChanged = type !== person.type || active !== person.active;
  const sentences = explainChange(named(person.type), named(type), office.roles);
  if (active !== person.active) sentences.unshift(active ? 'Can sign in again.' : 'Can no longer sign in, and is signed out now.');

  const save = () => onSave(() => api.put(`/people/${encodeURIComponent(person.username)}`, { type, active }));

  return (
    <>
      <tr>
        <th>{person.username}{isMe && ' (you)'}</th>
        <td><TypeChoice types={office.types} label={`Type of ${person.username}`} value={type} isOff={isMe} onChange={setType} /></td>
        <td>{named(type).role}</td>
        <td>{named(type).groups.join(', ') || 'Nothing'}</td>
        <td><input type="checkbox" aria-label={`${person.username} may sign in`} disabled={isMe} checked={active} onChange={() => setActive(!active)} /></td>
        <td>
          {person.last_login ? new Date(person.last_login).toLocaleDateString() : person.has_password ? 'Never' : 'Has no password'}
          {!isMe && <button className="plain" disabled={isBusy} onClick={onNewPassword}>New password</button>}
        </td>
      </tr>
      {isChanged && (
        <tr className="change">
          <td colSpan={6}>
            <p role="status"><strong>{person.username}</strong>: {sentences.join(' ') || 'What they can do and read stays the same.'}</p>
            <span className="buttons">
              <button className="button outlined" onClick={() => { setType(person.type); setActive(person.active); }}>Cancel</button>
              <button className="button" disabled={isBusy} onClick={save}>Save</button>
            </span>
          </td>
        </tr>
      )}
    </>
  );
}
