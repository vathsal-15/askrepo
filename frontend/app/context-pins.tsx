import { useState, type FormEvent } from "react";
import { MAX_CONTEXT_PINS, type ContextPin } from "../lib/api";
import type { Pin } from "../lib/chat-history";

export function ContextPins({ pins, add, remove }: {
  pins: Pin[];
  add: (pin: ContextPin) => void;
  remove: (id: string) => void;
}) {
  const [note, setNote] = useState("");
  const [editing, setEditing] = useState(false);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!note.trim() || pins.length >= MAX_CONTEXT_PINS) return;
    const text = note.trim();
    add({ kind: "note", title: text.slice(0, 44), text });
    setNote("");
    setEditing(false);
  }

  return (
    <section className="context-pins" aria-label="Pinned context">
      <div className="pin-summary">
        <strong>Pinned context <small>{pins.length}/{MAX_CONTEXT_PINS}</small></strong>
        <button type="button" className="text-action" onClick={() => setEditing(!editing)}
          disabled={pins.length >= MAX_CONTEXT_PINS} aria-expanded={editing}>Add note</button>
      </div>
      {pins.length > 0 && (
        <ul className="pin-items">
          {pins.map((pin) => (
            <li key={pin.id} title={pin.text || pin.title}>
              <span>{pin.kind === "file" ? "File" : pin.kind === "answer" ? "Answer" : "Note"}</span>
              <strong>{pin.title}</strong>
              <button type="button" aria-label={"Unpin " + pin.title} onClick={() => remove(pin.id)}>×</button>
            </li>
          ))}
        </ul>
      )}
      {editing && (
        <form className="feature-actions pin-note" onSubmit={submit}>
          <label className="sr-only" htmlFor="context-note">Note to remember</label>
          <input id="context-note" className="feature-input" value={note} autoFocus maxLength={720}
            placeholder="What should AskRepo remember?" onChange={(event) => setNote(event.target.value)} />
          <button className="secondary-button" disabled={!note.trim() || pins.length >= MAX_CONTEXT_PINS}>Pin note</button>
          <button className="text-action" type="button" onClick={() => setEditing(false)}>Cancel</button>
        </form>
      )}
    </section>
  );
}
