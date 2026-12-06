/**
 * Switching one image between its three representations.
 *
 * The same photograph, shown three ways: as itself, as the depth the model
 * estimated for it, and as that depth lifted into a point cloud you can orbit.
 * The first two are the 2D canvas with a different source; the third is
 * `View3D`, which only loads when it is first asked for -- three.js and a
 * quarter of a million points are not worth paying for on an image someone
 * only wants to draw a rectangle on.
 */
import { api } from './api.js';
import { byId, queryAll } from './dom.js';
import { annotations, currentImageKey, selectedClass, setAnnotations } from './globals.js';
/** Sample every Nth pixel. Two keeps a 1080p image near 260 000 points. */
const CLOUD_STRIDE = 2;
let mode = 'image';
let viewer = null;
let depthByImage = new Map();
let projectName = '';
let onSave = null;
const FIELDS = [
    ['length', 'box3d-length'], ['width', 'box3d-width'], ['height', 'box3d-height'],
    ['yaw', 'box3d-yaw'], ['cx', 'box3d-cx'], ['cy', 'box3d-cy'], ['cz', 'box3d-cz'],
];
function filename() {
    return (currentImageKey ?? '').split('/').pop() ?? '';
}
function setBusy(busy) {
    for (const button of queryAll('.view-switch-btn'))
        button.disabled = busy;
}
function markActive(active) {
    for (const button of queryAll('.view-switch-btn')) {
        button.classList.toggle('active', button.dataset.view === active);
    }
}
/** The depth map for the current image, estimating it the first time. */
async function depthFor(name) {
    const cached = depthByImage.get(name);
    if (cached)
        return cached;
    const info = await api.depth.estimate(projectName, name, {});
    depthByImage.set(name, info);
    return info;
}
function showPanel(box, label) {
    const panel = byId('view3d-panel');
    const chip = byId('view3d-label');
    if (!panel || !chip)
        return;
    panel.classList.toggle('hide', mode !== '3d');
    chip.textContent = box ? label : 'none selected';
    for (const [field, id] of FIELDS) {
        const input = byId(id);
        if (!input)
            continue;
        input.value = box ? String(Number(box[field].toFixed(3))) : '';
        input.disabled = box === null;
    }
}
function bindPanel() {
    for (const [field, id] of FIELDS) {
        const input = byId(id);
        input?.addEventListener('change', () => {
            const value = Number(input.value);
            if (Number.isFinite(value))
                viewer?.update({ [field]: value });
        });
    }
    byId('box3d-delete')?.addEventListener('click', () => viewer?.removeSelected());
}
async function enter3D() {
    const stage = byId('view3d-stage');
    const name = filename();
    if (!stage || !name)
        return;
    stage.classList.remove('hide');
    // Imported here rather than at the top of the module: three.js is 2.1 MB,
    // and an image project that never opens this view should not pay for it.
    const { View3D, decodeCloud } = await import('./view3d.js');
    if (!viewer) {
        viewer = new View3D(stage, {
            onChange: boxes => {
                // The 3D boxes are the whole annotation set for this project
                // type, so the canvas list and the viewer never diverge.
                setAnnotations(boxes);
                onSave?.();
            },
            onSelect: (_index, box, label) => showPanel(box, label),
            currentLabel: () => selectedClass,
        });
        bindPanel();
    }
    viewer.start();
    viewer.fit();
    await depthFor(name);
    const buffer = await api.depth.cloud(projectName, name, { stride: CLOUD_STRIDE });
    viewer.setCloud(decodeCloud(buffer));
    viewer.setBoxes(annotations);
    showPanel(null, '');
}
function leave3D() {
    viewer?.stop();
    byId('view3d-stage')?.classList.add('hide');
    byId('view3d-panel')?.classList.add('hide');
}
/**
 * Show one representation. Swapping the canvas image is enough for `depth`:
 * every annotation tool keeps working, because the geometry is the same.
 */
export async function setViewMode(next, redraw) {
    const name = filename();
    if (!name)
        return;
    setBusy(true);
    try {
        if (next !== '3d')
            leave3D();
        if (next === 'depth') {
            const info = await depthFor(name);
            await swapCanvasImage(info.url, redraw);
        }
        else if (next === 'image') {
            await swapCanvasImage(`/projects/${encodeURIComponent(projectName)}/images/${encodeURIComponent(name)}`, redraw);
        }
        else {
            await enter3D();
        }
        mode = next;
        markActive(next);
    }
    catch (error) {
        console.error('Could not switch view:', error.message);
        alert(`Could not switch view: ${error.message}`);
    }
    finally {
        setBusy(false);
    }
}
/** Point the canvas at a different source without disturbing the viewport. */
function swapCanvasImage(url, redraw) {
    return new Promise(resolve => {
        const image = new Image();
        image.onload = () => {
            setCurrentCanvasImage(image);
            redraw();
            resolve();
        };
        image.onerror = () => resolve();
        image.src = url;
    });
}
let setCurrentCanvasImage = () => { };
export function initViewModes(options) {
    projectName = options.project;
    setCurrentCanvasImage = options.setImage;
    onSave = options.save;
    for (const button of queryAll('.view-switch-btn')) {
        button.addEventListener('click', () => {
            const next = button.dataset.view;
            if (next && next !== mode)
                void setViewMode(next, options.redraw);
        });
    }
}
/** Called when the annotator moves to another image. */
export function resetViewMode(redraw) {
    depthByImage = new Map();
    if (mode !== 'image')
        void setViewMode('image', redraw);
}
export function currentViewMode() {
    return mode;
}
//# sourceMappingURL=viewModes.js.map