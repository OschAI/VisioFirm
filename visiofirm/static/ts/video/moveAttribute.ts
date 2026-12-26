/** Dragging where a value of a per-frame attribute begins on the timeline: the frames it now covers get it. */
import { notify, notifyError } from '../ui/tray.js';
import { saveAttribute } from './changes.js';
import { savedFirst } from './savedFirst.js';
import { reloadAnnotations } from './saving.js';
import { clip } from './state/clip.js';
import { requestTimeline } from './state/redraw.js';

/** Frames by their number. */
export interface AttributeMove {
    trackId: number;
    key: string;
    value: unknown;
    /** The value before it. */
    previous: unknown;
    from: number;
    to: number;
}

export async function moveAttribute({ trackId, key, value, previous, from, to }: AttributeMove): Promise<void> {
    const videoId = clip.id;
    if (videoId === null) return;
    try {
        if (!(await savedFirst('Attribute not moved'))) {
            requestTimeline();
            return;
        }
        // Later: the value before it fills the gap up to where it begins now.
        if (to > from) await saveAttribute(videoId, trackId, key, previous, { frame: from, until: 'next' });
        await saveAttribute(videoId, trackId, key, value, { frame: to, until: 'next' });
        await reloadAnnotations();
        notify({ tone: 'ok', title: `Attribute ${key} now starts at frame ${to}` });
    } catch (error) {
        notifyError('Could not move the attribute change', error);
        // The first of the two may have been stored: what the server has is shown.
        await reloadAnnotations().catch(requestTimeline);
    }
}
