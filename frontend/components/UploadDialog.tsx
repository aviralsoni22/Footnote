import { useRef, useState } from 'react';

import { Dialog } from '@/components/Dialog';
import { ApiError } from '@/lib/api';
import type { Account } from '@/types';

interface UploadDialogProps {
  me: Account;
  onUpload: (file: File, group: string, readers: string) => Promise<boolean>; // false if this exact file is already there
  onDone: (isNew: boolean) => void;
  onClose: () => void;
}

export function UploadDialog({ me, onUpload, onDone, onClose }: UploadDialogProps) {
  const picker = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [group, setGroup] = useState('');
  const [readers, setReaders] = useState(''); // who may read it until its pages are marked, if not all of the group
  const [isOver, setIsOver] = useState(false); // a file is being held over the drop area
  const [isSending, setIsSending] = useState(false);
  const [error, setError] = useState('');

  const pick = (picked: File | undefined) => {
    const isTooLarge = !!picked && picked.size > me.upload_megabytes * 1_000_000;
    if (picked && !isTooLarge) setFile(picked);
    setError(isTooLarge ? `That file is larger than ${me.upload_megabytes} MB.` : '');
  };

  const send = async (close: () => void) => {
    setIsSending(true);
    setError('');
    try {
      onDone(await onUpload(file!, group, readers));
      close();
    } catch (problem) {
      setError((problem as ApiError).message);
    }
    setIsSending(false);
  };

  return (
    <Dialog title="Upload a report" isBusy={isSending} onClose={onClose}>
      {(close) => (
        <>
          <input
            ref={picker}
            type="file"
            accept={Object.keys(me.file_types).join(',')}
            hidden
            onChange={(event) => pick(event.target.files?.[0])}
          />
          <button
            className={isOver ? 'drop over' : 'drop'}
            disabled={isSending}
            onClick={() => picker.current?.click()}
            onDragOver={(event) => { event.preventDefault(); setIsOver(true); }}
            onDragLeave={() => setIsOver(false)}
            onDrop={(event) => { event.preventDefault(); setIsOver(false); pick(event.dataTransfer.files[0]); }}
          >
            <strong>{file ? file.name : 'Drop a file here, or choose one'}</strong>
            {file ? 'Choose another file' : `${[...new Set(Object.values(me.file_types))].join(', ')}. Up to ${me.upload_megabytes} MB`}
          </button>

          {me.put_back_minutes > 0 && (
            <p className="small">
              <strong>This is a public demo, so do not upload anything private.</strong> Other visitors can read your file until the demo goes back to how it was, at most {me.put_back_minutes} minutes after the first change.
            </p>
          )}
          {me.chart_pages > 0 && (
            <p className="small">
              Charts are read in a PDF only, not in a Word file: up to {me.chart_pages} pages of them, for about ${me.chart_dollars} at most.
            </p>
          )}

          <fieldset disabled={isSending}>
            <legend>Who may see it?</legend>
            {me.groups.map((name) => (
              <label key={name} className="option">
                <input type="radio" name="group" checked={group === name} onChange={() => { setGroup(name); setReaders(''); }} />
                {name}
              </label>
            ))}
          </fieldset>
          <p className="small" aria-live="polite">{whoSees(group)}</p>
          {group && me.narrower_groups[group].length > 0 && (
            <label className="field">
              Does it have private pages?
              <select value={readers} disabled={isSending} onChange={(event) => setReaders(event.target.value)}>
                <option value="">No, all of it is for this group</option>
                {me.narrower_groups[group].map((name) => (
                  <option key={name} value={name}>Yes. Only {name} until marked</option>
                ))}
              </select>
            </label>
          )}
          {error && <p className="note" role="alert">{error}</p>}

          <div className="buttons">
            <button className="button outlined" disabled={isSending} onClick={close}>Cancel</button>
            <button className="button" disabled={!file || !group || isSending} onClick={() => send(close)}>
              {isSending ? 'Sending' : 'Upload'}
            </button>
          </div>
        </>
      )}
    </Dialog>
  );
}

function whoSees(group: string) {
  if (!group) return 'FootNote works out what the report is about, and for which period.';
  return `People in the group “${group}” will get answers from it. Nobody else will. If the same report is already loaded for another group, this will not replace it.`;
}
