/** The steps of a shape being drawn, in either editor: its last point is taken back, or all of it is dropped, and comes back. */
import { SHAPE_NAME, isPath } from '../../core/annotypes/shapes.js';
import type { DraftAnnotation } from '../../core/types.js';
import { notify, type Note } from '../../ui/tray.js';

/** The shape being drawn, as an editor has it. */
export interface Drawing {
    draft(): DraftAnnotation | null;
    put(draft: DraftAnnotation | null): void;
    /** The joints of a pose are placed in an order of their own. */
    pose: {
        takeBack(): void;
        drop(): void;
        /** Go on with this one, after its last joint. */
        resume(draft: DraftAnnotation): void;
    };
    /** Where and when it is: a shape dropped at another moment does not come back. */
    moment(): readonly unknown[];
}

export interface DraftSteps {
    /** Take the last point back; false when nothing is being drawn. */
    takeBack(): boolean;
    drop(): void;
    /** Whether `bringBack` has something to bring. */
    isDropped(): boolean;
    bringBack(): void;
}

export function draftSteps({ draft: drawn, put, pose, moment }: Drawing): DraftSteps {
    let dropped: { draft: DraftAnnotation; at: readonly unknown[] } | null = null;
    let note: Note | null = null;
    const isDropped = (): boolean => dropped !== null && drawn() === null && moment().every((part, index) => part === dropped?.at[index]);
    const bringBack = (): void => {
        if (!dropped || !isDropped()) return;
        const { draft } = dropped;
        dropped = null;
        note?.close();
        if (draft.type === 'keypoints') pose.resume(draft);
        else put(draft);
    };
    return {
        isDropped,
        bringBack,
        takeBack() {
            const draft = drawn();
            if (!draft) return false;
            if (draft.type === 'keypoints') pose.takeBack();
            else if (isPath(draft)) {
                draft.points.pop();
                put(draft.points.length ? draft : null);
            }
            return true;
        },
        drop() {
            const draft = drawn();
            if (!draft) return;
            if (draft.type === 'keypoints') pose.drop();
            else put(null);
            const placed = draft.type === 'keypoints' ? draft.keypoints?.filter(([, , v]) => v > 0) : draft.points;
            // One click is soon made again.
            if ((placed?.length ?? 0) < 2) return;
            dropped = { draft, at: moment() };
            note?.close();
            note = notify({
                tone: 'info', title: `The ${SHAPE_NAME[draft.type]} is dropped`, body: 'Undo brings it back. Enter finishes a shape.',
                actions: [{ label: 'Bring it back', run: bringBack }],
            });
        },
    };
}
