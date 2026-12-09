"use client";

import { useEffect, useState } from "react";

type Health = {
  status: "ok" | "degraded";
  backend: boolean;
  database: { ok: boolean; pgvector: string | null; error: string | null };
};

type Check = { label: string; ok: boolean | null; detail: string };

export default function Home() {
  const [health, setHealth] = useState<Health | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    fetch("/api/health")
      .then((r) => {
        if (!r.ok) throw new Error(String(r.status));
        return r.json();
      })
      .then(setHealth)
      .catch(() => setFailed(true));
  }, []);

  const checks: Check[] = [
    { label: "Frontend", ok: true, detail: "Running" },
    {
      label: "Backend",
      ok: failed ? false : health ? health.backend : null,
      detail: failed
        ? "Can't reach the API. Is the backend container running?"
        : health
          ? "Responding"
          : "Checking...",
    },
    {
      label: "Database",
      ok: health ? health.database.ok : failed ? false : null,
      detail: health
        ? health.database.ok
          ? `Connected, pgvector ${health.database.pgvector ?? "not installed"}`
          : (health.database.error ?? "Can't connect")
        : failed
          ? "Unknown until the backend responds"
          : "Checking...",
    },
  ];

  const allOk = checks.every((c) => c.ok === true);

  return (
    <main className="mx-auto max-w-xl px-6 py-16">
      <h1 className="text-3xl font-semibold tracking-tight">AskRepo</h1>
      <p className="mt-2" style={{ color: "var(--muted)" }}>
        Ask questions about a GitHub repository's code and history.
      </p>

      <section
        className="mt-10 rounded-md border"
        style={{ borderColor: "var(--line)", background: "var(--surface)" }}
        aria-live="polite"
      >
        <h2
          className="border-b px-4 py-3 text-sm font-medium"
          style={{ borderColor: "var(--line)" }}
        >
          {allOk ? "Setup complete" : "System check"}
        </h2>
        <ul>
          {checks.map((c) => (
            <li
              key={c.label}
              className="flex items-start justify-between gap-4 border-b px-4 py-3 last:border-b-0"
              style={{ borderColor: "var(--line)" }}
            >
              <span className="font-medium">{c.label}</span>
              <span
                className="text-right text-sm"
                style={{
                  color:
                    c.ok === true
                      ? "var(--ok)"
                      : c.ok === false
                        ? "var(--bad)"
                        : "var(--muted)",
                }}
              >
                {c.detail}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </main>
  );
}