import { useRef, useState } from 'react';

import { Cover } from '@/components/Cover';
import { Dialog } from '@/components/Dialog';
import { Logo } from '@/components/Logo';
import { PasswordForm } from '@/components/PasswordForm';
import { PeopleDialog } from '@/components/PeopleDialog';
import { PrivateDialog } from '@/components/PrivateDialog';
import { UploadDialog } from '@/components/UploadDialog';
import type { useReports } from '@/hooks/useReports';
import { ApiError } from '@/lib/api';
import { niceName, reportKind } from '@/lib/text';
import type { Account, Report } from '@/types';

interface ReportListProps {
  library: ReturnType<typeof useReports>;
  me: Account;
  onLeave: () => void;
}

export function ReportList({ library, me, onLeave }: ReportListProps) {
  const { reports, readyCount, tickedIds } = library;
  const [find, setFind] = useState('');
  const [isOpen, setIsOpen] = useState(false); // only matters on a phone, where the list starts closed
  const [isUploading, setIsUploading] = useState(false);
  const [isChanging, setIsChanging] = useState(false); // their own password
  const [isManaging, setIsManaging] = useState(false); // the people of the office
  const [notice, setNotice] = useState('');
  const findBox = useRef<HTMLInputElement>(null);

  const wanted = find.toLowerCase().split(/\s+/);
  const listed = (reports ?? []).filter((report) => {
    const about = [nameOf(report), report.period, report.report_type, ...report.groups].join(' ').toLowerCase();
    return wanted.every((word) => about.includes(word));
  });

  const isReading = (reports ?? []).some((report) => report.state === 'Loading');

  // The top box ticks what the search found, or everything if there is no search.
  const listedIds = listed.filter((report) => report.state === 'Ready').map((report) => report.id);
  const listedTicked = listedIds.filter((id) => tickedIds.includes(id)).length;
  const areAllTicked = listedIds.length > 0 && listedTicked === listedIds.length;

  return (
    <aside className={isOpen ? 'reports open' : 'reports'}>
      <div className="brandbar">
        <Logo />
        <button className="phone" aria-expanded={isOpen} onClick={() => setIsOpen(!isOpen)}>
          {isOpen ? 'Close' : `${tickedIds.length} ${tickedIds.length === 1 ? 'report' : 'reports'}`}
        </button>
      </div>

      <div className="reportsbody">
        <div className="reportshead">
          <h2>Reports</h2>
          <span className="small">{tickedIds.length} of {readyCount} chosen</span>
        </div>

        {library.error && (
          <div className="note" role="alert">
            <p>{library.error}</p>
            <button className="button outlined" onClick={library.load}>Try again</button>
          </div>
        )}
        {!reports && !library.error && <p className="small">Loading the list</p>}
        {reports?.length === 0 && <p className="small">No reports are shared with you yet.</p>}

        {reports !== null && reports.length > 0 && (
          <>
            <label className="hidden" htmlFor="find">Find a report</label>
            <input
              id="find"
              ref={findBox}
              type="search"
              placeholder="Find a report"
              value={find}
              onChange={(event) => setFind(event.target.value)}
            />
            <label className="tick all">
              <span>{find.trim() ? `All ${listedIds.length} found` : 'All reports'}</span>
              <input
                type="checkbox"
                checked={areAllTicked}
                ref={(box) => { if (box) box.indeterminate = !areAllTicked && listedTicked > 0; }}
                disabled={!listedIds.length}
                onChange={() => library.tickAll(listedIds, !areAllTicked)}
              />
            </label>
            <ul>
              {listed.map((report) => (
                <ReportRow
                  key={report.id}
                  report={report}
                  isTicked={tickedIds.includes(report.id)}
                  me={me}
                  showsGroups={me.groups.length > 1}
                  onToggle={() => library.toggle(report.id)}
                  onMark={async (first, last, group) => {
                    await library.mark(report.id, first, last, group);
                    setNotice(`Saved who may read those pages: ${nameOf(report)}`);
                  }}
                  onRemove={async () => {
                    await library.remove(report.id);
                    // The button that had the focus is gone. Wait until the question has closed too.
                    setTimeout(() => findBox.current?.focus());
                  }}
                />
              ))}
              {!listed.length && <li className="small">No report with that name.</li>}
            </ul>
          </>
        )}

        <div className="reportsfoot">
          {me.may_manage_reports && (
            <button className="button light" onClick={() => { setNotice(''); setIsUploading(true); }}>
              Upload a report
            </button>
          )}
          {me.may_manage_people && (
            <button className="plain" onClick={() => setIsManaging(true)}>People and groups</button>
          )}
          <p className="small" role="status">
            {notice || (isReading && 'You can choose the new report once it has been read.')}
          </p>
          <div className="signedin">
            <span>Signed in as <strong>{me.is_demo ? me.role : me.username}</strong></span>
            {!me.is_demo && <button className="plain" onClick={() => setIsChanging(true)}>Change password</button>}
            <button className="plain" onClick={onLeave}>{me.is_demo ? 'Switch role' : 'Sign out'}</button>
          </div>
        </div>
      </div>

      {isUploading && (
        <UploadDialog
          me={me}
          onUpload={library.upload}
          onDone={(isNew) => setNotice(isNew ? '' : 'This exact file is already in the list.')}
          onClose={() => setIsUploading(false)}
        />
      )}
      {isManaging && <PeopleDialog me={me.username} onClose={() => setIsManaging(false)} />}
      {isChanging && (
        <Dialog title="Change your password" isBusy={false} onClose={() => setIsChanging(false)}>
          {(close) => (
            <PasswordForm
              username={me.username}
              isTemporary={false}
              onDone={() => { setNotice('Saved your new password. Other browsers have to sign in again.'); close(); }}
            >
              <button className="button outlined" type="button" onClick={close}>Cancel</button>
            </PasswordForm>
          )}
        </Dialog>
      )}
    </aside>
  );
}

