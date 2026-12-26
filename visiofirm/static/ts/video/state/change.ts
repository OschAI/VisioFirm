/** Something the server does to stored objects at this page's request, for the page to do to its copies of them. */
import { succeed } from '../../core/annotypes/identity.js';
import type { Annotation } from '../../core/types.js';

export interface Change {
    /** Which objects it is about. */
    of: (annotation: Annotation) => boolean;
    /** What it makes of one, in place; without this, it deletes them. */
    to?: (annotation: Annotation) => void;
}

/** Copies of these, as they are after it. */
export function changed(annotations: readonly Annotation[], { of, to }: Change): Annotation[] {
    return annotations.flatMap((annotation) => {
        if (!of(annotation)) return [annotation];
        if (!to) return [];
        const copy = { ...annotation };
        succeed(annotation, copy);
        to(copy);
        return [copy];
    });
}

/** The same to the objects themselves. */
export function changeInPlace(annotations: Annotation[], { of, to }: Change): void {
    for (let at = annotations.length - 1; at >= 0; at--) {
        const annotation = annotations[at];
        if (!annotation || !of(annotation)) continue;
        if (to) to(annotation);
        else annotations.splice(at, 1);
    }
}
