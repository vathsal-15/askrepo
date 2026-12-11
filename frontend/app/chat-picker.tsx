import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Chat } from "../lib/chat-history";

export function ChatPicker({ chats, activeId, select, create, rename, remove, close }: {
  chats: Chat[];
  activeId?: string;
  select: (id: string) => void;
  create: () => void;
  rename: (id: string, title: string) => void;
  remove: (chat: Chat) => void;
  close: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [filter, setFilter] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [title, setTitle] = useState("");

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  const query = filter.trim().toLocaleLowerCase();
  const matches = chats.filter((chat) =>
    [chat.title, ...chat.turns.flatMap((turn) => [turn.question, turn.answer.answer])]
      .some((text) => text.toLocaleLowerCase().includes(query)),
  );

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing || !title.trim()) return;
    rename(editing, title.trim());
    setEditing(null);
  }

  return (
    <dialog ref={dialog} className="history-dialog chats-dialog" aria-labelledby="chat-picker-title"
      onCancel={(event) => { event.preventDefault(); close(); }}>
      <div className="feature-heading">
        <h2 id="chat-picker-title">Chats</h2>
        <button type="button" className="secondary-button" onClick={close}>Close</button>
      </div>
      <div className="feature-actions">
        <label className="sr-only" htmlFor="search-chats">Search chats</label>
        <input id="search-chats" className="feature-input" type="search" value={filter} autoFocus
          placeholder="Search chats" onChange={(event) => setFilter(event.target.value)} />
        <button type="button" className="secondary-button" onClick={create}>New chat</button>
      </div>
      {matches.length === 0 && <p>{query ? "No chats match your search." : "Your saved chats will appear here."}</p>}
      <ul className="saved-chats">
        {matches.map((chat) => (
          <li key={chat.id}>
            {editing === chat.id ? (
              <form className="feature-actions" onSubmit={save}>
                <label className="sr-only" htmlFor="chat-title">Chat name</label>
                <input id="chat-title" className="feature-input" value={title} maxLength={80} autoFocus
                  onChange={(event) => setTitle(event.target.value)} />
                <button className="secondary-button" disabled={!title.trim()}>Save</button>
                <button type="button" className="secondary-button" onClick={() => setEditing(null)}>Cancel</button>
              </form>
            ) : (
              <>
                <button type="button" className="saved-chat-name" aria-current={chat.id === activeId ? "true" : undefined}
                  onClick={() => select(chat.id)}>{chat.title}</button>
                <button type="button" className="secondary-button" aria-label={"Rename " + chat.title}
                  onClick={() => { setEditing(chat.id); setTitle(chat.title); }}>Rename</button>
                <button type="button" className="secondary-button" aria-label={"Delete " + chat.title}
                  onClick={() => remove(chat)}>Delete</button>
              </>
            )}
          </li>
        ))}
      </ul>
    </dialog>
  );
}
