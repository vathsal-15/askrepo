"use client";

import { getProviders, signIn } from "next-auth/react";
import { useEffect, useState } from "react";

export default function EntryForm({ mode }: { mode: "login" | "signup" }) {
  const signup = mode === "signup";
  const [providers, setProviders] = useState<string[]>([]);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    if (new URLSearchParams(location.search).has("error")) setError("Sign-in failed. Try again or choose another provider.");
    void getProviders().then(result => {
      setProviders(Object.keys(result || {}));
      if (!result || !Object.keys(result).length) setError("Sign-in is unavailable. Please refresh to retry.");
    }).catch(() => setError("Unable to load sign-in options."));
  }, []);
  async function start(id: string) {
    setBusy(id);
    try { await signIn(id, { callbackUrl: "/" }); }
    catch { setError("Could not start sign-in. Please retry."); setBusy(""); }
  }
  return <main className="entry">
    <section className="entry-card">
      <a className="entry-brand" href="/">AskRepo</a>
      <h1>{signup ? "Create your account" : "Welcome back"}</h1>
      <p>{signup ? "Start your own workspace for repositories and chats." : "Log in to open your repositories and chats."}</p>
      {["google", "github"].map(id => <button className="provider" type="button" key={id}
        disabled={!!busy || !providers.includes(id)} onClick={() => void start(id)}>
        <span aria-hidden="true">{id === "google" ? "G" : "<>"}</span>
        {busy === id ? "Connecting..." : "Continue with " + (id === "github" ? "GitHub" : "Google")}
      </button>)}
      {error && <p role="alert">{error}</p>}
      <footer>{signup ? "Already have an account?" : "New to AskRepo?"}{" "}
        <a href={signup ? "/login" : "/signup"}>{signup ? "Log in" : "Sign up"}</a>
      </footer>
    </section>
  </main>;
}
