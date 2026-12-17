/**
 * Every save the editors make, in one place, behind the save chip.
 *
 * Each item (an image in one of its tabs, or a video) is in a state its edits
 * brought it to, and is saved when that very state is the one last saved:
 * an undo and a new edit make another state, not the same one. A save that
 * fails for a reason that may pass (the network, a 5xx) is queued and retried
 * with backoff, and again when the browser is back online; one the server
 * refused stays failed, says why in the tray, and offers Retry.
 * Nothing is dropped: the edits stay in the page until a save goes through,
 * and leaving with any unsaved asks first. Every save carries the item's
 * whole state, so saves of one item go one after another, and one that went
 * through makes the older ones still waiting or failed moot: an older draft
 * never lands on top of a newer approval. A save refused because someone
 * else changed the item (412) offers the editor's way to settle it.
 */
import { ApiError } from './api.js';
import { vfConfirm } from './ui/dialog.js';
import { mountSaveChip, type SaveChip, type SaveLogEntry } from './ui/saveChip.js';
import { notifyError, type Note, type NoteAction } from './ui/tray.js';

/**
 * One state of an item: the one an edit made it from, and how many edits deep
 * it is. Undo and redo go back to the states they show.
 */
export interface EditState {
    readonly from: EditState | null;
    readonly depth: number;
}

interface Save {
    /** "Draft, 3 objects" for the log. */
    what: string;
    draft: boolean;
    run: () => Promise<void>;
    /** Its place among the item's saves: a later one that went through makes it moot. */
    seq: number;
    /** The item's state when it was made: what it saves. */
    covers: EditState;
    /** How many times the item's edits had been discarded then: a later discard already let them go. */
    discards: number;
}

interface Queued extends Save {
    attempt: number;
    timer: number;
}

const MAX_BACKOFF_S = 60;
/** The state each item is in, and the one the server has. */
const current = new Map<string, EditState>();
const saved = new Map<string, EditState>();
/** How many edits are unsaved, of the items whose editor says so itself (setEdits). */
const counted = new Map<string, number>();
const discards = new Map<string, number>();
const logs = new Map<string, SaveLogEntry[]>();
const saving = new Set<string>();
/** Saves waiting for the network, retried by themselves. */
const queued = new Map<string, Queued>();
/** Saves the server refused, retried only when asked. */
const failed = new Map<string, { save: Save; reason: string; note: Note }>();
/** Each item's last save, which the next one waits for. */
const lastSave = new Map<string, Promise<boolean>>();
let issued = 0;
/** The seq of each item's latest save that went through. */
const landed = new Map<string, number>();

const landedListeners: Array<(key: string) => void> = [];

/** Told after a save of `key` went through. */
export function onSaved(listener: (key: string) => void): void {
    landedListeners.push(listener);
}

let chip: SaveChip | null = null;
let shown = '';
let label: (key: string) => string = (key) => key;
let settle: (key: string, retry: () => void) => NoteAction[] = () => [];

/** Whether what failed may pass by itself: the network, a server that is down or busy. */
export const retryable = (error: unknown): boolean =>
    !(error instanceof ApiError) || error.status >= 500 || error.status === 408 || error.status === 429;

/** What the chip says for the item in view. */
function refresh(): void {
    if (!chip) return;
    const failure = failed.get(shown);
    const log = logs.get(shown) ?? [];
    const last = log[log.length - 1];
    const count = unsavedEdits(shown);
    if (saving.has(shown)) chip.set({ kind: 'saving' });
    else if (failure) chip.set({ kind: 'error', reason: failure.reason });
    else if (queued.size) chip.set({ kind: 'offline', queued: queued.size });
    else if (count) chip.set({ kind: 'dirty', edits: count });
    else if (last?.ok) chip.set({ kind: 'saved', at: last.at, draft: last.draft });
    else chip.set({ kind: 'clean' });
}

function record(key: string, { what, draft }: Save, ok: boolean): void {
    const log = logs.get(key) ?? [];
    log.push({ at: Date.now(), what: ok ? what : `${what}: failed`, draft, ok });
    logs.set(key, log.slice(-20));
}

