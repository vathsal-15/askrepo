import { useEffect, useRef, useState } from "react";
import { checkFreshness, githubLink, type Freshness, type Repo } from "../lib/api";
import { errorMessage } from "./repository-list";

export function IndexDetails({ repo, refresh, working }: { repo: Repo; refresh: () => void; working: boolean }) {
  const request = useRef<AbortController | null>(null);
  const [status, setStatus] = useState<Freshness | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => () => request.current?.abort(), []);

  async function check() {
    const controller = new AbortController();
    request.current = controller;
    setChecking(true);
    setStatus(null);
    setError("");
    try {
      const result = await checkFreshness(repo.id, controller.signal);
      if (!controller.signal.aborted) setStatus(result);
    } catch (failure) {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    } finally {
      if (!controller.signal.aborted) setChecking(false);
    }
  }

  const commit = repo.head_sha && githubLink(repo.url + "/commit/" + repo.head_sha);
  return (
    <details className="index-details">
      <summary>Index details</summary>
      <div className="index-details-panel">
        <dl>
          <dt>Branch</dt><dd>{repo.default_branch || "Unknown"}</dd>
          <dt>Commit</dt>
          <dd>{commit ? <a href={commit} target="_blank" rel="noreferrer"><code>{repo.head_sha?.slice(0, 10)}</code></a> : "Unknown"}</dd>
          <dt>Last indexed</dt><dd>{repo.indexed_at ? new Date(repo.indexed_at).toLocaleString() : "Unknown"}</dd>
        </dl>
        <div className="feature-actions">
          <button type="button" className="secondary-button" disabled={checking} onClick={() => void check()}>
            {checking ? "Checking…" : "Check for updates"}
          </button>
          {status && !status.up_to_date && (
            <button type="button" className="secondary-button" disabled={working} onClick={refresh}>Reindex repository</button>
          )}
        </div>
        {status && <p role="status">{status.up_to_date ? "The default branch is up to date." :
          "GitHub has a different default-branch head at " + status.branch + " · " + status.latest_sha.slice(0, 10) + "."}</p>}
        {error && <p role="alert">{error}</p>}
      </div>
    </details>
  );
}
