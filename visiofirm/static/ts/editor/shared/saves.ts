/**
 * Every save the editors make, in one place, behind the save chip.
 *
 * Each item (an image in one of its tabs, or a video) is in a state its edits
 * brought it to, and is saved when that very state is the one last saved:
 * an undo and a new edit make another state, not the same one. A save that
 * fails for a reason that may pass (the network, a 5xx) is queued and retried
 * with backoff, and again when the browser is back online; one the server
 * refused stays failed, says why in the tray, and offers Retry. Only a server
 * that cannot be reached is called offline; one that is silent for too long
 * (`limit` in `core/http.ts`) is said not to answer. One that finds the session
 * ended waits for the person to sign in again, and goes through then.
 * Nothing is dropped: the edits stay in the page until a save goes through,
 * and leaving with any unsaved asks first. Every save carries the item's
 * whole state, so saves of one item go one after another, and one that went
 * through makes the older ones still waiting or failed moot: an older draft
 * never lands on top of a newer approval. A save refused because someone
 * else changed the item (412) offers the editor's way to settle it.
 */
import { ApiError, NO_ANSWER, SIGNED_OUT } from '../../core/api.js';
import { isSignedOut, onSession, signInAgain } from '../../core/session.js';
import { vfConfirm } from '../../ui/dialog.js';
import { mountSaveChip, type SaveChip, type SaveLogEntry, type WaitsFor } from '../../ui/saveChip.js';
import { notifyError, type Note, type NoteAction } from '../../ui/tray.js';
import type { Conflict, Refused } from './conflict.js';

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
    why: WaitsFor;
    timer: number;
}

const MAX_BACKOFF_S = 60;
/** Of several reasons to wait, the one that the chip names. */
const TOLD_FIRST: WaitsFor[] = ['offline', 'silent', 'full'];
/** The state each item is in, and the one the server has. */
const current = new Map<string, EditState>();
const saved = new Map<string, EditState>();
/** The state each item was last asked to be saved in, until the server refused that. */
const sent = new Map<string, EditState>();
/** How many edits are unsaved, of the items whose editor says so itself (setEdits). */
const counted = new Map<string, number>();
const discards = new Map<string, number>();
const logs = new Map<string, SaveLogEntry[]>();
const saving = new Set<string>();
/** Saves waiting for the network, retried by themselves. */
const queued = new Map<string, Queued>();
/** Saves the server refused, retried only when asked. */
const failed = new Map<string, { save: Save; reason: string; note: Note; isConflict: boolean }>();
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

const editListeners: Array<(key: string) => void> = [];
const stateListeners: Array<() => void> = [];

/** Told after each edit, undo and redo of `key`. */
export function onEdited(listener: (key: string) => void): void {
    editListeners.push(listener);
}

/** Told when what is saved, and what is not, may have changed: `unsavedKeys` says how it is. */
export function onSaveState(listener: () => void): void {
    stateListeners.push(listener);
}

let chip: SaveChip | null = null;
let shown = '';
/** The answers to the fields of the item in view: saved apart from it, and shown by the same chip. */
let shownAnswers = '';
let label: (key: string) => string = (key) => key;
let settle: (key: string, refused: Refused) => Conflict = () => ({ actions: [] });
/** What the items' answers are called, and how a conflict about them is settled. */
const answers = new Map<string, AnswersNote>();

/** What an editor adds to the note about a save that was refused: which part of the item it is, and a way to it. */
export interface FailureNote {
    body?: string;
    actions?: NoteAction[];
}
let explain: (key: string) => FailureNote = () => ({});

/** What the notes about an item's answers say and offer. */
export interface AnswersNote {
    name: string;
    conflict: (refused: Refused) => Conflict;
}

/** Why a save is to wait. Not reached at all, fetch() fails with a TypeError, and only then. */
function whyItWaits(error: unknown): WaitsFor {
    if (error instanceof TypeError) return 'offline';
    const code = error instanceof ApiError ? error.code : null;
    return code === NO_ANSWER ? 'silent' : code === 'insufficient_storage' ? 'full' : 'waiting';
}
/** Nothing was heard of the server, or it no longer knows who asks: another request now would fare no better. */
export const isUnheard = (error: unknown): boolean => ['offline', 'silent'].includes(whyItWaits(error))
    || (error instanceof ApiError && error.code === SIGNED_OUT);
