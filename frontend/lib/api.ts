export type Repo = {
  id: number;
  owner: string;
  name: string;
  url: string;
  head_sha: string | null;
  default_branch: string | null;
  indexed_at: string | null;
  ready: boolean;
  file_index_version: number;
  can_remove: boolean;
  commits: number;
  pull_requests: number;
  issues: number;
};

export type Job = {
  id: number;
  url: string;
  status: "queued" | "running" | "done" | "failed";
  progress: string | null;
  progress_percent: number;
  error: string | null;
  repo_id: number | null;
};

export const sourceLabels = {
  commit: "Commit",
  pr: "Pull request",
  issue: "Issue",
  code: "Code",
  doc: "Documentation",
  overview: "Repository overview",
};

export type SourceKind = keyof typeof sourceLabels;
export type Preview = {
  kind: SourceKind | "diff";
  title: string | null;
  path: string | null;
  language: string | null;
  start_line: number | null;
  end_line: number | null;
  content: string;
};
export type Source = { n: number; kind: SourceKind | "diff"; title: string | null; url: string | null; preview?: Preview | null };

export const MAX_CONTEXT_PINS = 5;
export type ContextPin = { kind: "file" | "answer" | "note"; title: string; text?: string };
export type VersionPair = { base: string; head: string };
export type Release = { tag: string; name: string };
export type Version = { sha: string; message: string; authored_at: string | null };
export type Comparison = VersionPair & {
  url: string;
  status: string;
  ahead_by: number;
  behind_by: number;
  file_limit_reached: boolean;
  files: { path: string; previous_path: string | null; status: string; additions: number; deletions: number; has_patch: boolean }[];
};
export type Freshness = { branch: string; indexed_sha: string | null; latest_sha: string; up_to_date: boolean };

export function sourceLabel(kind: Source["kind"]) {
  return kind === "diff" ? "Comparison diff" : sourceLabels[kind] || "Source";
}
export type Filters = {
  kinds?: SourceKind[];
  author?: string;
  path?: string;
  since?: string;
  until?: string;
};

export type Answer = {
  answer: string;
  grounded: boolean;
  off_topic: boolean;
  conversation_context?: boolean;
  comparison?: VersionPair;
  sources: Source[];
  route: "search" | "sql";
  cached: boolean;
};

export type StreamEvent =
  | { type: "status"; sources: number }
  | { type: "delta"; text: string }
  | { type: "final"; result: Answer }
  | { type: "error"; message: string };

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

let lastSuccess = 0;

function pause(ms: number, signal?: AbortSignal | null) {
  return new Promise<void>((resolve, reject) => {
    signal?.throwIfAborted();
    const abort = () => {
      clearTimeout(timer);
      reject(signal?.reason);
    };
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", abort);
      resolve();
    }, ms);
    signal?.addEventListener("abort", abort, { once: true });
  });
}

async function request(path: string, init?: RequestInit): Promise<Response> {
  const read = !init?.method || init.method === "GET";
  const delays = [2000, 4000, 8000, 12000, 15000, 15000];
  const deadline = Date.now() + 75000;
  for (let attempt = 0; ; attempt++) {
    let res: Response;
    try {
      const timeout = AbortSignal.timeout(Math.max(1, deadline - Date.now()));
      const signal = read && init?.signal ? AbortSignal.any([init.signal, timeout]) : read ? timeout : init?.signal;
      res = await fetch("/api" + path, { ...init, signal });
    } catch (error) {
      if (init?.signal?.aborted) throw error;
      throw new ApiError("Can't reach AskRepo. Check your connection and try again.", 0);
    }
    if (res.ok) {
      lastSuccess = Date.now();
      return res;
    }
    const gateway = [502, 503, 504].includes(res.status);
    const body = await res.json().catch(() => null);
    // Preserve specific API errors such as a GitHub comparison failure.
    const unavailable = gateway && (!body?.detail || body.detail === "AskRepo's API is temporarily unavailable.");
    if (unavailable) {
      lastSuccess = 0;
      const delay = delays[attempt];
      if (read && delay !== undefined && Date.now() + delay < deadline) {
        await pause(delay, init?.signal);
        continue;
      }
      throw new ApiError("AskRepo is temporarily unavailable. Please try again in a moment.", res.status);
    }
    let message = "Request failed (" + res.status + ").";
    if (typeof body?.detail === "string") message = body.detail;
    if (Array.isArray(body?.detail) && body.detail[0]?.msg) message = body.detail[0].msg;
    throw new ApiError(message, res.status);
  }
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  return (await request(path, init)).json();
}

function post(body: object): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

type ChatTurn = { question: string; answer: Answer };

