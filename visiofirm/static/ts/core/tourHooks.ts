/**
 * Where the editors and the guided tours meet. An editor says what the person
 * just did, and how to open its views; it knows nothing else of the tours.
 */

/** What a step can wait for, besides a click on its target. */
export type Deed = 'drawn' | 'approved' | 'saved' | 'turned';
/** The parts of a page only one of which is on screen. */
export type View = 'editor' | 'pictures';

const listeners = new Set<(deed: Deed) => void>();
let openers: Partial<Record<View, () => void | Promise<void>>> = {};

/** The person did `deed`: a tour waiting for it goes on. */
export function did(deed: Deed): void {
    for (const listener of listeners) listener(deed);
}

/** Hear of every deed, until the function returned is called. */
export function onDid(listener: (deed: Deed) => void): () => void {
    listeners.add(listener);
    return () => { listeners.delete(listener); };
}

/** How to make each of the page's views ready for its tour. */
export function setViews(views: typeof openers): void {
    openers = views;
}

export const openView = async (view: View): Promise<void> => openers[view]?.();
