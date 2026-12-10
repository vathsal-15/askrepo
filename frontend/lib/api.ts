export type Repo = {
  id: number;
  owner: string;
  name: string;
  url: string;
  head_sha: string;
  commits: number;
  pull_requests: number;
  issues: number;
};

export type Job = {
  id: number;
  url: string;
  status: "queued" | "running" | "done" | "failed";
  progress: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  repo_id?: number | null;
};

export type Source = { n: number; kind: string; title: string; url: string };

export type Answer = {
  answer: string;
  grounded: boolean;
  off_topic: boolean;
  sources: Source[];
  route: "rag" | "who";
  cached: boolean;
};

export type StreamEvent =
  | { type: "status"; sources: number }
  | { type: "delta"; text: string }
  | { type: "final"; result: Answer }
  | { type: "error"; message: string };

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function failure(res: Response): Promise<ApiError> {
  let message = `Request failed (${res.status})`;
  try {
    const body = await res.json();
    if (typeof body.detail === "string") message = body.detail;
    else if (Array.isArray(body.detail) && body.detail[0]?.msg) message = body.detail[0].msg;
  } catch {}
  return new ApiError(message, res.status);
}

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, init);
  } catch {
    throw new ApiError("Can't reach the server. Is the backend running?", 0);
  }
  if (!res.ok) throw await failure(res);
  return res.json();
}

export const listRepos = () => json<Repo[]>("/repos", { cache: "no-store" });

export const startIndexing = (url: string) =>
  json<{ job_id: number }>("/repos", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  });

export const getJob = (id: number) => json<Job>(`/jobs/${id}`, { cache: "no-store" });

export async function askStream(
  repoId: number,
  question: string,
  onEvent: (event: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch("/api/ask/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repo_id: repoId, question }),
      signal,
    });
  } catch (err) {
    if (signal?.aborted) return;
    throw new ApiError("Can't reach the server. Is the backend running?", 0);
  }
  if (!res.ok) throw await failure(res);
  if (!res.body) throw new ApiError("The server sent no response.", res.status);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let cut = buffer.indexOf("\n\n");
      while (cut !== -1) {
        const block = buffer.slice(0, cut);
        buffer = buffer.slice(cut + 2);
        for (const line of block.split("\n")) {
          if (!line.startsWith("data:")) continue;
          try {
            onEvent(JSON.parse(line.slice(5).trim()) as StreamEvent);
          } catch {}
        }
        cut = buffer.indexOf("\n\n");
      }
    }
  } catch (err) {
    if (signal?.aborted) return;
    throw new ApiError("The connection was interrupted. Please ask again.", 0);
  }
}