function withHistory(payload: object, turns: ChatTurn[]) {
  const history: { question: string; answer?: string; sources?: string[] }[] = [];
  const encoder = new TextEncoder();
  for (const turn of turns.slice(-4).reverse()) {
    const entry = {
      question: turn.question,
      answer: turn.answer.grounded || turn.answer.conversation_context
        ? Array.from(turn.answer.answer).slice(0, 720).join("")
        : "",
      sources: turn.answer.sources.flatMap((source) => {
        const url = githubLink(source.url);
        return url && url.length <= 480 ? [url] : [];
      }).slice(0, 3),
    };
    if (encoder.encode(JSON.stringify({ ...payload, history: [entry, ...history] })).length > 24 * 1024) {
      const questionOnly = { question: entry.question };
      if (encoder.encode(JSON.stringify({ ...payload, history: [questionOnly, ...history] })).length > 24 * 1024) break;
      history.unshift(questionOnly);
    } else {
      history.unshift(entry);
    }
  }
  return { ...payload, history };
}

export const listRepos = (signal?: AbortSignal) =>
  json<Repo[]>("/repos", { cache: "no-store", signal });

export const startIndexing = (url: string) =>
  json<{ job_id: number }>("/repos", post({ url }));

export async function removeRepository(id: number): Promise<void> {
  await request("/repos/" + id, { method: "DELETE" });
}

export const getJob = (id: number, signal?: AbortSignal) =>
  json<Job>("/jobs/" + id, { cache: "no-store", signal });

export async function askStream(
  repoId: number,
  question: string,
  filters: Filters,
  history: ChatTurn[],
  pins: ContextPin[],
  comparison: VersionPair | undefined,
  onEvent: (event: StreamEvent) => void,
  signal: AbortSignal,
  onChecking?: (checking: boolean) => void,
): Promise<void> {
  const checking = Date.now() - lastSuccess > 10 * 60 * 1000;
  onChecking?.(checking);
  if (checking) {
    await json("/health", { cache: "no-store", signal });
    signal.throwIfAborted();
    onChecking?.(false);
  }
  const res = await request("/ask/stream", {
    ...post(withHistory({
      repo_id: repoId, question, ...filters,
      pins: pins.map(({ kind, title, text }) => ({ kind, title, text })),
      comparison,
    }, history)),
    signal,
  });
  if (!res.body) throw new ApiError("The server sent no response.", res.status);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let end = /\r?\n\r?\n/.exec(buffer);
      while (end) {
        const frame = buffer.slice(0, end.index);
        buffer = buffer.slice(end.index + end[0].length);
        const data = frame.split(/\r?\n/)
          .filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5).trimStart())
          .join("\n");
        if (data) {
          const event = JSON.parse(data) as StreamEvent;
          onEvent(event);
          if (event.type === "final" || event.type === "error") return;
        }
        end = /\r?\n\r?\n/.exec(buffer);
      }
    }
    throw new ApiError("The connection ended before the answer finished. Try again.", 0);
  } finally {
    await reader.cancel().catch(() => {});
  }
}

export function githubLink(value: string | null): string | undefined {
  if (!value) return undefined;
  try {
    const url = new URL(value);
    if (url.origin === "https://github.com") return url.href;
  } catch {}
}

export const getSourcePreview = (repoId: number, url: string, signal: AbortSignal) =>
  json<Preview>("/repos/" + repoId + "/files/source?" + new URLSearchParams({ url }), { signal });

export const listVersions = (repoId: number, signal: AbortSignal) =>
  json<Version[]>("/repos/" + repoId + "/versions", { signal });

export const listReleases = (repoId: number, signal: AbortSignal) =>
  json<Release[]>("/repos/" + repoId + "/releases", { signal });

export const compareVersions = (repoId: number, pair: VersionPair, signal: AbortSignal) =>
  json<Comparison>("/repos/" + repoId + "/compare?" + new URLSearchParams(pair), { signal });

export const checkFreshness = (repoId: number, signal: AbortSignal) =>
  json<Freshness>("/repos/" + repoId + "/freshness", { signal, cache: "no-store" });

export type FileChange = {
  sha: string;
  author: string | null;
  date: string | null;
  message: string;
  path: string;
  previous_path: string | null;
  change_type: string | null;
  additions: number | null;
  deletions: number | null;
  url: string;
};

export const listFiles = (repoId: number, q: string, signal: AbortSignal) =>
  json<{ path: string }[]>("/repos/" + repoId + "/files?" + new URLSearchParams({ q }), { signal });

export const getFileHistory = (repoId: number, path: string, offset: number, signal: AbortSignal) =>
  json<{ changes: FileChange[]; next_offset: number | null }>(
    "/repos/" + repoId + "/files/history?" + new URLSearchParams({ path, offset: String(offset) }),
    { signal },
  );

export function workspaceRequest<T>(subject: string, signal: AbortSignal, snapshot?: object) {
  return json<T>("/workspace", {
    ...(snapshot ? post(snapshot) : {}),
    headers: { "x-workspace": subject, "content-type": "application/json" },
    cache: "no-store", signal,
  });
}
