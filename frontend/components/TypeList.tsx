import { useState, type FormEvent } from 'react';

import type { OfficePartProps } from '@/components/PeopleDialog';
import { explainChange, RIGHTS } from '@/lib/access';
import { api } from '@/lib/api';
import type { Role, Type } from '@/types';

// The types under the role each has. A type says what its people may do and read.
export function TypeList({ me, office, isBusy, onSave }: OfficePartProps & { me: string }) {
  const [open, setOpen] = useState<Type | Role | null>(null); // a type to change, or a role to add one to

  if (open) {
    return <TypeForm me={me} open={open} office={office} isBusy={isBusy} onSave={onSave} onBack={() => setOpen(null)} />;
  }
  return (
    <>
      {office.roles.map((role) => (
        <section key={role.name} className="typesof">
          <h3>{role.name}</h3>
          <p className="small">May ask questions{RIGHTS.filter(({ key }) => role[key]).map(({ does }) => `, ${does}`).join('')}.</p>
          <ul>
            {office.types.filter((type) => type.role === role.name).map((type) => {
              const count = office.people.filter((person) => person.type === type.name).length;
              return (
                <li key={type.id}>
                  <button onClick={() => setOpen(type)}>
                    <strong>{type.name}</strong>
                    <span className="small">Reads {type.groups.join(', ') || 'nothing'}. {count === 1 ? '1 person' : `${count} people`}</span>
                  </button>
                </li>
              );
            })}
            <li><button className="new" onClick={() => setOpen(role)}>+ New type of {role.name}</button></li>
          </ul>
        </section>
      ))}
    </>
  );
}

interface TypeFormProps extends OfficePartProps {
  me: string;
  open: Type | Role;
  onBack: () => void;
}

function TypeForm({ me, open, office, isBusy, onSave, onBack }: TypeFormProps) {
  const type = 'groups' in open ? open : null;
  const [name, setName] = useState(type?.name ?? '');
  const [role, setRole] = useState(type?.role ?? open.name);
  const [groups, setGroups] = useState(type?.groups ?? []);
  const [newGroup, setNewGroup] = useState('');

  const people = office.people.filter((person) => person.type === type?.name).map((person) => person.username);
  const isMine = people.includes(me); // nobody changes their own access, and the server refuses it too
  const sentences = type ? explainChange(type, { role, groups }, office.roles) : [];

  const send = async (event: FormEvent) => {
    event.preventDefault();
    const wanted = { name, role, groups };
    if (await onSave(() => (type ? api.put(`/types/${type.id}`, wanted) : api.post('/types', wanted)))) onBack();
  };
  const remove = async () => {
    if (await onSave(() => api.delete(`/types/${type!.id}`))) onBack();
  };
  const toggle = (group: string) =>
    setGroups(groups.includes(group) ? groups.filter((other) => other !== group) : [...groups, group]);
  const addGroup = async () => {
    if (await onSave(() => api.post('/groups', { name: newGroup }))) setNewGroup('');
  };

  return (
    <form className="signin" onSubmit={send}>
      <label className="field">
        Name of the type
        <input autoFocus required maxLength={40} placeholder="Such as HR manager" value={name} onChange={(event) => setName(event.target.value)} />
      </label>
      <label className="field">
        Role: what they may do
        <select disabled={isMine} value={role} onChange={(event) => setRole(event.target.value)}>
          {office.roles.map((one) => <option key={one.name}>{one.name}</option>)}
        </select>
      </label>
      <fieldset>
        <legend>Groups: what they may read</legend>
        {office.groups.map((group) => (
          <label key={group} className="option">
            <input type="checkbox" disabled={isMine} checked={groups.includes(group)} onChange={() => toggle(group)} />
            {group}
          </label>
        ))}
      </fieldset>
      <div className="newgroup">
        <label className="field">
          Another group
          <input
            value={newGroup}
            onChange={(event) => setNewGroup(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); addGroup(); } }}
          />
        </label>
        <button className="button outlined" type="button" disabled={isBusy || !newGroup.trim()} onClick={addGroup}>Add group</button>
      </div>
      {isMine && <p className="small">This is your own type. Another admin has to change its role and groups.</p>}
      {sentences.length > 0 && (
        <p className="made" role="status">
          {people.length ? `For ${people.length === 1 ? '1 person' : `${people.length} people`} (${people.join(', ')}): ` : 'Nobody has this type yet. '}
          {sentences.join(' ')}
        </p>
      )}
      <div className="buttons">
        {type && <button className="button outlined" type="button" disabled={isBusy} onClick={remove}>Delete</button>}
        <button className="button outlined" type="button" disabled={isBusy} onClick={onBack}>Back</button>
        <button className="button" disabled={isBusy}>{type ? 'Save' : 'Add type'}</button>
      </div>
    </form>
  );
}
