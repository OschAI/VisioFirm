/** Giving a shape the server refused another class, the way on besides deleting it. */
import type { Annotation } from '../core/types.js';
import { edited, pushToUndoStack } from './edits.js';
import { saveFrames } from './saving.js';
import { inView } from './state/frames.js';
import { trackOf } from './state/tracks.js';
import { attributesByScope } from './tracks.js';

/** Give it that class, and save it again. It stays on its track if that is of the class, and keeps the values the class has. */
export function reclass(annotation: Annotation, label: string): void {
    if (annotation.label === label || !inView.annotations.includes(annotation)) return;
    pushToUndoStack();
    if (trackOf(annotation)?.label !== label) delete annotation.track_id;
    annotation.label = label;
    const known = new Set(attributesByScope(label).frame.map(({ key }) => key));
    annotation.attributes = Object.fromEntries(Object.entries(annotation.attributes ?? {}).filter(([key]) => known.has(key)));
    edited();
    void saveFrames();
}
