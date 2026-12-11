import { useEffect, useState } from "react";
import { getFileHistory, githubLink, listFiles, type FileChange, type Filters } from "../lib/api";
import { errorMessage } from "./repository-list";

const formatDate = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" });

export function FileHistory({ repoId, ask, pinFile, canPin, pinnedPaths }: {
  repoId: number; ask: (question: string, filters: Filters) => void;
  pinFile: (path: string) => void; canPin: boolean; pinnedPaths: string[];
}) {
  const [query, setQuery] = useState("");
  const [paths, setPaths] = useState<string[]>([]);
  const [path, setPath] = useState("");
  const [changes, setChanges] = useState<FileChange[]>([]);
  const [offset, setOffset] = useState(0);
  const [next, setNext] = useState<number | null>(null);
  const [listError, setListError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [listLoading, setListLoading] = useState(true);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [listRetry, setListRetry] = useState(0);
  const [historyRetry, setHistoryRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setListError("");
      setListLoading(true);
      try {
        const results = await listFiles(repoId, query, controller.signal);
        if (!controller.signal.aborted) setPaths(results.map((item) => item.path));
      } catch (error) {
        if (!controller.signal.aborted) setListError(errorMessage(error));
      } finally {
        if (!controller.signal.aborted) setListLoading(false);
      }
    }, 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [repoId, query, listRetry]);

  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    setHistoryError("");
    setHistoryLoading(true);
    getFileHistory(repoId, path, offset, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setChanges((current) => offset ? [...current, ...result.changes] : result.changes);
        setNext(result.next_offset);
      })
      .catch((error) => {
        if (!controller.signal.aborted) setHistoryError(errorMessage(error));
      })
      .finally(() => {
        if (!controller.signal.aborted) setHistoryLoading(false);
      });
    return () => controller.abort();
  }, [repoId, path, offset, historyRetry]);

  return (
    <section className="file-history" aria-label="File history">
      <div className="file-browser">
        <label htmlFor="find-file">Find a file</label>
        <input id="find-file" type="search" value={query} onChange={(event) => setQuery(event.target.value)} maxLength={400} placeholder="Type a file name or path" />
        {listError && <p role="alert">{listError} <button className="secondary-button" onClick={() => setListRetry(listRetry + 1)}>Retry</button></p>}
        {!listError && !paths.length && <p role="status">{listLoading ? "Loading files…" : "No matching files."}</p>}
        <ul aria-label="Matching files">
          {paths.map((entry) => (
            <li key={entry}>
              <button
                type="button"
                aria-pressed={entry === path}
                onClick={() => {
                  if (entry === path) return;
                  setChanges([]);
                  setNext(null);
                  setOffset(0);
                  setHistoryLoading(true);
                  setPath(entry);
                }}
              >{entry}</button>
            </li>
          ))}
        </ul>
      </div>

      <div className="file-timeline">
        {!path && <p>Select a file to see its indexed changes.</p>}
        {path && (
          <>
            <h3>{path}</h3>
            <div className="file-actions">
              <button className="secondary-button" onClick={() => pinFile(path)} disabled={!canPin || pinnedPaths.includes(path)}>
                {pinnedPaths.includes(path) ? "File pinned" : "Pin file"}
              </button>
              <button className="secondary-button" onClick={() => ask("Explain what " + path + " does.", { path })}>
                Ask about this file
              </button>
              <button className="secondary-button" onClick={() => ask("What changed in " + path + "?", { path, kinds: ["commit"] })}>
                Ask about changes
              </button>
              <button className="secondary-button" onClick={() => ask("Who worked on this file?", { path, kinds: ["commit"] })}>
                Find contributors
              </button>
            </div>
            {historyError && <p role="alert">{historyError} <button className="secondary-button" onClick={() => setHistoryRetry(historyRetry + 1)}>Retry</button></p>}
            {!historyError && !changes.length && <p>{historyLoading ? "Loading history…" : "No indexed commits touch this path."}</p>}
            <ol>
              {changes.map((change) => (
                <li key={change.sha + ":" + change.path}>
                  <a href={githubLink(change.url)} target="_blank" rel="noreferrer">{change.message || change.sha.slice(0, 7)} ↗</a>
                  <p>
                    {change.author || "Unknown author"}
                    {change.date && " · " + formatDate.format(new Date(change.date))}
                    {change.change_type && " · " + change.change_type}
                    {change.additions !== null && " · +" + change.additions}
                    {change.deletions !== null && " / −" + change.deletions}
                  </p>
                  {change.previous_path && <p>{change.previous_path} → {change.path}</p>}
                </li>
              ))}
            </ol>
            {next !== null && <button className="secondary-button" onClick={() => setOffset(next)} disabled={historyLoading}>Load more commits</button>}
          </>
        )}
      </div>
    </section>
  );
}
