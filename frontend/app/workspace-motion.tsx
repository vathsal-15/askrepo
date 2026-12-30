import { useLayoutEffect, useRef, useState } from "react";
import type { Repo } from "../lib/api";

const views = { chat: "Chat", files: "File history", compare: "Compare" };
type View = keyof typeof views;

export function ViewTabs({ view, change }: { view: View; change: (view: View) => void }) {
  const nav = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const el = nav.current!;
    const selected = el.querySelector<HTMLButtonElement>('[aria-pressed="true"]')!;
    function measure() {
      el.style.setProperty("--tab-x", selected.offsetLeft + "px");
      el.style.setProperty("--tab-width", selected.offsetWidth + "px");
    }
    measure();
    const observer = new ResizeObserver(measure);
    el.querySelectorAll("button").forEach(button => observer.observe(button));
    return () => observer.disconnect();
  }, [view]);
  return <nav ref={nav} className="workspace-views" aria-label="Repository views">
    {(Object.keys(views) as View[]).map(id =>
      <button key={id} type="button" aria-pressed={view === id} onClick={() => change(id)}>{views[id]}</button>)}
  </nav>;
}

export function RepoReel({ repos, select }: { repos: Repo[]; select: (id: number) => void }) {
  const [paused, setPaused] = useState(false);
  const items = repos.filter(repo => repo.ready).slice(0, 12);
  if (!items.length) return null;
  // One lap spans at least the width of the welcome panel.
  const moving = items.length > 1;
  const count = moving ? Math.ceil(4 / items.length) * items.length : 1;
  return <section className="repo-reel" aria-label="Quick access to indexed repositories" data-moving={moving} data-paused={paused}>
    <div className="reel-label">Indexed repositories
      {moving && <button type="button" aria-controls="repo-track" onClick={() => setPaused(p => !p)}>
        {paused ? "Play" : "Pause"}
      </button>}
    </div>
    <div className="reel-window">
      <div id="repo-track" style={{ animationDuration: count * 4 + "s" }}>
        {Array.from({ length: moving ? count * 2 : 1 }, (_, i) => {
          const repo = items[i % items.length];
          const clone = i >= items.length;
          return <button type="button" key={i} aria-hidden={clone || undefined} tabIndex={clone ? -1 : 0}
            title={repo.owner + "/" + repo.name} onClick={() => select(repo.id)}>
            <small>{repo.owner}</small><strong>{repo.name}</strong>
          </button>;
        })}
      </div>
    </div>
  </section>;
}
