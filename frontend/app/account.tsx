"use client";

import { signIn, signOut, useSession, SessionProvider, getProviders } from "next-auth/react";
import { useEffect, useRef, useState } from "react";
import { type ComponentType } from "react";

type WorkspaceComponent = ComponentType<{subject?: string; login: () => void; account: React.ReactNode}>;

function Account({ Workspace }: { Workspace: WorkspaceComponent }) {
  const { data, status } = useSession();
  const dialog = useRef<HTMLDialogElement>(null);
  const [providers, setProviders] = useState<string[]>([]);
  const [error, setError] = useState("");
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
  const subject = data?.subject;
  return <>
    <Workspace key={subject || "guest"} subject={subject} login={open}
      account={<button className="secondary-button account-trigger" onClick={open} disabled={status === "loading"}>
        {subject ? data?.user?.name || "Account" : status === "loading" ? "Connecting..." : "Sign in"}
      </button>} />
    <dialog ref={dialog} className="account-dialog" aria-labelledby="account-title">
      <button className="secondary-button" style={{ float: "right" }} onClick={() => dialog.current?.close()}>Close</button>
      <h2 id="account-title">{subject ? "Your account" : "Sign in to AskRepo"}</h2>
      {subject ? <>
        <p>{data?.user?.name} ({subject.split(":")[0]})<br />{data?.user?.email}</p>
        <button className="index-button" onClick={() => void signOut({ callbackUrl: "/" })}>Sign out</button>
      </> : <>
        <p>Index public repositories and keep your private chats in sync across devices.</p>
        {["google", "github"].filter(id => providers.includes(id)).map(id =>
          <button key={id} className="index-button" onClick={() => void signIn(id, { callbackUrl: "/" })}>
            Continue with {id === "github" ? "GitHub" : "Google"}
          </button>)}
        {error && <p role="alert">{error}</p>}
        <p>Use the same provider each time to return to your chats.</p>
      </>}
    </dialog>
  </>;
}

export default function Home({ Workspace }: { Workspace: WorkspaceComponent }) {
  return <SessionProvider refetchInterval={300}><Account Workspace={Workspace} /></SessionProvider>;
}
