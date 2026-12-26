/** The range selected on the timeline: what it says, and deleting what is annotated in it. */
import { initPopover, plural, requireId } from '../core/dom.js';
import { vfConfirm } from '../ui/dialog.js';
import { notify, notifyError } from '../ui/tray.js';
import { deleteStored } from './changes.js';
import { savedFirst } from './savedFirst.js';
import { reloadAnnotations } from './saving.js';
import { clip, frameNumber } from './state/clip.js';
import { inView } from './state/frames.js';
import { hasUnsent } from './state/unsent.js';
import { markRange, onRange, range, setRange } from './state/range.js';

const label = requireId('range-label');

function describe(): void {
    const { selected } = range;
    label.textContent = selected ? `Frames ${frameNumber(selected.start)}–${frameNumber(selected.end)}` : 'No range';
}

async function removeInRange(predictions: boolean): Promise<void> {
    const { selected } = range;
    const videoId = clip.id;
    if (!selected || videoId === null) {
        notify({ tone: 'warn', title: 'Select a range on the timeline first', body: 'Shift-drag across it, or use In and Out.' });
        return;
    }
    // Of the video asked about, whichever is open once the answer and the save are in.
    const span = `frames ${frameNumber(selected.start)}–${frameNumber(selected.end)}`;
    const what = predictions ? 'suggestion' : 'annotation';
    try {
        // Others may have drawn there since: what is deleted is what is seen, and counted, here. What is drawn
        // while that is read is on the page and not on the server, which is asked to delete it: once more, then.
        do {
            if (!(await savedFirst('Nothing deleted'))) return;
            await reloadAnnotations();
            if (clip.id !== videoId) return;
        } while (inView.unsaved.size || hasUnsent(videoId));
        const found = inView.all.slice(selected.start, selected.end + 1).flat().filter((annotation) => Boolean(annotation.isPreannotation) === predictions);
        if (!found.length) {
            notify({ tone: 'info', title: `No ${what}s on ${span}` });
            return;
        }
        const confirmed = await vfConfirm({
            title: `Delete ${plural(found.length, what)} on ${span}?`,
            body: 'Undo cannot bring them back.',
            confirm: 'Delete',
            danger: true,
        });
        if (!confirmed) return;
        const deleted = await deleteStored(videoId, found);
        await reloadAnnotations();
        notify({ tone: 'ok', title: `Deleted ${plural(deleted, what)} on ${span}` });
    } catch (error) {
        notifyError('Could not delete', error);
    }
}

export function initRangeBar(): void {
    onRange(describe);
    requireId('mark-in').addEventListener('click', () => markRange('start'));
    requireId('mark-out').addEventListener('click', () => markRange('end'));
    requireId('clear-range').addEventListener('click', () => setRange(null));
    const close = initPopover(requireId('delete-in-range'));
    for (const [id, predictions] of [['remove-segment-annotations', false], ['remove-segment-preannotations', true]] as const) {
        requireId(id).addEventListener('click', () => {
            close();
            void removeInRange(predictions);
        });
    }
}
