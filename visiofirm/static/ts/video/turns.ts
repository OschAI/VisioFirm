/**
 * What the page asks of the server about a video's frames and tracks goes one
 * after another: saves, changes and reads. So an answer is never older than
 * something the page has heard of since, and of what is read only the frames
 * edited here and not stored yet are older than the page's own.
 */
import { isSignedOut, onSession } from '../core/session.js';
import { notify, type Note } from '../ui/tray.js';

/** By video, the last of them. */
const last = new Map<number, Promise<unknown>>();

/** Do this after all that was asked before. Never from within a turn: it would wait for itself. */
export function inTurn<T>(videoId: number, work: () => Promise<T>): Promise<T> {
    const next = (last.get(videoId) ?? Promise.resolve()).then(work, work);
    last.set(videoId, next);
    return next;
}

/** What takes no longer than this is not worth a word. */
const PATIENCE_MS = 1000;
let overdue = 0;
let note: Note | null = null;

/** While the person is asked to sign in again, that is what it waits for, and it is said there. */
function sayOverdue(): void {
    if (isSignedOut() || note) return;
    note = notify({
        tone: 'info', stays: true, title: 'Waiting for the server',
        body: 'It has not answered yet. What was asked of this video is done in turn, and goes on by itself.',
    });
}
function takeBack(): void {
    note?.close();
    note = null;
}
onSession((isOut) => {
    if (isOut) takeBack();
    else if (overdue) sayOverdue();
});

/** Wait for what a person asked for, or will see; that it takes long, for itself or for its turn, is said. */
export async function saidIfLong<T>(work: Promise<T>): Promise<T> {
    let isLong = false;
    const timer = window.setTimeout(() => {
        isLong = true;
        overdue++;
        sayOverdue();
    }, PATIENCE_MS);
    try {
        return await work;
    } finally {
        window.clearTimeout(timer);
        if (isLong && !--overdue) takeBack();
    }
}
