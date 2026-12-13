import { annotations, currentImageKey, projectName, setSelectedAnnotation, updateTagHighlights } from './globals.js';
import { api } from './api.js';
import { drawImage } from './annotationDrawing.js';
import { pushToUndoStack } from './annotationCore.js';
import { markBox3DEdited } from './viewModes.js';
export async function liftToBox3D(region, label) {
    const project = projectName;
    const filename = decodeURIComponent((currentImageKey ?? '').split('/').pop() ?? '');
    const body = {
        x: Math.max(0, region.x), y: Math.max(0, region.y),
        width: region.width, height: region.height,
    };
    if (region.polygon)
        body.polygon = region.polygon;
    try {
        return await placeBox3D(await api.depth.lift(project, filename, body), label);
    }
    catch (error) {
        // Almost always "no depth map yet": say so rather than leaving the
        // annotator wondering why the drag did nothing.
        alert(`Could not place a 3D box: ${error.message}`);
        drawImage();
        return null;
    }
}
/** Add a 3D box the server measured, selected, as a finished drawing. */
export async function placeBox3D(box3d, label) {
    const { loadCamera } = await import('./camera3d.js');
    // The camera the wireframe is drawn through; usually cached already.
    await loadCamera(projectName, decodeURIComponent((currentImageKey ?? '').split('/').pop() ?? ''));
    pushToUndoStack();
    const placed = {
        type: 'box3d',
        label,
        rotation: 0,
        box3d,
        isPreannotation: false,
        confidence: null,
    };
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
//# sourceMappingURL=box3dLift.js.map