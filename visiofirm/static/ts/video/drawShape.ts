/** The rectangle and polygon tools. */
import { isBox, isDrawn, isPath, type PathShape } from '../core/annotypes/shapes.js';
import { did } from '../core/tourHooks.js';
import type { Point } from '../core/types.js';
import type { Gesture, Press } from '../editor/shared/gesture.js';
import { notify } from '../ui/tray.js';
import { addShape } from './edits.js';
import { select, selection } from './state/selection.js';
import { inHand, setDraft } from './state/tool.js';
import { onPicture, toCanvasCoords, viewport } from './state/view.js';

/** How close to its first corner a click ends an outline, in canvas pixels. */
const CLOSES_WITHIN = 12;

export const draftOutline = (): PathShape | null => (inHand.draft && isPath(inHand.draft) ? inHand.draft : null);

/** The class to draw; null when the project has none, which a note then says. */
function labelToDraw(): string | null {
    if (!selection.className) {
        notify({ tone: 'warn', title: 'This project has no classes', body: 'Add a class in project settings first.' });
    }
    return selection.className;
}

function dragOut(from: Point): Gesture {
    return {
        move(at) {
            const { draft } = inHand;
            if (!draft || !isBox(draft)) return;
            const to = onPicture(at.image);
            Object.assign(draft, {
                x: Math.min(from.x, to.x), y: Math.min(from.y, to.y),
                width: Math.abs(to.x - from.x), height: Math.abs(to.y - from.y),
            });
            setDraft(draft);
        },
        end() {
            const { draft } = inHand;
            if (!draft || !isBox(draft)) return;
            setDraft(null);
            if (!isDrawn(draft, viewport.zoom)) return;
            addShape(draft);
            did('drawn');
        },
    };
}

export const pressRect: Press = (at) => {
    const label = labelToDraw();
    if (label === null) return null;
    const from = onPicture(at.image);
    select(null);
    setDraft({ type: 'rect', ...from, width: 0, height: 0, label, rotation: 0, isPreannotation: false });
    return dragOut(from);
};

export const pressPolygon: Press = (at) => {
    const outline = draftOutline();
    const corner = onPicture(at.image);
    if (outline) {
        outline.points.push(corner);
        setDraft(outline);
        return null;
    }
    const label = labelToDraw();
    if (label === null) return null;
    select(null);
    setDraft({ type: 'polygon', points: [corner], closed: false, label, rotation: 0, isPreannotation: false });
    return null;
};

/** Whether a click here ends the outline: on its first corner, once it has three. */
export function closesOutline(at: Point): boolean {
    const outline = draftOutline();
    if (!outline || outline.points.length < 3) return false;
    const first = toCanvasCoords(outline.points[0].x, outline.points[0].y);
    return Math.hypot(at.x - first.x, at.y - first.y) < CLOSES_WITHIN;
}

/** End the outline being drawn: from three points on it becomes an annotation, before that it goes on. */
export function commitPolygon(): void {
    const outline = draftOutline();
    if (!outline || outline.points.length < 3) return;
    setDraft(null);
    outline.closed = true;
    addShape(outline);
    did('drawn');
}
