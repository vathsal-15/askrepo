"use client";

import { signIn, signOut, useSession, SessionProvider } from "next-auth/react";
import { useEffect, useRef, useState, type ComponentType } from "react";

type WorkspaceComponent = ComponentType<{welcome: string; firstName: string; subject?: string; onLinked: (linked: boolean) => void; login: () => void; account: React.ReactNode}>;

function Account({ Workspace }: { Workspace: WorkspaceComponent }) {
  const { data, status } = useSession();
  const dialog = useRef<HTMLDialogElement>(null);
  const [welcome, setWelcome] = useState("Welcome");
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
  }
  useEffect(() => {
    if (!subject) return;
    const hour = new Date().getHours();
    const options = [hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening",
      "Hello", "Welcome back", "Nice to see you", "Hey"];
    let index = Math.floor(Math.random() * options.length);
    try {
      const key = "askrepo.lastGreeting";
      if (sessionStorage.getItem(key) === options[index]) index = (index + 1) % options.length;
      sessionStorage.setItem(key, options[index]);
    } catch { /* Storage may be disabled. */ }
    setWelcome(options[index]);
  }, [subject]);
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
  if (status === "loading") return <main className="entry"><p role="status">Opening AskRepo...</p></main>;
  if (!subject) return <main className="entry">
    <section className="guest-intro">
      <span className="entry-brand">AskRepo</span>
      <h1>Every repo<br />has a story.</h1>
      <p>Explore public GitHub projects, trace changes and ask questions about the code.</p>
      <div className="entry-actions">
        <a className="index-button" href="/signup">Sign up</a>
        <a className="secondary-button" href="/login">Log in</a>
      </div>
    </section>
  </main>;
  return <>
    <Workspace key={subject} subject={subject} onLinked={setLinked} login={open}
      welcome={welcome} firstName={greeting || ""}
      account={<button className="secondary-button account-trigger" onClick={open}>
        {greeting || "Account"}
      </button>} />
    <dialog ref={dialog} className="account-dialog" aria-labelledby="account-title">
      <button className="secondary-button" style={{ float: "right" }} onClick={() => dialog.current?.close()}>Close</button>
      <h2 id="account-title">{subject ? (greeting ? "Welcome, " + greeting + "!" : "Welcome!") : "Sign in to AskRepo"}</h2>
      <>
        <p>{data?.user?.name} ({subject.split(":")[0]})<br />{data?.user?.email}</p>
        {busy ? <p role="status">Connecting accounts...</p> : linked ?
          <p>Google and GitHub share your chats and pins.</p> : data?.verifiedEmail ? <>
            <p>Combine your chats and pins permanently with the other login using {data.verifiedEmail}.</p>
            <button className="index-button" onClick={() => void connect({ action: "begin", subject })}>
              Connect {other === "github" ? "GitHub" : "Google"}
            </button>
          </> : <p>Sign out and sign back in with a verified email to connect accounts.</p>}
        {error && <p role="alert">{error}</p>}
        <button className="secondary-button" disabled={busy} onClick={() => void signOut({ callbackUrl: "/login" })}>Sign out</button>
      </>
    </dialog>
  </>;
}

export default function Home({ Workspace }: { Workspace: WorkspaceComponent }) {
  return <SessionProvider refetchInterval={300}><Account Workspace={Workspace} /></SessionProvider>;
}
