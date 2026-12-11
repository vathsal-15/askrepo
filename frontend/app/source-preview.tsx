import { useEffect, useMemo, useRef, useState } from "react";
import hljs from "highlight.js/lib/common";
import diffLanguage from "highlight.js/lib/languages/diff";
import { getSourcePreview, githubLink, sourceLabel, type Preview, type Source } from "../lib/api";
import { errorMessage } from "./repository-list";

hljs.registerLanguage("diff", diffLanguage);

function CodeExcerpt({ preview }: { preview: Preview }) {
  const language = preview.language === "tsx"
    ? "typescript"
    : preview.language || preview.path?.split(".").at(-1) || "";
  const html = useMemo(() =>
    hljs.getLanguage(language) ? hljs.highlight(preview.content, { language, ignoreIllegals: true }).value : null,
  [language, preview.content]);
  const start = preview.start_line;
  const numbers = start == null
    ? null
    : preview.content.trimEnd().split("\n").map((_, index) => start + index).join("\n");

  return (
    <div className="source-code" tabIndex={0} aria-label="Indexed source excerpt">
      {numbers && <pre className="source-lines" aria-hidden="true">{numbers}</pre>}
      <pre>{html === null ? <code>{preview.content}</code> :
        <code dangerouslySetInnerHTML={{ __html: html }} />}</pre>
    </div>
  );
}

export function SourcePreview({ source, repoId, close, pinFile, canPin, pinnedPaths }: {
  source: Source;
  repoId: number;
  close: () => void;
  pinFile: (path: string) => void;
  canPin: boolean;
  pinnedPaths: string[];
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [preview, setPreview] = useState<Preview | null>(source.preview || null);
  const [error, setError] = useState("");
  const url = githubLink(source.url);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    const controller = new AbortController();
    if (!source.preview && source.url && source.kind !== "diff") {
      getSourcePreview(repoId, source.url, controller.signal).then(setPreview, (failure) => {
        if (!controller.signal.aborted) setError(errorMessage(failure));
      });
    }
    return () => {
      controller.abort();
      element?.close();
    };
  }, [repoId, source.kind, source.preview, source.url]);

  return (
    <dialog ref={dialog} className="history-dialog source-preview" aria-labelledby="source-preview-title"
      onCancel={(event) => { event.preventDefault(); close(); }}>
      <div className="feature-heading">
        <h2 id="source-preview-title">{preview?.path || source.title || sourceLabel(source.kind)}</h2>
        <button type="button" className="secondary-button" onClick={close}>Close</button>
      </div>
      <div className="feature-actions">
        {url && <a href={url} target="_blank" rel="noreferrer">Open on GitHub</a>}
        {preview?.path && preview.kind !== "diff" && (
          <button type="button" className="secondary-button" disabled={!canPin || pinnedPaths.includes(preview.path)}
            onClick={() => { if (preview.path) pinFile(preview.path); }}>
            {pinnedPaths.includes(preview.path) ? "File pinned" : "Pin file"}
          </button>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {!preview && !error && source.kind === "diff" && <p>GitHub did not provide a text patch for this file.</p>}
      {!preview && !error && source.url && source.kind !== "diff" && <p role="status">Loading source…</p>}
      {!preview && !url && !error && <p>No indexed preview is available for this source.</p>}
      {preview && <CodeExcerpt preview={preview} />}
    </dialog>
  );
}
