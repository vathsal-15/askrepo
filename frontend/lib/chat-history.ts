import type { ContextPin, VersionPair } from "./api";
import type { Turn } from "../app/answer-message";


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
