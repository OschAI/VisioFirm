/**
 * The one-click tool: click an object, get its annotation.
 *
 * The click is answered by the server's SAM 2.1 rather than by a model in
 * the browser. In-browser SAM
 * crashed on some GPUs' WebGPU and took seconds per image on the CPU
 * fallback; the server has the GPU, already runs the depth model there, and
 * answers a click in milliseconds once the image is encoded.
 *
 * The server keeps its model loaded only while an editor is open: this page
 * sends a heartbeat while it lives and a release as it closes, and the
 * server drops the model when the last editor has gone.
 */
import { notifyError } from '../../ui/tray.js';
import type { Annotation } from '../../core/types.js';
import { addAnnotations, inView } from '../state/image.js';
import { filenameOf, media, projectName } from '../state/page.js';
import { selectDrawn, selection } from '../state/selection.js';
import { work } from '../state/task.js';
import { pushToUndoStack } from '../annotations.js';
import { placeBox3D } from './box3d.js';
import { paintSegment } from './mask.js';
import { did } from '../../core/tourHooks.js';
import { api } from '../../core/api.js';
import { forPageUser } from '../../core/session.js';

/** This tab, to the server: a random id, made once. */
const CLIENT = typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `tab-${Math.random().toString(36).slice(2)}${Date.now().toString(36)}`;

// Under the server's 90 s staleness limit, with room for one lost beat.
const HEARTBEAT_MS = 30_000;
let heartbeat: number | null = null;
let preparedFor: string | null = null;

function currentFilename(): string {
    return filenameOf(inView.url);
}

/** Keep the server's model while this tab uses it; let it go when the tab closes. */
function startHeartbeat(): void {
    if (heartbeat !== null) return;
    heartbeat = window.setInterval(() => { void api.segment.heartbeat(CLIENT).catch(() => {}); },
                                   HEARTBEAT_MS);
    window.addEventListener('pagehide', () => {
        const body = new Blob([JSON.stringify({ client: CLIENT })], { type: 'application/json' });
        navigator.sendBeacon(forPageUser(api.segment.releaseUrl()), body);
    });
}

/**
 * Load the model and encode the current image ahead of the first click.
 * Called when the one-click tool is picked, and on moving to another image
 * with it picked, so a click only pays for the click.
 */
export function prepareSegmentor(): void {
    const filename = currentFilename();
    if (!filename || preparedFor === filename) return;
    preparedFor = filename;
    startHeartbeat();
    void api.segment.prepare(projectName, filename, CLIENT).catch((error) => {
        preparedFor = null;
        console.warn('One-click model could not be prepared:', error);
    });
}

/** Segment the object under ``point`` (image pixels) and add it as an annotation. */
export async function segmentArea(point: { x: number; y: number }): Promise<Annotation | null> {
    const filename = currentFilename();
    if (!filename) return null;
    startHeartbeat();
    // What was clicked for: another task or class may be in hand once it is answered.
    const { task, type } = work;
    const label = selection.className ?? '';
    // A box lifted from the photograph; a 3D scene's one click is fitted to its points instead.
    const threeD = type.shape === 'box3d' && media === 'image';
    const semantic = type.paints;
    const item = inView.editKey;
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
        // The answer is about the image clicked: another may be in view by now.
        if (inView.editKey !== item) return null;
        if (threeD && result.box3d) return await placeBox3D(result.box3d, label, item, task.key);
        if (semantic) {
            if (result.mask) paintSegment(result.mask, label);
            return null;
        }
        const annotation = type.fromOutline(result, label);
        if (!annotation || !pushToUndoStack()) return null;
        annotation.task = task.key;
        addAnnotations(annotation);
        did('drawn');
        selectDrawn(annotation);
        return annotation;
    } catch (error) {
        notifyError('One-click annotation failed', error);
        return null;
    }
}
