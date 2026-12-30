"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  ApiError, askStream, getJob, githubLink, listRepos, MAX_CONTEXT_PINS, removeRepository, startIndexing,
  type Comparison, type ContextPin, type Filters, type Job, type Repo, type Source,
} from "../lib/api";
import Account from "./account";
import { useCloudHistory } from "./use-cloud-history";
import { newChat, newId, type Chat, type RepoChats } from "../lib/chat-history";
import { AnswerMessage, type Turn } from "./answer-message";
import { StreamingAnswer } from "./streaming-answer";
import { FileHistory } from "./file-history";
import { HistoryConfirmation, type HistoryAction } from "./history-confirmation";
import { QuestionFilters } from "./question-filters";
import { errorMessage, RepositoryList } from "./repository-list";

import { RepoReel, ViewTabs } from "./workspace-motion";
import { ChatPicker } from "./chat-picker";
import { ContextPins } from "./context-pins";
import { IndexDetails } from "./index-details";
import { SourcePreview } from "./source-preview";
import { VersionCompare } from "./version-compare";


const SUGGESTIONS = [
  ["Overview", "What does this project do?"],
  ["Code", "Where should I start reading the code?"],
  ["History", "What changed recently and why?"],
  ["Contributors", "Who contributes the most?"],
];

type Draft = { question: string; text: string };

function readStored<T>(key: string, fallback: T): T {
  try {
    const saved = localStorage.getItem(key);
    return saved ? JSON.parse(saved) as T : fallback;
  } catch {
    return fallback;
  }
}

function store(key: string, value: unknown) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch {}
}

export default function Home() {
  return <Account Workspace={Workspace} />;
}