interface ReportRowProps {
  report: Report;
  isTicked: boolean;
  me: Account;
  showsGroups: boolean;
  onToggle: () => void;
  onMark: (firstPage: number, lastPage: number, group: string) => Promise<void>;
  onRemove: () => Promise<void>;
}

function ReportRow({ report, isTicked, me, showsGroups, onToggle, onMark, onRemove }: ReportRowProps) {
  const [isAsking, setIsAsking] = useState(false);
  const [isMarking, setIsMarking] = useState(false);
  const name = nameOf(report);
  const narrower = report.groups.flatMap((group) => me.narrower_groups[group] ?? []);

  return (
    <li className={isTicked ? 'reportrow' : 'reportrow unticked'}>
      <label className="tick">
        <Cover reportId={report.id} isLoading={report.state === 'Loading'} />
        <span className="reportname">
          <span>{name}</span>
          <small className={report.state !== 'Loading' && report.note ? 'problem' : undefined}>
            {noteOf(report, showsGroups)}
          </small>
        </span>
        <input type="checkbox" checked={isTicked} disabled={report.state !== 'Ready'} onChange={onToggle} />
      </label>
      {me.may_manage_reports && report.state !== 'Loading' && (
        <span className="rowbuttons">
          {report.state === 'Ready' && narrower.length > 0 && (
            <button aria-label={`Private pages of ${name}`} title="Private pages" onClick={() => setIsMarking(true)}>
              <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 9h10v7H5zM7 9V7a3 3 0 0 1 6 0v2" /></svg>
            </button>
          )}
          <button aria-label={`Remove ${name}`} title="Remove" onClick={() => setIsAsking(true)}>
            <svg viewBox="0 0 20 20" aria-hidden="true"><path d="M6 6l8 8M14 6l-8 8" /></svg>
          </button>
        </span>
      )}

      {isMarking && (
        <PrivateDialog narrower={narrower} report={report} name={name} onSave={onMark} onClose={() => setIsMarking(false)} />
      )}
      {isAsking && <RemoveQuestion name={name} onRemove={onRemove} onClose={() => setIsAsking(false)} />}
    </li>
  );
}

interface RemoveQuestionProps {
  name: string;
  onRemove: () => Promise<void>;
  onClose: () => void;
}

function RemoveQuestion({ name, onRemove, onClose }: RemoveQuestionProps) {
  const [isRemoving, setIsRemoving] = useState(false);
  const [error, setError] = useState('');

  const remove = async () => {
    setIsRemoving(true);
    setError('');
    try {
      await onRemove();
    } catch (problem) {
      setError((problem as ApiError).message);
      setIsRemoving(false);
    }
  };

  return (
    <Dialog title={`Remove ${name}?`} isBusy={isRemoving} onClose={onClose}>
      {(close) => (
        <>
          <p>Everyone who can see it will lose it. To get it back, you would have to upload it again.</p>
          {error && <p className="note" role="alert">{error}</p>}
          {/* The first button gets the focus, so that Enter does not remove anything by accident. */}
          <div className="buttons">
            <button className="button outlined" onClick={close}>Keep</button>
            <button className="button danger" disabled={isRemoving} onClick={remove}>Remove</button>
          </div>
        </>
      )}
    </Dialog>
  );
}

function nameOf(report: Report) {
  return report.subject ? niceName(report.subject) : report.file_name;
}

function noteOf(report: Report, showsGroups: boolean) {
  if (report.state === 'Loading') return 'Reading the file';
  if (report.note) return report.note;

  const kind = reportKind(report);
  return showsGroups ? `${kind} · ${report.groups.join(', ')}` : kind;
}
