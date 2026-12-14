import { annotations, currentImageKey, selectedClass, setupType, updateTagHighlights, setSelectedAnnotation, projectName } from './globals.js';
import { drawImage } from './annotationDrawing.js';
import { pushToUndoStack } from './annotationCore.js';
import { placeBox3D } from './box3dLift.js';
import { paintSegment } from './maskEditor.js';
import { api } from './api.js';
/** This tab, to the server: a random id, made once. */
const CLIENT = typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `tab-${Math.random().toString(36).slice(2)}${Date.now().toString(36)}`;
// Under the server's 90 s staleness limit, with room for one lost beat.
const HEARTBEAT_MS = 30_000;
let heartbeat = null;
let preparedFor = null;
function currentFilename() {
    return decodeURIComponent((currentImageKey ?? '').split('/').pop() ?? '');
}
/** Keep the server's model while this tab uses it; let it go when the tab closes. */
function startHeartbeat() {
    if (heartbeat !== null)
        return;
    heartbeat = window.setInterval(() => { void api.segment.heartbeat(CLIENT).catch(() => { }); }, HEARTBEAT_MS);
    window.addEventListener('pagehide', () => {
        const body = new Blob([JSON.stringify({ client: CLIENT })], { type: 'application/json' });
        navigator.sendBeacon(api.segment.releaseUrl(), body);
    });
}
/**
 * Load the model and encode the current image ahead of the first click.
 * Called when the one-click tool is picked, and on moving to another image
 * with it picked, so a click only pays for the click.
 */
export function prepareSegmentor() {
    const filename = currentFilename();
    if (!filename || preparedFor === filename)
        return;
    preparedFor = filename;
    startHeartbeat();
    void api.segment.prepare(projectName, filename, CLIENT).catch((error) => {
        preparedFor = null;
        console.warn('One-click model could not be prepared:', error);
    });
}
function toAnnotation(result) {
    if (setupType === 'Segmentation') {
        if (result.polygon.length < 3)
            return null;
        return { type: 'polygon', points: result.polygon.map(([x, y]) => ({ x, y })), closed: true,
            label: selectedClass };
    }
    return {
        type: setupType === 'Oriented Bounding Box' ? 'obbox' : 'rect',
        x: result.x, y: result.y, width: result.width, height: result.height,
        rotation: 0, label: selectedClass,
    };
}
/** Segment the object under ``point`` (image pixels) and add it as an annotation. */
export async function segmentArea(point) {
    const filename = currentFilename();
    if (!filename)
        return null;
    startHeartbeat();
    const threeD = setupType === '3D Bounding Box';
    const semantic = setupType === 'Semantic Segmentation';
    const started = performance.now();
    try {
        const result = await api.segment.click(projectName, filename, {
            client: CLIENT,
            points: [[point.x, point.y]],
            labels: [1],
            // A 3D box is for the whole object: a person, not their jacket.
            whole_object: threeD,
            box3d: threeD,
            // A label map wants the pixels themselves, not their outline.
            mask: semantic,
        });
        console.log(`One-click: ${result.backend} answered in ${Math.round(performance.now() - started)} ms,`
            + ` score ${result.score.toFixed(2)}`);
        if (threeD && result.box3d)
            return await placeBox3D(result.box3d, selectedClass);
        if (semantic) {
            if (result.mask)
                paintSegment(result.mask);
            drawImage();
            return null;
        }
        const annotation = toAnnotation(result);
        if (!annotation)
            return null;
        pushToUndoStack();
        annotations.push(annotation);
        setSelectedAnnotation(null);
        updateTagHighlights();
        drawImage();
        return annotation;
    }
    catch (error) {
        alert(`One-click annotation failed: ${error.message}`);
        return null;
    }
}
//# sourceMappingURL=sam.js.map