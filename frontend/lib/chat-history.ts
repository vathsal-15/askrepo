import type { ContextPin, VersionPair } from "./api";
import type { Turn } from "../app/answer-message";

export const CHAT_KEY = "askrepo.chats.v2";
const LEGACY_KEY = "askrepo.history.v1";

export type Pin = ContextPin & { id: string };
export type Chat = { id: string; title: string; turns: Turn[]; pins: Pin[]; comparison?: VersionPair & { path?: string } };
export type RepoChats = { activeId: string; chats: Chat[] };
export type ChatHistory = Record<number, RepoChats>;

export function newId() {
  return globalThis.crypto?.randomUUID?.() || Date.now().toString(36) + "-" + Math.random().toString(36).slice(2);
}

export function newChat(): Chat {
  return { id: newId(), title: "New chat", turns: [], pins: [] };
}

export function readChats(fallback: ChatHistory = {}): ChatHistory {
  try {
    const current = localStorage.getItem(CHAT_KEY);
    if (current) return JSON.parse(current) as ChatHistory;
    const legacy = localStorage.getItem(LEGACY_KEY);
    if (!legacy) return fallback;
    return Object.fromEntries(
      Object.entries(JSON.parse(legacy) as Record<number, Turn[]>)
        .filter(([, turns]) => Array.isArray(turns) && turns.length)
        .map(([repoId, turns]) => {
          const chat: Chat = { id: "original-" + repoId, title: "Previous chat", turns, pins: [] };
          return [repoId, { activeId: chat.id, chats: [chat] }];
        }),
    );
  } catch {
    return fallback;
  }
}

export function saveChats(history: ChatHistory) {
  localStorage.setItem(CHAT_KEY, JSON.stringify(history));
  localStorage.removeItem(LEGACY_KEY);
}
