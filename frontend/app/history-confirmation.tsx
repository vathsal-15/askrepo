import { useEffect, useRef, type FormEvent } from "react";
import type { Repo } from "../lib/api";

export type HistoryAction =
  | { kind: "clear"; repo: Repo; chat: { id: string; title: string } }
  | { kind: "remove"; repo: Repo };

interface Props {
  action: HistoryAction;
  busy: boolean;
  error: string;
  close: () => void;
  confirm: () => void;
}

export function HistoryConfirmation({ action, busy, error, close, confirm }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const removing = action.kind === "remove";
  const name = action.repo.owner + "/" + action.repo.name;

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!busy) confirm();
  }

  return (
    <dialog
      ref={dialog}
      className="history-dialog"
      aria-labelledby="history-dialog-title"
      aria-describedby="history-dialog-description"
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) close();
      }}
    >
      <form onSubmit={submit} aria-busy={busy}>
        <h2 id="history-dialog-title">{removing ? "Remove repository?" : "Delete this chat?"}</h2>
        <p id="history-dialog-description">
          {removing ? (
            <>Delete the AskRepo index and all of this browser’s chats for <strong>{name}</strong>. You can index the repository again later.</>
          ) : (
            <>Delete <strong>{action.chat.title}</strong> and its pinned context from this browser's chats for <strong>{name}</strong>.</>
          )}
        </p>
        {error && <p className="history-dialog-error" role="alert">{error}</p>}
        <div className="history-dialog-buttons">
          <button className="secondary-button" type="button" onClick={close} disabled={busy}>Cancel</button>
          <button className="history-confirm" disabled={busy} type="submit">
            {busy ? "Removing…" : removing ? "Remove repository" : "Delete chat"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
