/** The rectangle and 3D box tools: drag a rectangle; with Alt, turn the selected box. */
import { isBox } from '../../core/annotypes/shapes.js';
import { did } from '../../core/tourHooks.js';
import type { Annotation, Point } from '../../core/types.js';
import { pushToUndoStack } from '../annotations.js';
import { clampToImageBounds } from '../geometry.js';
import { readRegionFor } from '../panels/ocr.js';
import { addAnnotations } from '../state/image.js';
import { select, selectDrawn, selection } from '../state/selection.js';
import { TEXT_LABEL, claim, work } from '../state/task.js';
import { inHand, setDraft } from '../state/tool.js';
import { pickAt } from '../picking.js';
import { liftToBox3D } from './box3d.js';
import { isDragged } from './draft.js';
import type { Gesture, Press } from '../shared/gesture.js';
import { selectPicked, turning } from './moveShape.js';

/** The class a shape is drawn with. */
export const labelToDraw = (): string => selection.className ?? (work.type.key === 'text_region' ? TEXT_LABEL : '');

/** A finished shape goes on the image, selected; a text region has its words read, and takes the class picked next. */
export function addDrawn(shape: Annotation): void {
    if (!pushToUndoStack()) return;
    addAnnotations(claim(shape));
    did('drawn');
    if (work.type.key !== 'text_region') {
        selectDrawn(shape);
        return;
    }
    select(shape);
    void readRegionFor(shape);
}

/** Drag a box out from a point of the image, which is at `pressed` on the canvas: a click there selects the shape under it. */
function dragOut(from: Point, pressed: Point): Gesture {
    return {
        move(at) {
            const { draft } = inHand;
            if (!draft || !isBox(draft)) return;
            const to = clampToImageBounds(at.image);
            Object.assign(draft, {
                x: Math.min(from.x, to.x), y: Math.min(from.y, to.y),
                width: Math.abs(to.x - from.x), height: Math.abs(to.y - from.y),
            });
            setDraft(draft);
        },
        end() {
            const { draft, tool } = inHand;
            if (!draft || !isBox(draft)) return;
            setDraft(null);
            if (isDragged(draft)) {
                if (tool === 'box3d') void liftToBox3D(draft, draft.label);
                else addDrawn(draft);
            } else if (tool === 'rect') {
                const picked = pickAt(pressed);
                if (picked) selectPicked(picked);
            }
        },
    };
}

export const pressBox: Press = (at) => {
    if (at.alt && work.type.rotates) return selection.annotation && isBox(selection.annotation) ? turning() : null;
    const from = clampToImageBounds(at.image);
    setDraft({
        type: work.type.rotates ? 'obbox' : 'rect', ...from, width: 0, height: 0,
        rotation: 0, label: labelToDraw(), isPreannotation: false,
    });
    return dragOut(from, at.canvas);
};
