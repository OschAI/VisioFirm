/** What the 3D view is made with: what it asks its editor, and what it tells it. */
import type { Annotation, Box3D } from '../core/types.js';
import type { BoxViewName } from './boxViews.js';
import type { Vec3 } from './sceneFile.js';

/** What a new box is of. */
export type PlacedAs = Pick<Annotation, 'label' | 'task'>;

export interface View3DOptions {
    /** Called whenever a box is added, moved, resized or removed. */
    onChange: (boxes: Annotation[]) => void;
    /** Called when the selection changes, and on every edit of the selected box, so a panel can follow it. */
    onSelect: (index: number, annotation: Annotation | null) => void;
    /** Whether the boxes may be changed: if not, nothing offers to. */
    mayEdit: () => boolean;
    /** Called once before each edit, so it can be undone; false when the boxes may not be changed. */
    beforeEdit: () => boolean;
    /** Called when a drag in the box views that changed the box is let go: a finished edit. */
    afterEdit: () => void;
    /** The class and task in hand, which a box is of from the click that places it; null when no class is picked. */
    placedAs: () => PlacedAs | null;
    /**
     * What a click on the cloud makes with the tool in hand: a plain box, one
     * fitted to the object there, or nothing, the click then selecting.
     */
    adds: () => 'plain' | 'fitted' | null;
    /** The box a click at a point makes, fitted to the object there. Null for none. */
    newBox: (at: Vec3, fitted: boolean) => Promise<Box3D | null>;
    /** Whether the floor grid shows at first. */
    grid: boolean;
    /** Panels to show the selected box from above, the side and the front in. */
    boxViews: Record<BoxViewName, HTMLElement>;
}