/** The state `key` is in: the saved one, until it is edited. */
export function editState(key: string): EditState {
    let state = current.get(key);
    if (!state) {
        state = { from: null, depth: 0 };
        current.set(key, state);
        saved.set(key, state);
    }
    return state;
}

/** `key` is in another state now: one it was in before, after an undo or a redo. */
export function enterState(key: string, state: EditState): void {
    editState(key);
    current.set(key, state);
    if (key === shown) refresh();
}

/** One more edit on `key`. */
export function noteEdit(key: string): void {
    const from = editState(key);
    enterState(key, { from, depth: from.depth + 1 });
}

/** A moment in an item's life, for `changedSince`. */
export interface Mark {
    state: EditState;
    landed: number;
}

export const markOf = (key: string): Mark => ({ state: editState(key), landed: landed.get(key) ?? 0 });

/** `key` was edited, or a save of it went through, after `mark`: what was read from the server since then is older than the page. */
export const changedSince = (key: string, mark: Mark): boolean =>
    editState(key) !== mark.state || (landed.get(key) ?? 0) !== mark.landed;

/** How many edits and undos lie between two states: none, only when they are the same one. */
function stepsBetween(a: EditState | null, b: EditState | null): number {
    let steps = 0;
    while (a !== b) {
        if (a && (!b || a.depth >= b.depth)) a = a.from;
        else if (b) b = b.from;
        steps += 1;
    }
    return steps;
}

/** Say how many unsaved edits `key` has, for an editor that counts them itself (the video's frames). */
export function setEdits(key: string, count: number): void {
    counted.set(key, count);
    if (key === shown) refresh();
}

export const unsavedEdits = (key: string): number =>
    counted.get(key) ?? stepsBetween(editState(key), saved.get(key) ?? null);

/** The items with a save on its way, waiting for the network, or refused. */
export const pendingSaves = (): Set<string> => new Set([...saving, ...queued.keys(), ...failed.keys()]);

/** Forget `key`'s edits: they were thrown away, or replaced from the server. */
export function discardEdits(key: string): void {
    current.delete(key);
    saved.delete(key);
    discards.set(key, (discards.get(key) ?? 0) + 1);
    if (key === shown) refresh();
}

/** The chip follows this item now. */
export function showSavesOf(key: string): void {
    shown = key;
    refresh();
}

function retryLater(key: string, save: Save, attempt: number): void {
    window.clearTimeout(queued.get(key)?.timer);
    const delay = Math.min(MAX_BACKOFF_S, 2 ** attempt) * 1000;
    queued.set(key, { ...save, attempt, timer: window.setTimeout((): void => { void flush(key); }, delay) });
}

async function flush(key: string): Promise<void> {
    const entry = queued.get(key);
    if (!entry) return;
    window.clearTimeout(entry.timer);
    queued.delete(key);
    await attempt(key, entry, entry.attempt);
}

function attempt(key: string, save: Save, tries: number): Promise<boolean> {
    const previous = lastSave.get(key) ?? Promise.resolve(true);
    const next = previous.then(() => send(key, save, tries));
    lastSave.set(key, next);
    return next;
}

/** A later save of `key` went through: this one has nothing left to send. */
const moot = (key: string, save: Save): boolean => save.seq < (landed.get(key) ?? 0);

/** Drop `key`'s saves that a later one made moot, waiting or failed. */
function dropMoot(key: string): void {
    const waiting = queued.get(key);
    if (waiting && moot(key, waiting)) {
        window.clearTimeout(waiting.timer);
        queued.delete(key);
    }
    const failure = failed.get(key);
    if (failure && moot(key, failure.save)) forgetFailure(key);
}

/** Let go of `key`'s failed save: the editor settled it another way (a merge, a reload). */
export function forgetFailure(key: string): void {
    failed.get(key)?.note.close();
    failed.delete(key);
    if (key === shown) refresh();
}

