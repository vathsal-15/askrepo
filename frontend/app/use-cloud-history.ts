import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, workspaceRequest } from "../lib/api";
import type { ChatHistory, RepoChats } from "../lib/chat-history";

type Snapshot = { linked: boolean; revision: number; history: ChatHistory };

// The parent remounts this hook on every account change.
export function useCloudHistory(subject: string | undefined, onLinked: (linked: boolean) => void) {
  const [history, setHistory] = useState<ChatHistory>({});
  const [ready, setReady] = useState(false);
  const [notice, setNotice] = useState("");
  const [failed, setFailed] = useState(false);
  const revision = useRef(-1);
  const latest = useRef(history);
  const dirty = useRef(false);
  const busy = useRef(false);
  const controller = useRef(new AbortController());

  const sync = useCallback(async () => {
    const signal = controller.current.signal;
    if (!subject || busy.current || signal.aborted) return;
    busy.current = true;
    setFailed(false);
    try {
      if (!dirty.current) {
        const saved = await workspaceRequest<Snapshot>(subject, signal);
        if (signal.aborted) return;
        onLinked(!!saved.linked);
        // A local edit during this read must still use the old revision.
        if (!dirty.current && saved.revision > revision.current) {
          revision.current = saved.revision;
          latest.current = saved.history;
          setHistory(saved.history);
          setReady(true);
        }
      }
      while (dirty.current && !signal.aborted) {
        const snapshot = latest.current;
        const result = await workspaceRequest<{revision: number}>(subject, signal, {
          history: snapshot, revision: revision.current,
        });
        if (signal.aborted) return;
        revision.current = result.revision;
        dirty.current = latest.current !== snapshot;
      }
      setNotice("");
    } catch (error) {
      if (signal.aborted) return;
      const conflict = error instanceof ApiError && error.status === 409;
      setNotice(conflict ? "Chats changed on another device. Copy unsaved text before reloading." :
        error instanceof ApiError && error.status === 413 ? "Chat storage is full. Delete an older chat to sync." :
        dirty.current ? "Changes have not synced. Keep this tab open." : "Could not sync chats.");
      setFailed(!conflict);
    } finally {
      if (!signal.aborted) busy.current = false;
    }
  }, [subject, onLinked]);

  useEffect(() => {
    if (!subject) return;
    controller.current = new AbortController();
    busy.current = false;
    void sync();
    const refresh = () => { if (!dirty.current) void sync(); };
    const warn = (event: BeforeUnloadEvent) => {
      if (dirty.current) { event.preventDefault(); event.returnValue = true; }
    };
    window.addEventListener("focus", refresh);
    window.addEventListener("beforeunload", warn);
    return () => {
      controller.current.abort();
      window.removeEventListener("focus", refresh);
      window.removeEventListener("beforeunload", warn);
    };
  }, [subject, sync]);

  function updateHistory(id: number, update: (saved?: RepoChats) => RepoChats | undefined) {
    if (!subject || !ready) return;
    const next = { ...latest.current };
    const updated = update(next[id]);
    if (updated?.chats.length) next[id] = updated;
    else delete next[id];
    latest.current = next;
    dirty.current = true;
    setHistory(next);
    void sync();
  }
  return { history, updateHistory, ready, notice, retry: failed ? () => void sync() : null };
}