/** Whether what failed may pass by itself: the network, a server that is silent, down or busy. */
export const retryable = (error: unknown): boolean => isUnheard(error)
    || (error instanceof ApiError && (error.code === SIGNED_OUT || error.status >= 500 || error.status === 408 || error.status === 429));

/** Refused, since the item was changed after the page read it. */
export const isStale = (error: unknown): boolean => error instanceof ApiError && error.status === 412;

/** What the chip speaks of. */
const inView = (): string[] => (shownAnswers ? [shown, shownAnswers] : [shown]);
const logOf = (keys: string[]): SaveLogEntry[] => keys.flatMap((key) => logs.get(key) ?? []).sort((a, b) => a.at - b.at);

/** What the chip says for the item in view. */
function refresh(): void {
    for (const listener of stateListeners) listener();
    if (!chip) return;
    const keys = inView();
    const failure = keys.map((key) => failed.get(key)).find((one) => one !== undefined);
    const last = logOf(keys).at(-1);
    const count = keys.reduce((sum, key) => sum + unsavedEdits(key), 0);
    if (isSignedOut() && (count || saving.size || queued.size || failure)) chip.set({ kind: 'signedout' });
    else if (keys.some((key) => saving.has(key))) chip.set({ kind: 'saving' });
    else if (failure) chip.set({ kind: 'error', reason: failure.reason });
    else if (queued.size) {
        const reasons = new Set([...queued.values()].map(({ why }) => why));
        chip.set({ kind: TOLD_FIRST.find((why) => reasons.has(why)) ?? 'waiting', queued: queued.size });
    }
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
    refresh();
    for (const listener of editListeners) listener(key);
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
    refresh();
}

export const unsavedEdits = (key: string): number =>
    counted.get(key) ?? stepsBetween(editState(key), saved.get(key) ?? null);

/** `key` has edits that no save was made of. */
export const isUnsent = (key: string): boolean => unsavedEdits(key) > 0 && sent.get(key) !== editState(key);

/** Somebody else changed `key`, and the person has not said yet whose stays. */
export const isInConflict = (key: string): boolean => failed.get(key)?.isConflict === true;

/** A save of `key` is being sent, or will be again: what was read from the server may be of before it. */
export const isOnItsWay = (key: string): boolean => saving.has(key) || queued.has(key);

/** The items with a save on its way, waiting for the network, or refused. */
export const pendingSaves = (): Set<string> => new Set([...saving, ...queued.keys(), ...failed.keys()]);

/** The items with work that the server lacks, but for the one the chip speaks of. */
export const unsavedKeys = (): string[] =>
    [...new Set([...current.keys(), ...pendingSaves()])].filter((key) => key !== shown && (unsavedEdits(key) > 0 || pendingSaves().has(key)));

/** Forget `key`'s edits: they were thrown away, or replaced from the server. */
export function discardEdits(key: string): void {
    current.delete(key);
    saved.delete(key);
    sent.delete(key);
    discards.set(key, (discards.get(key) ?? 0) + 1);
    refresh();
}

/** The chip follows this item now. */
export function showSavesOf(key: string): void {
    shown = key;
    refresh();
}

/** And these answers beside it, by their key; empty for none. */
export function showAnswersOf(key: string, note?: AnswersNote): void {
    shownAnswers = key;
    if (note) answers.set(key, note);
    refresh();
}

function retryLater(key: string, save: Save, attempt: number, why: WaitsFor): void {
    window.clearTimeout(queued.get(key)?.timer);
    const delay = Math.min(MAX_BACKOFF_S, 2 ** attempt) * 1000;
    queued.set(key, { ...save, attempt, why, timer: window.setTimeout((): void => { void flush(key); }, delay) });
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
    refresh();
}

