import { useEffect, useState } from 'react';

import { Dialog } from '@/components/Dialog';
import { api, ApiError } from '@/lib/api';
import { pageName, privateRanges } from '@/lib/text';
import type { PageToMark, Report } from '@/types';

interface PrivateDialogProps {
  narrower: string[]; // the groups that would keep someone out
  report: Report;
  name: string;
  onSave: (firstPage: number, lastPage: number, group: string) => Promise<void>;
  onClose: () => void;
}

export function PrivateDialog({ narrower, report, name, onSave, onClose }: PrivateDialogProps) {
  const [pages, setPages] = useState<PageToMark[] | null>(null);
  const [first, setFirst] = useState(0); // positions in the list of pages
  const [last, setLast] = useState(0);
  const [group, setGroup] = useState('');
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    api.get<PageToMark[]>(`/reports/${report.id}/pages`)
      .then(setPages)
      .catch((problem: ApiError) => setError(problem.message));
  }, [report.id]);

  const sections = [...new Set(pages?.flatMap((page) => page.sections))];

  const pickSection = (section: string) => {
    if (!section) return;
    setFirst(pages!.findIndex((page) => page.sections.includes(section)));
    setLast(pages!.findLastIndex((page) => page.sections.includes(section)));
  };

  const save = async (close: () => void) => {
    setIsSaving(true);
    setError('');
    try {
      await onSave(pages![first].page_index, pages![last].page_index, group);
      close();
    } catch (problem) {
      setError((problem as ApiError).message);
    }
    setIsSaving(false);
  };

  const unit = pages?.[0]?.place ? 'parts' : 'pages'; // a file without pages is marked by its parts
  const pageOptions = pages?.map((page, i) => <option key={page.page_index} value={i}>{pageName(page)}</option>);

  return (
    <Dialog title={`Private ${unit} of ${name}`} isBusy={isSaving} onClose={onClose}>
      {(close) => (
        <>
          <p>Choose who may read some of the {unit}. The others still get answers from the rest. They are told that some {unit} are not open to them, but not which.</p>
          {!pages && !error && <p className="small">Reading the file</p>}

          {pages && pages.length > 0 && (
            <>
              <ul className="ranges">
                {privateRanges(pages, report.groups).map(({ from, to, readers }) => (
                  <li key={from}>{from}{to !== from && ` to ${to}`}: only {readers}</li>
                ))}
              </ul>
              <div className="range">
                {sections.length > 0 && (
                  <label className="field whole">
                    Section
                    <select defaultValue="" onChange={(event) => pickSection(event.target.value)}>
                      <option value="">Choose the {unit} below</option>
                      {sections.map((section) => <option key={section}>{section}</option>)}
                    </select>
                  </label>
                )}
                <label className="field">
                  From
                  <select
                    value={first}
                    onChange={(event) => {
                      setFirst(+event.target.value);
                      setLast(Math.max(last, +event.target.value));
                    }}
                  >
                    {pageOptions}
                  </select>
                </label>
                <label className="field">
                  To
                  <select
                    value={last}
                    onChange={(event) => {
                      setLast(+event.target.value);
                      setFirst(Math.min(first, +event.target.value));
                    }}
                  >
                    {pageOptions}
                  </select>
                </label>
              </div>
              <fieldset disabled={isSaving}>
                <legend>Who may read them?</legend>
                {[...narrower, report.groups[0]].map((name) => (
                  <label key={name} className="option">
                    <input type="radio" name="readers" checked={group === name} onChange={() => setGroup(name)} />
                    {narrower.includes(name) ? `Only ${name}` : 'All who see this report'}
                  </label>
                ))}
              </fieldset>
            </>
          )}
          {error && <p className="note" role="alert">{error}</p>}

          <div className="buttons">
            <button className="button outlined" disabled={isSaving} onClick={close}>Cancel</button>
            <button className="button" disabled={!pages?.length || !group || isSaving} onClick={() => save(close)}>
              {isSaving ? 'Saving' : 'Save'}
            </button>
          </div>
        </>
      )}
    </Dialog>
  );
}
