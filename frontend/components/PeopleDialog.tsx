import { useCallback, useEffect, useState } from 'react';

import { ChangeList } from '@/components/ChangeList';
import { Dialog } from '@/components/Dialog';
import { PeopleTable } from '@/components/PeopleTable';
import { TypeList } from '@/components/TypeList';
import { api, ApiError } from '@/lib/api';
import type { Account, Office } from '@/types';

const TABS = ['People', 'Types', 'Changes'] as const;

export interface OfficePartProps {
  office: Office;
  isBusy: boolean;
  onSave: (change: () => Promise<void>) => Promise<boolean>; // whether it worked
}

// For an admin: who has which type, what each type may do and read, and what was changed.
export function PeopleDialog({ me, onClose }: { me: Account; onClose: () => void }) {
  const [office, setOffice] = useState<Office | null>(null);
  const [tab, setTab] = useState<(typeof TABS)[number]>('People');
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

  // Every change goes through here.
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

  return (
    <Dialog title="People and types" isWide isBusy={isBusy} onClose={onClose}>
      {(close) => (
        <>
          {me.put_back_minutes > 0 && (
            <p className="small">Try anything you like. This public demo goes back to how it was, at most {me.put_back_minutes} minutes after the first change.</p>
          )}
          <div className="tabs">
            {TABS.map((name) => (
              <button key={name} aria-pressed={tab === name} onClick={() => { setTab(name); setError(''); }}>{name}</button>
            ))}
          </div>
          {!office && !error && <p className="small">Loading the list</p>}
          {office && tab === 'People' && <PeopleTable me={me.username} office={office} isBusy={isBusy} onSave={save} />}
          {office && tab === 'Types' && <TypeList me={me.username} office={office} isBusy={isBusy} onSave={save} />}
          {office && tab === 'Changes' && <ChangeList changes={office.changes} />}
          {error && <p className="note" role="alert">{error}</p>}

          <div className="buttons">
            {me.is_demo && (
              <button
                className="button outlined"
                disabled={isBusy}
                title={me.put_back_minutes > 0 ? 'Deletes the people, types and reports that visitors added.' : 'Deletes the people and types you added. Reports stay.'}
                onClick={() => save(() => api.post('/demo/put-back'))}
              >
                Put the demo back as it was
              </button>
            )}
            <button className="button" onClick={close}>Close</button>
          </div>
        </>
      )}
    </Dialog>
  );
}
