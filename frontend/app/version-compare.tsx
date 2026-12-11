import { useEffect, useRef, useState, type FormEvent } from "react";
import { compareVersions, githubLink, listReleases, listVersions, type Comparison, type Release, type Repo, type Version, type VersionPair } from "../lib/api";
import { errorMessage } from "./repository-list";

export function VersionCompare({ repo, selected, ask }: {
  repo: Repo;
  selected?: VersionPair;
  ask: (result: Comparison, path?: string) => void;
}) {
  const [versions, setVersions] = useState<Version[]>([]);
  const [releases, setReleases] = useState<Release[]>([]);
  const [base, setBase] = useState(selected?.base || "");
  const [head, setHead] = useState(selected?.head || repo.head_sha || "");
  const [result, setResult] = useState<Comparison | null>(null);
  const [loading, setLoading] = useState(false);
  const [listError, setListError] = useState("");
  const [releaseError, setReleaseError] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    listVersions(repo.id, controller.signal).then(setVersions, (failure) => {
      if (!controller.signal.aborted) setListError(errorMessage(failure));
    });
    listReleases(repo.id, controller.signal).then(setReleases, () => {
      if (!controller.signal.aborted) setReleaseError(true);
    });
    return () => {
      controller.abort();
      request.current?.abort();
    };
  }, [repo.id]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!base.trim() || !head.trim() || loading) return;
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setResult(null);
    setError("");
    try {
      const comparison = await compareVersions(repo.id, { base: base.trim(), head: head.trim() }, controller.signal);
      if (!controller.signal.aborted) setResult(comparison);
    } catch (failure) {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  const link = result && githubLink(result.url);
  return (
    <section className="version-compare" aria-labelledby="compare-title">
      <h3 id="compare-title">Compare versions</h3>
      <p>Choose indexed commits or recent releases. You can also enter a branch, commit SHA, or tag.</p>
      <form className="compare-form" onSubmit={submit}>
        <label>Base version<input value={base} required maxLength={128} list="indexed-versions" className="feature-input"
          placeholder="Commit, branch, or tag" disabled={loading} onChange={(event) => { setBase(event.target.value); setResult(null); }} /></label>
        <label>Head version<input value={head} required maxLength={128} list="indexed-versions" className="feature-input"
          placeholder="Commit, branch, or tag" disabled={loading} onChange={(event) => { setHead(event.target.value); setResult(null); }} /></label>
        <datalist id="indexed-versions">
          {releases.map((release) => <option key={release.tag} value={release.tag} label={"Release · " + release.name} />)}
          {versions.map((item) => <option key={item.sha} value={item.sha} label={item.message} />)}
        </datalist>
        <button className="ask-button" disabled={!base.trim() || !head.trim() || loading}>
          {loading ? "Comparing…" : "Compare"}
        </button>
      </form>
      {(error || listError) && <p role={error ? "alert" : "status"}>{error || "Could not load the commit suggestions. You can enter versions directly."}</p>}
      {releaseError && <p role="status">Could not load recent releases. You can enter a release tag directly.</p>}
      {result && (
        <div className="compare-result">
          <div className="feature-heading">
            <h4>{result.files.length} {result.files.length === 1 ? "changed file" : "changed files"}</h4>
            <span><code>{result.base.slice(0, 8)}</code> → <code>{result.head.slice(0, 8)}</code></span>
          </div>
          <p>{result.ahead_by} commits ahead · {result.behind_by} behind</p>
          {result.status === "behind" && <p>Swap the versions to see changes present in the base and missing from the head.</p>}
          {result.status === "diverged" && <p>The diff shows changes from the common ancestor to the head version.</p>}
          {result.file_limit_reached && <p>GitHub returned the first 300 changed files.</p>}
          {result.files.some((file) => !file.has_patch) && <p>Some files have change counts only because GitHub omitted their text patches.</p>}
          <div className="feature-actions">
            <button className="secondary-button" type="button" onClick={() => ask(result)}>Ask about changes</button>
            {link && <a href={link} target="_blank" rel="noreferrer">Open diff on GitHub</a>}
          </div>
          <ul className="compared-files">
            {result.files.map((file) => (
              <li key={file.path}>
                <button className="text-action compared-path" type="button" title={"Ask about " + file.path}
                  onClick={() => ask(result, file.path)}>{file.path}</button>
                <span>{file.status} · +{file.additions} −{file.deletions}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
