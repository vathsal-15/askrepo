"use client";

import { signIn, signOut, useSession, SessionProvider, getProviders } from "next-auth/react";
import { useEffect, useRef, useState, type ComponentType } from "react";

type WorkspaceComponent = ComponentType<{subject?: string; onLinked: (linked: boolean) => void; login: () => void; account: React.ReactNode}>;

function Account({ Workspace }: { Workspace: WorkspaceComponent }) {
  const { data, status } = useSession();
  const dialog = useRef<HTMLDialogElement>(null);
  const [providers, setProviders] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [linked, setLinked] = useState(false);
  const subject = data?.subject;
  const other = subject?.startsWith("google:") ? "github" : "google";
  const greeting = data?.firstName || data?.user?.name?.trim().split(/\s+/)[0];
  async function connect(payload: object) {
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/connect", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      const result = await response.json();
      if (!response.ok) { setError(result.error || "Connection failed."); return; }
      if (result.nonce) {
        await signIn(other, { callbackUrl: "/?connect=" + result.nonce });
      } else {
        location.replace("/?connected=1");
      }
    } catch {
      setError("Unable to connect. Please try again.");
    } finally {
      setBusy(false);
    }
  }
  function open() {
    dialog.current?.showModal();
    setError("");
    void getProviders().then((available) => {
      setProviders(Object.keys(available ?? {}));
      if (!available || !Object.keys(available).length) setError("Sign-in is not configured yet.");
    }).catch(() => setError("Could not load sign-in options. Try again."));
  }
  useEffect(() => {
    function restore(e: PageTransitionEvent) { if (e.persisted) location.reload(); }
    window.addEventListener("pageshow", restore);
    return () => window.removeEventListener("pageshow", restore);
  }, []);
  useEffect(() => {
    setLinked(false);
    if (!subject) return;
    const query = new URLSearchParams(location.search);
    const nonce = query.get("connect");
    if (nonce || query.has("connected")) {
      history.replaceState(history.state, "", "/");
      dialog.current?.showModal();
      if (nonce) void connect({ nonce });
      else setLinked(true);
    }
  }, [subject]);
  return <>
    <Workspace key={subject || "guest"} subject={subject} onLinked={setLinked} login={open}
      account={<button className="secondary-button account-trigger" onClick={open} disabled={status === "loading"}>
        {subject ? (greeting ? "Hi, " + greeting + "!" : "Welcome!") : status === "loading" ? "Connecting..." : "Sign in"}
      </button>} />
    <dialog ref={dialog} className="account-dialog" aria-labelledby="account-title">
      <button className="secondary-button" style={{ float: "right" }} onClick={() => dialog.current?.close()}>Close</button>
      <h2 id="account-title">{subject ? (greeting ? "Welcome, " + greeting + "!" : "Welcome!") : "Sign in to AskRepo"}</h2>
      {subject ? <>
        <p>{data?.user?.name} ({subject.split(":")[0]})<br />{data?.user?.email}</p>
        {busy ? <p role="status">Connecting accounts...</p> : linked ?
          <p>Google and GitHub share your chats and pins.</p> : data?.verifiedEmail ? <>
            <p>Combine your chats and pins permanently with the other login using {data.verifiedEmail}.</p>
            <button className="index-button" onClick={() => void connect({ action: "begin", subject })}>
              Connect {other === "github" ? "GitHub" : "Google"}
            </button>
          </> : <p>Sign out and sign back in with a verified email to connect accounts.</p>}
        {error && <p role="alert">{error}</p>}
        <button className="secondary-button" disabled={busy} onClick={() => void signOut({ callbackUrl: "/" })}>Sign out</button>
      </> : <>
        <p>Index public repositories and keep your private chats in sync across devices.</p>
        {["google", "github"].filter(id => providers.includes(id)).map(id =>
          <button key={id} className="index-button" onClick={() => void signIn(id, { callbackUrl: "/" })}>
            Continue with {id === "github" ? "GitHub" : "Google"}
          </button>)}
        {error && <p role="alert">{error}</p>}
        <p>Connect Google and GitHub from your account to share chats across both logins.</p>
      </>}
    </dialog>
  </>;
}

export default function Home({ Workspace }: { Workspace: WorkspaceComponent }) {
  return <SessionProvider refetchInterval={300}><Account Workspace={Workspace} /></SessionProvider>;
}
