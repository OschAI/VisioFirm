/** What a person is asked when a save is refused since the item was changed meanwhile, in every editor. */
import { plural } from '../../core/dom.js';
import { notify, type Note, type NoteAction } from '../../ui/tray.js';
import type { Merged, Side } from './merging.js';

/** The save that was refused: the tag of what the server has now, which is what is asked about, and the way to send it again. */
export interface Refused {
    tag: string;
    retry: () => void;
}

export interface Conflict {
    /** Who changed it, where that is known: "tracking". */
    by?: string;
    actions: NoteAction[];
}

export interface Answers {
    /** Check the next save against this tag. A change after it is asked about again. */
    expect: (tag: string) => void;
    /** Put theirs beside one's own; it closes the question itself, too. */
    merge?: () => void;
    /** It closes the question itself, once theirs are here: until then one's own are all there is. */
    takeTheirs?: () => void;
}

export function whoseStays({ tag, retry }: Refused, { expect, merge, takeTheirs }: Answers): NoteAction[] {
    const actions: NoteAction[] = [{ label: 'Overwrite', primary: !merge, run: () => { expect(tag); retry(); } }];
    if (merge) actions.unshift({ label: 'Compare & merge', primary: true, keep: true, run: merge });
    if (takeTheirs) actions.push({ label: 'Take theirs', keep: true, run: takeTheirs });
    return actions;
}

/** Say what became of an item, the image or the video, that was merged, and `then` what to do. */
export function sayMerged({ taken, gone }: Pick<Merged, 'taken' | 'gone'>, item: string, then: string): void {
    const deleted = gone ? `${plural(gone, 'object')} they deleted ${gone === 1 ? 'is' : 'are'} gone here too. ` : '';
    notify({
        tone: 'info',
        title: taken || gone ? `Their changes are in the ${item}` : 'Their save has nothing yours lacks',
        body: `${deleted}${then}`,
    });
}

/** What is asked about each item, for as long as it is not answered. */
const questions = new Map<string, Note[]>();
/** An answer goes by the shapes of the item: they are to stay known when it is read again. */
export const isAsked = (key: string): boolean => questions.get(key)?.some(({ element }) => element.isConnected) ?? false;

/**
 * Say what both decided, each otherwise: nothing of either is thrown away until it is said whose stays. `keep` does
 * that, and tells whether it could.
 */
export function askWhose({ asked, onlyTheirs, unclear }: Merged, key: string, where: string, keep: (side: Side) => Promise<boolean>): Note | null {
    if (!asked.length) return null;
    const classes = [...new Set(asked)].join(', ');
    const settle = async (side: Side): Promise<void> => {
        if (!await keep(side)) return;
        notify({ tone: 'ok', title: `${side === 'mine' ? 'Yours' : 'Theirs'} is kept on ${classes} in ${where}`, body: 'Undo takes it back. The next save stores it.' });
    };
    const note = notify({
        tone: 'warn', stays: true,
        title: `You and someone else decided differently on ${classes} in ${where}`,
        body: (onlyTheirs ? 'Where there is room for one only, theirs is what you see and what a save keeps.'
            : 'What each of you has is there, and a save keeps it, until you say whose stays.')
            + (unclear ? ' Where objects are too close to tell which is which, all of theirs stay.' : ''),
        actions: [
            { label: 'Keep theirs', primary: true, run: () => void settle('theirs') },
            { label: 'Keep mine', run: () => void settle('mine') },
        ],
    });
    questions.set(key, [...questions.get(key) ?? [], note]);
    return note;
}

/** One step over a merge in the history of an item; it gives the step back. */
export type Turn = () => Turn;

/**
 * Ask about a merge, and make the step back over it: the item is again what
 * was read before, so that a save of it is refused as it was and says so,
 * rather than go over what the other person did. The step forward asks again.
 */
export function askAndTurn<V>(before: V, now: () => V, hold: (version: V) => void, ask: () => Note | null): Turn {
    let note = ask();
    const turn = (to: V, forward: boolean): Turn => () => {
        const from = now();
        hold(to);
        note?.close();
        note = forward ? ask() : null;
        return turn(from, !forward);
    };
    return turn(before, false);
}
