import { useEffect, useRef, type ReactNode } from 'react';

interface DialogProps {
  title: string;
  isWide?: boolean;
  isBusy: boolean; // while busy, Escape does not close it
  onClose: () => void;
  children: (close: () => void) => ReactNode;
}

// The browser's own dialog keeps the keyboard inside it, closes on Escape, and gives the focus back.
export function Dialog({ title, isWide, isBusy, onClose, children }: DialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => { dialog.current?.showModal(); }, []);

  return (
    <dialog
      ref={dialog}
      className={isWide ? 'wide' : undefined}
      aria-labelledby="dialog-title"
      onCancel={(event) => { if (isBusy) event.preventDefault(); }}
      onClose={onClose}
    >
      <h2 id="dialog-title">{title}</h2>
      {children(() => dialog.current?.close())}
    </dialog>
  );
}