function Workspace({ subject, onLinked, login, account, welcome, firstName }: {welcome: string; firstName: string; subject?: string; onLinked: (linked: boolean) => void; login: () => void; account: React.ReactNode}) {
  const JOB_KEY = "askrepo.job.v2." + subject;
  const { history, updateHistory, ready, notice, retry } = useCloudHistory(subject, onLinked);
  const [repos, setRepos] = useState<Repo[]>([]);
  const [repoId, setRepoId] = useState<number | null>(null);
  const [listError, setListError] = useState("");
  const [loading, setLoading] = useState(true);
  const [url, setUrl] = useState("");
  const [jobId, setJobId] = useState<number | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [indexError, setIndexError] = useState("");
  const [pickerOpen, setPickerOpen] = useState(false);
  const [preview, setPreview] = useState<Source | null>(null);
  const [view, setView] = useState<"chat" | "files" | "compare">("chat");
  const [question, setQuestion] = useState("");
  const [filters, setFilters] = useState<Filters>({});
  const [draft, setDraft] = useState<Draft | null>(null);
  const [checking, setChecking] = useState(false);
  const [askError, setAskError] = useState("");
  const [historyAction, setHistoryAction] = useState<HistoryAction | null>(null);
  const [historyBusy, setHistoryBusy] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [historyNotice, setHistoryNotice] = useState("");
  const request = useRef<AbortController | null>(null);
  const questionInput = useRef<HTMLTextAreaElement>(null);
  const navigation = useRef<HTMLDialogElement>(null);
  const initiatedJob = useRef<number | null>(null);
  const followLatest = useRef(true);
  const conversationEnd = useRef<HTMLDivElement>(null);
  const repo = repos.find((item) => item.id === repoId);
  const repoChats = repo ? history[repo.id] : undefined;
  const activeChat = repoChats?.chats.find((chat) => chat.id === repoChats.activeId);
  const turns = activeChat?.turns || [];
  const pins = activeChat?.pins || [];
  const canPin = ready && pins.length < MAX_CONTEXT_PINS;
  const pinnedPaths = pins.filter((pin) => pin.kind === "file").map((pin) => pin.title);

  const loadRepos = useCallback(async (signal?: AbortSignal) => {
    try {
      const indexed = await listRepos(signal);
      if (signal?.aborted) return;
      setRepos(indexed);
      setListError("");
      setRepoId((current) => indexed.some((repo) => repo.id === current) ? current : null);
    } catch (error) {
      if (!signal?.aborted) setListError(errorMessage(error));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    if (subject) setJobId(readStored<number | null>(JOB_KEY, null));
    void loadRepos(controller.signal);
    return () => {
      controller.abort();
      request.current?.abort();
    };
  }, [loadRepos, subject, JOB_KEY]);

  const stop = useCallback(() => {
    request.current?.abort();
    request.current = null;
    setDraft(null);
  }, []);

  const resetConversation = useCallback(() => {
    stop();
    followLatest.current = true;
    setView("chat");
    setQuestion("");
    setAskError("");
    setFilters({});
    setPreview(null);
    setPickerOpen(false);
  }, [stop]);

  const select = useCallback((id: number | null) => {
    resetConversation();
    setHistoryNotice("");
    initiatedJob.current = null;
    setRepoId(id);
  }, [resetConversation]);

  useEffect(() => {
    if (jobId === null) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll(id: number) {
      try {
        const update = await getJob(id, controller.signal);
        if (controller.signal.aborted) return;
        setJob(update);
        setIndexError("");
        if (update.status === "done" || update.status === "failed") {
          if (update.status === "done") {
            await loadRepos(controller.signal);
            if (controller.signal.aborted) return;
            if (initiatedJob.current === id && update.repo_id !== null) select(update.repo_id);
            setUrl("");
          }
          initiatedJob.current = null;
          store(JOB_KEY, null);
          setJobId(null);
          return;
        }
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 404) {
          initiatedJob.current = null;
          store(JOB_KEY, null);
          setJobId(null);
          setIndexError("This indexing job is no longer available. Submit the URL again.");
          return;
        }
        setIndexError("Could not check indexing progress. Retrying…");
      }
      timer = setTimeout(() => void poll(id), 1800);
    }
    void poll(jobId);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [jobId, loadRepos, select, JOB_KEY]);

  function indexRepository(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void indexUrl(url);
  }

  async function indexUrl(repoUrl: string, selectOnFinish = true) {
    if (!subject) { navigation.current?.close(); login(); return; }
    if (!repoUrl.trim() || submitting || jobId !== null) return;
    setSubmitting(true);
    setIndexError("");
    setJob(null);
    try {
      const started = await startIndexing(repoUrl.trim());
      initiatedJob.current = selectOnFinish ? started.job_id : null;
      store(JOB_KEY, started.job_id);
      setJobId(started.job_id);
    } catch (error) {
      setIndexError(errorMessage(error));
    } finally {
      setSubmitting(false);
    }
  }

  function updateChat(repoId: number, chatId: string, update: (saved: Chat) => Chat) {
    updateHistory(repoId, (saved) => saved && {
      ...saved,
      chats: saved.chats.map((chat) => chat.id === chatId ? update(chat) : chat),
    });
  }

  function createChat(repoId: number) {
    const chat = newChat();
    updateHistory(repoId, (saved) => ({ activeId: chat.id, chats: [chat, ...(saved?.chats || [])] }));
    return chat;
  }

  function selectChat(id: string) {
    if (!repo) return;
    if (id !== activeChat?.id) resetConversation();
    updateHistory(repo.id, (saved) => saved?.chats.some((chat) => chat.id === id) ? { ...saved, activeId: id } : saved);
    setPickerOpen(false);
  }

  function addPin(pin: ContextPin, pinId = newId()) {
    if (!repo || !canPin) return;
    const chat = activeChat ?? createChat(repo.id);
    updateChat(repo.id, chat.id, (saved) => {
      const duplicate = saved.pins.some((other) => other.id === pinId || (other.kind === pin.kind && other.title === pin.title && other.text === pin.text));
      if (duplicate || saved.pins.length >= MAX_CONTEXT_PINS) return saved;
      return { ...saved, pins: [...saved.pins, { ...pin, id: pinId }] };
    });
  }

  function pinFile(path: string) {
    addPin({ kind: "file", title: path });
    setPreview(null);
  }

  function requestHistoryAction(action: HistoryAction) {
    setPickerOpen(false);
    setHistoryError("");
    setHistoryNotice("");
    setHistoryAction(action);
  }

  async function confirmHistoryAction() {
    if (!historyAction || historyBusy) return;
    const { kind, repo: target } = historyAction;
    setHistoryError("");
    setHistoryBusy(true);
    try {
      if (kind === "remove") await removeRepository(target.id);
      if (kind === "clear") {
        if (target.id === repoId && activeChat?.id === historyAction.chat.id) resetConversation();
        const deleted = historyAction.chat.id;
        updateHistory(target.id, (saved) => {
          if (!saved) return undefined;
          const chats = saved.chats.filter((chat) => chat.id !== deleted);
          return { activeId: saved.activeId === deleted ? (chats[0]?.id || "") : saved.activeId, chats };
        });
      }
      if (kind === "remove") {
        updateHistory(target.id, () => undefined);
        setRepos((current) => current.filter((item) => item.id !== target.id));
        if (target.id === repoId) select(null);
        if (job?.repo_id === target.id || job?.url.toLowerCase() === target.url.toLowerCase()) {
          setJob(null);
          setJobId(null);
          store(JOB_KEY, null);
        }
      }
      setHistoryAction(null);
      const name = target.owner + "/" + target.name;
      setHistoryNotice(kind === "remove" ? name + " was removed." : "Chat deleted.");
    } catch (error) {
      setHistoryError(errorMessage(error));
    } finally {
      setHistoryBusy(false);
    }
  }

  function useSuggestion(text: string) {
    setQuestion(text);
    setAskError("");
    questionInput.current?.focus();
  }

  function askAboutFile(text: string, scoped: Filters) {
    if (!subject) { navigation.current?.close(); login(); return; }
    if (!ready) return;
    stop();
    setFilters(scoped);
    setView("chat");
    useSuggestion(text);
    requestAnimationFrame(() => questionInput.current?.focus());
  }

  function askAboutComparison(result: Comparison, path?: string) {
    if (!subject) { navigation.current?.close(); login(); return; }
    if (!ready) return;
    if (!repo) return;
    const chat = activeChat ?? createChat(repo.id);
    updateChat(repo.id, chat.id, (saved) => ({ ...saved, comparison: { base: result.base, head: result.head, path } }));
    askAboutFile(path ? "What changed in " + path + "?" : "What changed between these versions?", { path });
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!subject) { navigation.current?.close(); login(); return; }
    if (!ready) return;
    const text = question.trim();
    if (!repo?.ready || text.length < 3 || request.current) return;
    if (filters.since && filters.until && filters.since > filters.until) {
      setAskError("The start date must be on or before the end date.");
      return;
    }
    const id = repo.id;
    const chat = activeChat ?? createChat(id);
    const controller = new AbortController();
    request.current = controller;
    followLatest.current = true;
    setAskError("");
    setDraft({ question: text, text: "" });
    setQuestion("");
    try {
      await askStream(id, text, chat.comparison ? { path: chat.comparison.path } : filters, chat.turns, chat.pins, chat.comparison, (message) => {
        if (controller.signal.aborted) return;
        if (message.type === "delta") {
          setDraft((current) => current && { ...current, text: current.text + message.text });
        } else if (message.type === "final") {
          const turn: Turn = { id: newId(), question: text, answer: message.result };
          updateChat(id, chat.id, (saved) => ({
            ...saved,
            title: saved.turns.length === 0 && saved.title === "New chat" ? text.slice(0, 72) : saved.title,
            turns: [...saved.turns, turn].slice(-40),
          }));
        } else if (message.type === "error") {
          setAskError(message.message);
          setQuestion((current) => current || text);
        }
      }, controller.signal, setChecking);
    } catch (error) {
      if (!controller.signal.aborted) {
        setAskError(errorMessage(error));
        setQuestion((current) => current || text);
      }
    } finally {
      if (request.current === controller) {
        request.current = null;
        setDraft(null);
      }
    }
  }

  const scrollToLatest = useCallback(() => {
    if (followLatest.current) conversationEnd.current?.scrollIntoView({ block: "end" });
  }, []);

  useEffect(() => {
    if (view === "chat" && (draft || turns.length)) scrollToLatest();
  }, [draft, turns.length, view, activeChat?.id, scrollToLatest]);

  return (
    <main className="workspace">
      <dialog ref={navigation} id="repository-drawer" className="repository-drawer" aria-label="Repository navigation"
        onClick={(event) => { if (event.target === event.currentTarget) event.currentTarget.close(); }}>
      <RepositoryList signedIn={!!subject} login={() => { navigation.current?.close(); login(); }}
        repos={repos} selected={repo} select={(id) => {
          if (id !== repoId) select(id);
          navigation.current?.close();
        }}
        close={() => navigation.current?.close()} url={url} setUrl={setUrl}
        submit={indexRepository} working={submitting || jobId !== null} job={job}
        error={indexError} listError={listError} retryList={() => { setLoading(true); setListError(""); void loadRepos(); }}
        currentChat={activeChat} historyNotice={historyNotice} requestHistoryAction={requestHistoryAction}
      />
      </dialog>
      {repo && pickerOpen && (
        <ChatPicker chats={repoChats?.chats || []} activeId={activeChat?.id} select={selectChat}
          create={() => { resetConversation(); createChat(repo.id); }}
          rename={(id, title) => updateChat(repo.id, id, (saved) => ({ ...saved, title }))}
          remove={(chat) => requestHistoryAction({ kind: "clear", repo, chat })}
          close={() => setPickerOpen(false)} />
      )}
      {repo && preview && (
        <SourcePreview source={preview} repoId={repo.id} close={() => setPreview(null)} pinFile={pinFile} canPin={canPin} pinnedPaths={pinnedPaths} />
      )}
      {historyAction && (
        <HistoryConfirmation
          action={historyAction} busy={historyBusy} error={historyError}
          close={() => setHistoryAction(null)} confirm={() => void confirmHistoryAction()}
        />
      )}
      <section className="conversation" aria-label="Repository chat">
        <header className="conversation-header">
          <div className="conversation-heading">
            <div>
              {repo && <p className="workspace-label">{repo.owner}</p>}
              <h2>{repo ? <button title="Return to your workspace" onClick={() => select(null)}>{repo.name}</button> : "AskRepo"}</h2>
              {repo?.ready && (
                <IndexDetails key={repo.id + ":" + repo.head_sha + ":" + repo.indexed_at} repo={repo}
                  working={submitting || jobId !== null} refresh={() => void indexUrl(repo.url, false)} />
              )}
            </div>
          </div>
          <div className="header-tools">
            {account}
            {repo && (
              <div className="repo-summary">
                {repo.ready && (
                  <ViewTabs view={view} change={setView} />
                )}
                {ready && repo.ready && <button type="button" className="secondary-button chat-picker-trigger" aria-haspopup="dialog"
                  onClick={() => setPickerOpen(true)}>Chats</button>}
                <a href={githubLink(repo.url)} target="_blank" rel="noreferrer">GitHub ↗</a>
              </div>
            )}
            <button type="button" className="drawer-trigger secondary-button" aria-haspopup="dialog" aria-controls="repository-drawer"
              onClick={() => navigation.current?.showModal()}>
              <span className="drawer-glyph" aria-hidden="true" /> Repositories
              {job && (job.status === "running" || job.status === "queued") && (
                <small className="drawer-progress" aria-label={"Indexing " + job.progress_percent + "%"}>{job.progress_percent}%</small>
              )}
            </button>
          </div>
        </header>
        {notice && <div className="cloud-notice" role="status">{notice} {retry && <button className="text-action" onClick={retry}>Retry</button>}</div>}

        {repo?.ready && view === "files" ? (
          <div key={String(repoId) + view} className="conversation-scroll">
            <FileHistory key={repo.id} repoId={repo.id} ask={(text, scoped) => {
              if (activeChat?.comparison) updateChat(repo.id, activeChat.id, (saved) => ({ ...saved, comparison: undefined }));
              askAboutFile(text, scoped);
            }} pinFile={pinFile} canPin={canPin} pinnedPaths={pinnedPaths} />
          </div>
        ) : repo?.ready && view === "compare" ? (
          <div key={String(repoId) + view} className="conversation-scroll">
            <VersionCompare key={repo.id + ":" + (activeChat?.id || "")} repo={repo}
              selected={activeChat?.comparison} ask={askAboutComparison} />
          </div>
        ) : <div key={String(repoId) + view} className="conversation-scroll" onScroll={({ currentTarget }) => {
          followLatest.current = currentTarget.scrollHeight - currentTarget.scrollTop - currentTarget.clientHeight < 80;
        }}>
          <div className="conversation-content">
            {repo?.ready && !repo.file_index_version && (
              <div className="index-notice">
                <p>Reindex this repository to search its full text-file contents.</p>
                <button className="secondary-button" onClick={() => void indexUrl(repo.url)} disabled={submitting || jobId !== null}>
                  Reindex repository
                </button>
              </div>
            )}
            {!repo && (
              <div className="empty-message start-panel">
                <div className="home-label">Your workspace</div>
                <h3 className="personal-greeting">
                  <span><span>{welcome}{firstName ? "," : "!"}</span></span>{" "}
                  {firstName && <span><span>{firstName}!</span></span>}
                </h3>
                <button type="button" className="index-button start-button" onClick={() => {
                  navigation.current?.showModal();
                  navigation.current?.querySelector<HTMLInputElement>("#repo-url")?.focus();
                }}>
                  Add GitHub repository
                </button>
                {listError && <p role="alert">{listError} <button onClick={() => void loadRepos()}>Retry</button></p>}
                {loading && <p role="status">Loading repositories... The server may take a minute to wake up.</p>}
              </div>
            )}
            {!repo && <RepoReel repos={repos} select={select} />}
            {repo && !repo.ready && (
              <div className="empty-message">
                <h3>This repository needs an index</h3>
                <p>Index {repo.name} to ask about its code and history.</p>
                <button type="button" className="secondary-button" disabled={submitting || jobId !== null}
                  onClick={() => void indexUrl(repo.url)}>Index repository</button>
              </div>
            )}
            {!ready && repo?.ready && <div className="welcome">
              <h3>{subject ? "Opening your chats..." : "Explore this repository"}</h3>

              {!subject && <button className="index-button start-button" onClick={login}>Sign in to chat</button>}
            </div>}
            {ready && !loading && repo?.ready && !turns.length && !draft && (
              <div className="welcome">
                <h3>What do you want to know?</h3>
                <p>Ask about the code, why it changed, or who worked on it.</p>
                <div className="suggestions">
                  {SUGGESTIONS.map(([label, text]) => (
                    <button type="button" key={label} onClick={() => useSuggestion(text)}>
                      <small>{label}</small>
                      <span>{text}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            {activeChat && activeChat.title !== "New chat" && <h3 className="active-chat-title">{activeChat.title}</h3>}
            {repo?.ready && turns.map((turn) => (
              <AnswerMessage key={turn.id} turn={turn} openSource={setPreview} canPin={canPin}
                pinned={pins.some((pin) => pin.id === turn.id)}
                pin={() => addPin({ kind: "answer", title: turn.question.slice(0, 80), text: turn.answer.answer.slice(0, 720) }, turn.id)} />
            ))}
            {draft && (
              <article className="turn turn-streaming">
                <div className="question-bubble">{draft.question}</div>
                <div className="answer-bubble">
                  <div className="answer-header">
                    <h3>AskRepo</h3>
                    <span className="stream-status" role="status">
                      <span className="stream-indicator" aria-hidden="true"><i /><i /><i /></span>
                      {checking ? "Connecting to AskRepo..." : draft.text ? "Writing answer" : "Finding relevant context"}
                    </span>
                  </div>
                  {draft.text && <StreamingAnswer text={draft.text} onReveal={scrollToLatest} />}
                </div>
              </article>
            )}
            <div ref={conversationEnd} />
          </div>
        </div>}

        {ready && repo?.ready && view === "chat" && (
          <div className="composer">
            {activeChat?.comparison ? (
              <div className="comparison-scope">
                <span>Comparing <code>{activeChat.comparison.base.slice(0, 8)}</code> → <code>{activeChat.comparison.head.slice(0, 8)}</code>
                  {activeChat.comparison.path && " · " + activeChat.comparison.path}</span>
                <button type="button" className="text-action" onClick={() => {
                  stop();
                  updateChat(repo.id, activeChat.id, (saved) => ({ ...saved, comparison: undefined }));
                  setFilters({});
                }}>Clear comparison</button>
              </div>
            ) : <QuestionFilters filters={filters} setFilters={setFilters} />}
            <ContextPins key={activeChat?.id || repo.id} pins={pins} add={addPin} remove={(id) => {
              if (activeChat) updateChat(repo.id, activeChat.id, (saved) => ({ ...saved, pins: saved.pins.filter((pin) => pin.id !== id) }));
            }} />
            {askError && <p className="ask-error" role="alert">{askError}</p>}
            <form onSubmit={send}>
              <label className="sr-only" htmlFor="question">Question</label>
              <textarea
                id="question"
                ref={questionInput}
                value={question}
                rows={2}
                maxLength={500}
                placeholder={"Ask about " + repo.name + "…"}
                onChange={(event) => setQuestion(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    event.currentTarget.form?.requestSubmit();
                  }
                }}
              />
              {draft
                ? <button className="secondary-button" type="button" onClick={stop}>Stop</button>
                : <button className="ask-button" disabled={question.trim().length < 3}>Ask <span aria-hidden="true">↑</span></button>}
            </form>
            <p>AskRepo uses recent messages and pinned context. Chats sync to your account.</p>
          </div>
        )}
      </section>
    </main>
  );
}
