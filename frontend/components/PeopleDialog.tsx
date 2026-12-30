import { useCallback, useEffect, useState, type FormEvent } from 'react';

import { Dialog } from '@/components/Dialog';
import { api, ApiError } from '@/lib/api';
import type { Office, Person } from '@/types';

interface PeopleDialogProps {
  me: string;
  onClose: () => void;
}

// For an admin: the list of people, and a form to add or change one of them.
export function PeopleDialog({ me, onClose }: PeopleDialogProps) {
  const [office, setOffice] = useState<Office | null>(null);
  const [open, setOpen] = useState<Person | 'new' | null>(null);
  const [made, setMade] = useState<{ username: string; temporary_password: string } | null>(null);
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      setOffice(await api.get<Office>('/people'));
    } catch (problem) {
      setError((problem as ApiError).message);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  // Every change goes through here. Returns whether it worked.
  const save = async (change: () => Promise<void>) => {
    setIsBusy(true);
    setError('');
    try {
      await change();
      await load();
      return true;
    } catch (problem) {
      setError((problem as ApiError).message);
      return false;
    } finally {
      setIsBusy(false);
    }
  };

  const show = (person: Person | 'new' | null) => {
    setMade(null);
    setError('');
    setOpen(person);
  };

  return (
    <Dialog title="People" isBusy={isBusy} onClose={onClose}>
      {(close) => (
        <>
          {!office && !error && <p className="small">Loading the list</p>}
          {made && (
            <div className="made" role="status">
              <p>Give this temporary password to <strong>{made.username}</strong>. It is shown only now, and they choose their own when they sign in.</p>
              <code>{made.temporary_password}</code>
            </div>
          )}

          {office && !open && (
            <ul className="people">
              {office.people.map((person) => (
                <li key={person.username}>
                  <button onClick={() => show(person)}>
                    <strong>{person.username}</strong>
                    <span className="small">{aboutPerson(person)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {office && open && (
            <PersonForm
              key={open === 'new' ? '' : open.username}
              person={open === 'new' ? null : open}
              isMe={open !== 'new' && open.username === me}
              office={office}
              isBusy={isBusy}
              onBack={() => show(null)}
              onAdd={(wanted) => save(async () => {
                setMade(await api.post('/people', wanted));
                setOpen(null);
              })}
              onChange={(username, wanted) => save(async () => {
                await api.put(`/people/${encodeURIComponent(username)}`, wanted);
                setOpen(null);
              })}
              onNewPassword={(username) => save(async () => {
                setMade(await api.post(`/people/${encodeURIComponent(username)}/temporary-password`));
                setOpen(null);
              })}
            />
          )}
          {error && <p className="note" role="alert">{error}</p>}

          {!open && (
            <div className="buttons">
              <button className="button outlined" onClick={close}>Close</button>
              <button autoFocus={office !== null} className="button" disabled={!office} onClick={() => show('new')}>Add a person</button>
            </div>
          )}
        </>
      )}
    </Dialog>
  );
}

function aboutPerson(person: Person) {
  if (!person.active) return 'Switched off';
  const state = !person.has_password ? ', has no password' : person.must_change_password ? ', has not chosen a password' : '';
  return `${person.type}${state}`;
}

interface PersonFormProps {
  person: Person | null; // null for someone new
  isMe: boolean;
  office: Office;
  isBusy: boolean;
  onBack: () => void;
  onAdd: (wanted: { username: string; type: string }) => Promise<boolean>;
  onChange: (username: string, wanted: { type: string; active: boolean }) => Promise<boolean>;
  onNewPassword: (username: string) => Promise<boolean>;
}

function PersonForm({ person, isMe, office, isBusy, onBack, onAdd, onChange, onNewPassword }: PersonFormProps) {
  const [username, setUsername] = useState('');
  const [type, setType] = useState(person?.type ?? '');
  const [active, setActive] = useState(person?.active ?? true);

  const send = (event: FormEvent) => {
    event.preventDefault();
    if (person) onChange(person.username, { type, active });
    else onAdd({ username, type });
  };

  return (
    <form className="signin" onSubmit={send}>
      {person ? <h3>{person.username}{isMe && ' (you)'}</h3> : (
        <label className="field">
          Username, not an email
          <input autoFocus autoCapitalize="none" autoComplete="off" spellCheck={false} required value={username} onChange={(event) => setUsername(event.target.value)} />
        </label>
      )}
      <label className="field">
        Type: what they may do and read
        <select autoFocus={person !== null} required value={type} onChange={(event) => setType(event.target.value)}>
          <option value="" disabled>Choose a type</option>
          {office.types.map((kind) => (
            <option key={kind.name} value={kind.name}>{kind.name} ({kind.groups.join(', ') || 'no group'})</option>
          ))}
        </select>
      </label>
      {person && (
        <>
          <label className="option">
            <input type="checkbox" checked={active} onChange={() => setActive(!active)} />
            May sign in
          </label>
          {!isMe && (
            <button className="plain" type="button" disabled={isBusy} onClick={() => onNewPassword(person.username)}>
              Make a new temporary password
            </button>
          )}
          <p className="small">A change counts from the next click.</p>
        </>
      )}
      <div className="buttons">
        <button className="button outlined" type="button" disabled={isBusy} onClick={onBack}>Back</button>
        <button className="button" disabled={isBusy}>{isBusy ? 'Saving' : person ? 'Save' : 'Add'}</button>
      </div>
    </form>
  );
}
