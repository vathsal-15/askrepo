import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, githubLink, type Job, type Repo } from "../lib/api";
import type { HistoryAction } from "./history-confirmation";

interface Props {
  signedIn: boolean;
  login: () => void;
  close: () => void;
  repos: Repo[];
  selected: Repo | undefined;
  select: (id: number) => void;
  url: string;
  setUrl: (url: string) => void;
  submit: (event: FormEvent<HTMLFormElement>) => void;
  working: boolean;
  job: Job | null;
  error: string;
  listError: string;
  retryList: () => void;
  currentChat?: { id: string; title: string };
  historyNotice: string;
  requestHistoryAction: (action: HistoryAction) => void;
}

export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
}

export function RepositoryList(props: Props) {
  const {
    repos, selected, select, url, setUrl, submit, working, job, error, listError, retryList,
    currentChat, historyNotice, requestHistoryAction,
  } = props;
  const [openOptions, setOpenOptions] = useState<number | null>(null);
  const optionsGroup = useRef<HTMLDivElement>(null);
  const optionsTrigger = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (openOptions === null) return;
    function closeOutside(event: PointerEvent) {
      if (event.target instanceof Node && !optionsGroup.current?.contains(event.target)) setOpenOptions(null);
    }
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      event.preventDefault();
      setOpenOptions(null);
      optionsTrigger.current?.focus();
    }
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOutside);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [openOptions]);

  const percent = Math.min(100, Math.max(0, job?.progress_percent ?? (job?.status === "done" ? 100 : 0)));
  const status = job?.status ?? (error && !working ? "failed" : "queued");
  const statusLabels = { queued: "Queued", running: "Indexing repository", done: "Index ready", failed: "Indexing failed" };
  return (
    <aside className="repositories">
      <header className="brand">
        <button type="button" className="drawer-close" onClick={props.close} aria-label="Close repository navigation">×</button>
        <span className="brand-mark" aria-hidden="true">&gt;_</span>
        <div>
          <h1>AskRepo</h1>
          <p>Explore GitHub repositories</p>
        </div>
      </header>

      {props.signedIn ? <form className="index-form" onSubmit={submit}>
        <label htmlFor="repo-url">GitHub repository URL</label>
        <input
          id="repo-url"
          placeholder="github.com/owner/repo"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          maxLength={200}
          required
        />
        <button className="index-button" disabled={working || !url.trim()}>Index repository</button>
      </form> : <button className="index-button" onClick={props.login}>Sign in to index a repository</button>}

      {(working || job || error) && (
        <div className="job-status" data-status={status} role="status">
          <div className="job-heading">
            <strong className="job-state"><span aria-hidden="true" />{statusLabels[status]}</strong>
            {(working || job) && <span className="job-percent">{percent}<small>%</small></span>}
          </div>
          {(working || job) && <progress aria-label="Repository indexing progress" max={100} value={percent} />}
          <p>{error || job?.error || job?.progress || "Waiting for the indexing worker."}</p>
        </div>
      )}

      <nav aria-label="Indexed repositories" className="repo-list">
        <div className="repo-list-heading">
          <h2>Repositories</h2>
          <button type="button" className="repo-tool"
            aria-label={currentChat ? "Delete " + currentChat.title : "Delete current chat"}
            title={currentChat ? "Delete current chat" : "No chat selected"}
            disabled={!selected || !currentChat}
            onClick={() => { if (selected && currentChat) requestHistoryAction({ kind: "clear", repo: selected, chat: currentChat }); }}>
            <span className="bin-icon" aria-hidden="true" />
          </button>
        </div>
        {listError && <p className="list-error" role="alert">{listError} <button onClick={retryList}>Retry</button></p>}
        {repos.map((repo) => (
          <div className="repo-row" key={repo.id}>
            <button
              type="button"
              className={"repo-item" + (selected?.id === repo.id ? " active" : "")}
              aria-current={selected?.id === repo.id ? "true" : undefined}
              onClick={() => { setOpenOptions(null); select(repo.id); }}
            >
              <span className="repo-icon" aria-hidden="true">#</span>
              <span className="repo-name"><small>{repo.owner}</small><strong>{repo.name}</strong></span>
              <span className={repo.ready ? "repo-dot" : "repo-dot pending"} title={repo.ready ? "Ready" : "Needs indexing"} />
            </button>
            {repo.can_remove && (
              <div className="repo-options" ref={openOptions === repo.id ? optionsGroup : undefined}>
                <button type="button" className="repo-tool"
                  ref={openOptions === repo.id ? optionsTrigger : undefined}
                  aria-label={"Options for " + repo.owner + "/" + repo.name}
                  aria-expanded={openOptions === repo.id}
                  aria-controls={openOptions === repo.id ? "repo-options-" + repo.id : undefined}
                  onClick={() => setOpenOptions((current) => current === repo.id ? null : repo.id)}>
                  <span aria-hidden="true">···</span>
                </button>
                {openOptions === repo.id && (
                  <div className="repo-options-panel" id={"repo-options-" + repo.id}>
                    <button type="button" className="repo-remove" onClick={() => {
                      optionsTrigger.current?.focus();
                      setOpenOptions(null);
                      requestHistoryAction({ kind: "remove", repo });
                    }}>
                      <span className="bin-icon" aria-hidden="true" /> Remove repository
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
      </nav>

      {historyNotice && <p className="repo-action-notice" role="status">{historyNotice}</p>}
      {selected && props.signedIn && (
        <footer className="repo-footer">
          <a href={githubLink(selected.url)} target="_blank" rel="noreferrer">Open on GitHub ↗</a>
          <button type="button" onClick={() => setUrl(selected.url)} disabled={working}>Use URL for reindexing</button>
        </footer>
      )}
    </aside>
  );
}