/** What is asked about a save the server refused for a change it was not made on; null for any other failure. */
const conflictOf = (error: unknown, retry: () => void, ask: (refused: Refused) => Conflict): Conflict | null =>
    (error instanceof ApiError && isStale(error) ? ask({ tag: String(error.context.current_etag), retry }) : null);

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
            retryLater(key, save, tries + 1, whyItWaits(error));
        } else {
            const retry = (): void => void attempt(key, save, 0);
            const count = unsavedEdits(key);
            const about = answers.get(key);
            const name = about?.name ?? label(key);
            const conflict = conflictOf(error, retry, about?.conflict ?? ((refused) => settle(key, refused)));
            const changed = `${conflict?.by ?? 'someone'} changed`;
            const note = conflict
                ? notifyError(`Not saved: ${changed} ${name}`, error, {
                    body: `${count ? `Your ${count} edit${count === 1 ? ' is' : 's are'}` : 'Your work is'} kept in this tab.`,
                    actions: conflict.actions,
                })
                : notifyError(`Not saved: ${name}`, error, { retry, ...(about ? {} : explain(key)) });
            if (sent.get(key) === save.covers) sent.delete(key);
            failed.set(key, { save, reason: conflict ? `${changed} it` : reasonText(error), note, isConflict: conflict !== null });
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
    sent.set(key, editState(key));
    return attempt(key, { what, draft, run, seq: issued, covers: editState(key), discards: discards.get(key) ?? 0 }, 0);
}

function unsavedSummary(): { count: number; items: number } {
    const dirty = [...new Set([...current.keys(), ...counted.keys()])].filter((key) => unsavedEdits(key));
    const items = new Set([...dirty, ...pendingSaves()]);
    return { count: dirty.reduce((sum, key) => sum + unsavedEdits(key), 0), items: items.size };
}

/** A server that takes longer than this does not hold up who leaves: they are asked. */
const LEAVES_WITHIN_MS = 3000;

/** Whether all is saved once the saves on their way have come through. */
async function allSaved(): Promise<boolean> {
    const patience = new Promise((resolve) => { window.setTimeout(resolve, LEAVES_WITHIN_MS); });
    await Promise.race([Promise.all(lastSave.values()), patience]);
    return !unsavedSummary().items;
}

/**
 * Put the chip in `host`, and guard the way out: the browser's own prompt
 * when the tab closes, VisioFirm's when a link inside the app is followed.
 * `name` turns an item's key into what the person calls it; `conflict`
 * offers the ways to settle a save someone else's change refused; `refused` tells more of one the server refused;
 * `keep` saves what the editor saves by itself, now that the page is left.
 */
export function initEditorSaves(host: HTMLElement, name: (key: string) => string, { conflict, refused, keep }: {
    conflict?: (key: string, refused: Refused) => Conflict; refused?: (key: string) => FailureNote; keep?: () => void;
}): void {
    label = name;
    if (conflict) settle = conflict;
    if (refused) explain = refused;
    chip = mountSaveChip(host, {
        retry: () => {
            if (isSignedOut()) {
                void signInAgain();
                return;
            }
            for (const key of inView()) {
                const failure = failed.get(key);
                if (failure) void attempt(key, failure.save, 0);
            }
            for (const key of [...queued.keys()]) void flush(key);
        },
        log: () => logOf(inView()),
    });
    refresh();
    const sendWaiting = (): void => { for (const key of [...queued.keys()]) void flush(key); };
    window.addEventListener('online', sendWaiting);
    onSession((isOut) => {
        refresh();
        if (!isOut) sendWaiting();
    });
    window.addEventListener('beforeunload', (event) => {
        keep?.();
        if (unsavedSummary().items) event.preventDefault();
    });
    document.addEventListener('click', (event) => {
        const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>('a[href]') : null;
        if (!link || link.target === '_blank' || link.hasAttribute('download') || event.defaultPrevented
            || event.ctrlKey || event.metaKey || event.shiftKey || link.origin !== location.origin
            || (link.pathname === location.pathname && link.search === location.search)) return;
        if (!unsavedSummary().items) return;
        event.preventDefault();
        keep?.();
        void leave(link.href, keep !== undefined);
    });
}

/** Go to another page: at once when what is on its way is saved, else once the person said so. */
async function leave(href: string, waits: boolean): Promise<void> {
    if (!(waits && await allSaved())) {
        const { count, items } = unsavedSummary();
        const leaves = await vfConfirm({
            title: 'Leave with unsaved edits?',
            body: `${count ? `${count} edit${count === 1 ? '' : 's'} on ` : ''}${items} item${items === 1 ? '' : 's'} `
                + 'are not saved. They are lost if you leave now.',
            confirm: 'Leave without saving',
            cancel: 'Stay',
            danger: true,
        });
        if (!leaves) return;
    }
    for (const kept of [current, counted, saving, queued, failed]) kept.clear();
    location.href = href;
}