async function send(key: string, save: Save, tries: number): Promise<boolean> {
    if (moot(key, save)) return true;
    saving.add(key);
    failed.get(key)?.note.close();
    failed.delete(key);
    refresh();
    try {
        await save.run();
        // Edits made after it was taken are still unsaved; none are, if the
        // page has since replaced its copy with the server's (as a submit does).
        if ((discards.get(key) ?? 0) === save.discards) saved.set(key, save.covers);
        landed.set(key, save.seq);
        dropMoot(key);
        record(key, save, true);
        for (const listener of landedListeners) listener(key);
        return true;
    } catch (error) {
        record(key, save, false);
        if (retryable(error)) {
            retryLater(key, save, tries + 1);
        } else {
            const retry = (): void => void attempt(key, save, 0);
            const conflict = error instanceof ApiError && error.status === 412;
            const count = unsavedEdits(key);
            const note = conflict
                ? notifyError(`Not saved: someone changed ${label(key)}`, error, {
                    body: `${count ? `Your ${count} edit${count === 1 ? ' is' : 's are'}` : 'Your work is'} kept in this tab.`,
                    actions: settle(key, retry),
                })
                : notifyError(`Not saved: ${label(key)}`, error, { retry });
            failed.set(key, { save, reason: conflict ? 'someone changed it' : reasonText(error), note });
        }
        return false;
    } finally {
        saving.delete(key);
        refresh();
    }
}

const reasonText = (error: unknown): string => (error instanceof Error ? error.message : String(error));

/**
 * Save `key` through the chip: true once the server has it. A failure is
 * queued or reported here, so callers need not catch.
 */
export function trackSave(key: string, what: string, draft: boolean, run: () => Promise<void>): Promise<boolean> {
    issued += 1;
    return attempt(key, { what, draft, run, seq: issued, covers: editState(key), discards: discards.get(key) ?? 0 }, 0);
}

function unsavedSummary(): { count: number; items: number } {
    const dirty = [...new Set([...current.keys(), ...counted.keys()])].filter((key) => unsavedEdits(key));
    const items = new Set([...dirty, ...pendingSaves()]);
    return { count: dirty.reduce((sum, key) => sum + unsavedEdits(key), 0), items: items.size };
}

/**
 * Put the chip in `host`, and guard the way out: the browser's own prompt
 * when the tab closes, VisioFirm's when a link inside the app is followed.
 * `name` turns an item's key into what the person calls it; `conflict`
 * offers the ways to settle a save someone else's change refused, given the
 * save's retry.
 */
export function initEditorSaves(host: HTMLElement, name: (key: string) => string,
                                conflict?: (key: string, retry: () => void) => NoteAction[]): void {
    label = name;
    if (conflict) settle = conflict;
    chip = mountSaveChip(host, {
        retry: () => {
            const failure = failed.get(shown);
            if (failure) void attempt(shown, failure.save, 0);
            for (const key of [...queued.keys()]) void flush(key);
        },
        log: () => logs.get(shown) ?? [],
    });
    refresh();
    window.addEventListener('online', () => { for (const key of [...queued.keys()]) void flush(key); });
    window.addEventListener('beforeunload', (event) => {
        if (unsavedSummary().items) event.preventDefault();
    });
    document.addEventListener('click', (event) => {
        const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>('a[href]') : null;
        if (!link || link.target === '_blank' || link.hasAttribute('download') || event.defaultPrevented
            || event.ctrlKey || event.metaKey || event.shiftKey || link.origin !== location.origin
            || (link.pathname === location.pathname && link.search === location.search)) return;
        const { count, items } = unsavedSummary();
        if (!items) return;
        event.preventDefault();
        void vfConfirm({
            title: 'Leave with unsaved edits?',
            body: `${count ? `${count} edit${count === 1 ? '' : 's'} on ` : ''}${items} item${items === 1 ? '' : 's'} `
                + 'are not saved. They are lost if you leave now.',
            confirm: 'Leave without saving',
            cancel: 'Stay',
            danger: true,
        }).then((leave) => {
            if (!leave) return;
            current.clear();
            counted.clear();
            saving.clear();
            queued.clear();
            failed.clear();
            location.href = link.href;
        });
    });
}
