/**
 * Stand a 3D box on the photograph.
 *
 * A 3D project is annotated on the photograph, not only in the point cloud,
 * in two ways that both end here:
 *
 * - **Drag a rectangle.** The depth behind those pixels decides how far away
 *   the object is and how big it has to be to subtend the rectangle. Its
 *   depth and heading are guesses the annotator then adjusts.
 * - **One click (SAM).** The segmentation's outline says exactly which pixels
 *   are the object, so the server fits the box to their depths: sized to the
 *   surface it can see and turned the way the object faces.
 *
 * The server does the measuring, because it already holds the depth map and
 * the camera, and a 16-bit depth PNG loses precision going through a canvas.
 */
import { notifyError } from '../../ui/tray.js';
import type { Annotation, Box3D } from '../../core/types.js';
import { addAnnotations, inView } from '../state/image.js';
import { filenameOf, projectName } from '../state/page.js';
import { selectDrawn } from '../state/selection.js';
import { work } from '../state/task.js';
import { api } from '../../core/api.js';
import { loadCamera } from '../../scene3d/camera.js';
import { pushToUndoStack } from '../annotations.js';
import { did } from '../../core/tourHooks.js';
import { markBox3DEdited } from '../box3dSaves.js';

/** What was outlined on the photograph, in image pixels. */
export interface LiftRegion {
    x: number;
    y: number;
    width: number;
    height: number;
    /** The object's outline, from a one-click segmentation. */
    polygon?: Array<[number, number]>;
}

export async function liftToBox3D(region: LiftRegion, label: string): Promise<Annotation | null> {
    const project = projectName;
    const filename = filenameOf(inView.url);
    const item = inView.editKey;
    const task = work.task.key;
    const body: Record<string, unknown> = {
        x: Math.max(0, region.x), y: Math.max(0, region.y),
        width: region.width, height: region.height,
    };
    if (region.polygon) body.polygon = region.polygon;
    try {
        return await placeBox3D(await api.depth.lift(project, filename, body), label, item, task);
    } catch (error) {
        // Almost always "no depth map yet": say so rather than leaving the
        // annotator wondering why the drag did nothing.
        notifyError('Could not place a 3D box', error);
        return null;
    }
}

/** Add a 3D box the server measured, selected, as a finished drawing; null when `item`, what it was drawn on, is no longer in view. */
export async function placeBox3D(box3d: Box3D, label: string, item: string, task = work.task.key): Promise<Annotation | null> {
    // The camera the wireframe is drawn through; usually cached already.
    await loadCamera(projectName, filenameOf(inView.url));
    if (inView.editKey !== item || !pushToUndoStack()) return null;
    const placed: Annotation = {
        type: 'box3d',
        label,
        task,
        rotation: 0,
        box3d,
        isPreannotation: false,
    };
    addAnnotations(placed);
    // A finished drawing: selecting it, a change of selection, saves it.
    markBox3DEdited();
    // Selected on arrival, so the panel's numbers and the rotate buttons are
    // live on the box just drawn rather than needing a second click.
    selectDrawn(placed);
    did('drawn');
    return placed;
}
