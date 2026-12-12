import { annotations, currentImageKey, setSelectedAnnotation, updateTagHighlights } from './globals.js';
import { drawImage } from './annotationDrawing.js';
import { pushToUndoStack } from './annotationCore.js';
import { markBox3DEdited } from './viewModes.js';
export function projectName() {
    // The folder name, which is what the API routes on -- #app-config carries
    // it already, and the URL's last segment is the same thing.
    return JSON.parse(document.getElementById('app-config')?.textContent ?? '{}').projectName
        ?? window.location.pathname.split('/').filter(Boolean).pop();
}
export async function liftToBox3D(region, label) {
    const { api } = await import('./api.js');
    const project = projectName();
    const filename = (currentImageKey ?? '').split('/').pop();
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
    await loadCamera(projectName(), (currentImageKey ?? '').split('/').pop());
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