/** The conversation in the panel: which one, with which model, how far it is read; and what is remembered of it from page to page. */
import { isRecord } from '../core/json.js';
import { latest } from '../core/latest.js';
import type { Provider, Session } from './api.js';

const STORAGE_KEY = 'vf-assistant';

interface Chat {
    provider: Provider | null;
    /** The project the page is about; empty on the others. */
    project: string;
    /** Null until something is said in a new conversation. */
    session: Session | null;
    /** The last message shown. */
    lastSeq: number;
    open: boolean;
    /** A conversation of before that could not be read: remembered until another one starts. */
    unread: string | null;
}

const state: Chat = { provider: null, project: '', session: null, lastSeq: 0, open: false, unread: null };
export const chat: Readonly<Chat> = state;

/** The conversations opened: an answer for one left since is not shown. */
export const conversations = latest();

export function remembered(): { session?: string; provider?: number; open: boolean } {
    let saved: unknown;
    try {
        saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '{}');
    } catch {
        saved = {};
    }
    const { session, provider, open } = isRecord(saved) ? saved : {};
    return {
        session: typeof session === 'string' ? session : undefined,
        provider: typeof provider === 'number' ? provider : undefined,
        open: open === true,
    };
}

function remember(): void {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
        session: state.session?.id ?? state.unread ?? undefined, provider: state.provider?.id, open: state.open,
    }));
}

/** What the page starts with; nothing is remembered of it yet. */
export function startChat(provider: Provider, project: string, unread: string | null): void {
    Object.assign(state, { provider, project, unread });
}

/** `kept`: for the pages to come, too. */
export function setChatOpen(open: boolean, { kept = true } = {}): void {
    state.open = open;
    if (kept) remember();
}

export function pickProvider(provider: Provider): void {
    state.provider = provider;
    remember();
}

/** Go to another conversation, or a new one. */
export function enterSession(session: Session | null): void {
    conversations.begin();
    Object.assign(state, { session, lastSeq: 0, unread: null });
    remember();
}

/** The new conversation in the panel exists on the server now. */
export function sessionMade(session: Session): void {
    Object.assign(state, { session, unread: null });
    remember();
}

export function sessionChanged(change: Partial<Session>): void {
    if (state.session) state.session = { ...state.session, ...change };
}

export function messageShown(seq: number): void {
    state.lastSeq = Math.max(state.lastSeq, seq);
}

export const isRunning = (): boolean => state.session?.status === 'running' || Boolean(state.session?.running);
