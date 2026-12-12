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
import type { Annotation } from './types.js';
import { annotations, currentImageKey, setSelectedAnnotation, updateTagHighlights } from './globals.js';
import { drawImage } from './annotationDrawing.js';
import { pushToUndoStack } from './annotationCore.js';
import { markBox3DEdited } from './viewModes.js';

export interface LiftRegion {
    x: number;
    y: number;
    width: number;
    height: number;
    /** The object's outline, from a one-click segmentation. */
    polygon?: Array<[number, number]>;
}

export function projectName(): string {
    // The folder name, which is what the API routes on -- #app-config carries
    // it already, and the URL's last segment is the same thing.
    return JSON.parse(document.getElementById('app-config')?.textContent ?? '{}').projectName
        ?? window.location.pathname.split('/').filter(Boolean).pop();
}

export async function liftToBox3D(region: LiftRegion, label: string): Promise<Annotation | null> {
    const { api } = await import('./api.js');
    const project = projectName();
    const filename = (currentImageKey ?? '').split('/').pop();
    const body: Record<string, unknown> = {
        x: Math.max(0, region.x), y: Math.max(0, region.y),
        width: region.width, height: region.height,
    };
    if (region.polygon) body.polygon = region.polygon;
    try {
        return await placeBox3D(await api.depth.lift(project, filename, body), label);
    } catch (error) {
        // Almost always "no depth map yet": say so rather than leaving the
        // annotator wondering why the drag did nothing.
        alert(`Could not place a 3D box: ${(error as Error).message}`);
        drawImage();
        return null;
    }
}

/** Add a 3D box the server measured, selected, as a finished drawing. */
export async function placeBox3D(box3d: Annotation['box3d'], label: string): Promise<Annotation> {
    const { loadCamera } = await import('./camera3d.js');
    // The camera the wireframe is drawn through; usually cached already.
    await loadCamera(projectName(), (currentImageKey ?? '').split('/').pop());
    pushToUndoStack();
    const placed = {
        type: 'box3d',
        label,
        rotation: 0,
        box3d,
        isPreannotation: false,
        confidence: null,
    } as Annotation;
    annotations.push(placed);
    // A finished drawing: selecting it, a change of selection, saves it.
    markBox3DEdited();
    // Selected on arrival, so the panel's numbers and the rotate buttons are
    // live on the box just drawn rather than needing a second click.
    setSelectedAnnotation(placed);
    updateTagHighlights();
    drawImage();
    return placed;
}
