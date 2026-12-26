/**
 * A session that ended while a page is open: it expired, was revoked, or was
 * signed out of in another tab, where somebody else may have signed in since.
 * The page stays as it is, with all that is not saved; its requests wait while
 * the person is asked to sign in again
 * (`account/signedOut.ts`), and are made then. Said no to, they fail as
 * {@link isSignedOut}, and none is made until the same person is back:
 * under another account they would be somebody else's work.
 */

/** Every request names the person the page was made for; for anybody else the server refuses it: visiofirm/api/page_person.py. */
const person = document.getElementById('vf-workspace')?.dataset;
export const PAGE_USER = 'X-VisioFirm-Page-User';
export const pageUser: Readonly<Record<string, string>> = person?.userId ? { [PAGE_USER]: person.userId } : {};

/** An address that says the same, for what sends no headers: a form, and a page that closes. */
export function forPageUser(address: string): string {
    if (!person?.userId) return address;
    const url = new URL(address, location.href);
    url.searchParams.set('page_user', person.userId);
    return url.href;
}

/** Who the server takes this browser for: the person this page was opened by, somebody else, or nobody. */
export type Who = 'same' | 'other' | 'nobody';

let ended = false;
/** Who else is signed in now, by their username. */
let other: string | null = null;
/** The person said "Not now": requests no longer wait, and nothing asks again by itself. */
let declined = false;
let asked: Promise<boolean> | null = null;
let looking: Promise<Who | null> | null = null;
let ask: (() => Promise<boolean>) | null = null;
const listeners: Array<(isOut: boolean) => void> = [];

/** The session ended, and nobody signed in again since. */
export const isSignedOut = (): boolean => ended;

/** Somebody else who is signed in on this browser now; null when nobody is, or it is not known. */
export const signedInInstead = (): string | null => other;

/** Told when the session is found to have ended, and when the person is back. */
export function onSession(listener: (isOut: boolean) => void): void {
    listeners.push(listener);
}

/** Who asks the person to sign in again: true once they have, false when they would rather not now. */
export function askWith(asks: () => Promise<boolean>): void {
    ask = asks;
}

function setEnded(now: boolean): void {
    if (ended === now) return;
    ended = now;
    declined = false;
    for (const listener of listeners) listener(now);
}

async function look(): Promise<Who | null> {
    try {
        const answer = await fetch('/api/v1/me', { cache: 'no-store' });
        if (answer.status !== 401 && !answer.ok) return null;
        other = null;
        if (answer.status === 401) return 'nobody';
        const { username } = (await answer.json()) as { username: string };
        if (username === person?.username) return 'same';
        other = username;
        return 'other';
    } catch {
        return null;
    }
}

/** Ask the server who is signed in; null when it does not say. */
export async function whoIsIn(): Promise<Who | null> {
    looking ??= look().finally(() => { looking = null; });
    const who = await looking;
    if (who) setEnded(who !== 'same');
    return who;
}

/** Ask the person to sign in again, also after they said no; true once they are back. */
export function signInAgain(): Promise<boolean> {
    if (!ended || !ask) return Promise.resolve(!ended);
    // Asked in a moment, when this is known: a dialog takes the focus from a field, whose change may be a request.
    asked ??= Promise.resolve().then(ask).then((back) => {
        declined = !back;
        return back;
    }).finally(() => { asked = null; });
    return asked;
}

/** Before a request: true when it may be made, which may take until the person is back. */
export async function maySend(): Promise<boolean> {
    if (!ended) return true;
    return declined ? await whoIsIn() === 'same' : signInAgain();
}

/**
 * After something was refused: true when that was for a session that had ended, and the person is back.
 * `forSession` when the server said that it was: then they may have been back before the answer was here.
 */
export async function cameBack(forSession = false): Promise<boolean> {
    if (!ask) return false;
    if (ended) return maySend();
    const who = await whoIsIn();
    return who === 'same' ? forSession : who !== null && maySend();
}
