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
import { annotations, confidenceThreshold, currentImageKey, isAnnotationLabelHidden, onSelectionChange, selectedAnnotation, selectedClass, setAnnotations, setupType, } from './globals.js';
import { fieldOf, withField } from './camera3d.js';
/** Sample every Nth pixel. Two keeps a 1080p image near 260 000 points. */
const CLOUD_STRIDE = 2;
let mode = 'image';
let viewer = null;
let depthByImage = new Map();
let projectName = '';
/**
 * Whether a 3D box changed since the image was last saved.
 *
 * Edits only mark the image; it is saved once, when the box is finished
 * with: deselected or swapped for another, a box deleted, or the image
 * changed. Switching between Image, Depth and 3D does not save: it is the
 * same image and the same boxes, shown another way.
 *
 * Those saves are drafts. They used to go through Approve, which accepted
 * every proposal on the image above the confidence slider -- nudge one box
 * and the image's other twenty proposals became annotations. A draft keeps
 * untouched proposals as proposals; only Approve (or Save) accepts them.
 */
let editedSinceSave = false;
/**
 * A proposal the annotator edits becomes theirs: it is no longer what the
 * model said, so it is drawn solid and saved as an annotation, while the
 * proposals around it stay proposals.
 */
export function adopt(annotation) {
    if (!annotation?.isPreannotation)
        return;
    annotation.isPreannotation = false;
    delete annotation.confidence;
}
/** The box selected on the photograph, so a change of selection is noticed. */
let lastSelected = null;
/** The same, by index, in the 3D viewer. */
let lastViewerIndex = -1;
/** Note that a 3D box changed; it is saved when the annotator moves on. */
export function markBox3DEdited() {
    editedSinceSave = true;
}
/** Save a draft now if a 3D box changed since the last save. */
export function saveBox3DEdits() {
    if (!editedSinceSave)
        return;
    editedSinceSave = false;
    const name = filename();
    if (!name || !projectName)
        return;
    // Copied now: on a change of image the list is replaced straight after.
    const snapshot = annotations.map((a) => ({ ...a }));
    api.images.saveAnnotations(projectName, name, snapshot, { draft: true }).catch((error) => {
        // Not lost: still in the page, and the next save or Approve sends it.
        editedSinceSave = true;
        console.error('Could not save the 3D boxes as a draft:', error);
    });
}
let redrawCanvas = null;
/**
 * Annotations the current filters keep out of the viewer.
 *
 * The viewer reports its own boxes back on every edit, and those become the
 * image's whole annotation set. Hand it a filtered list without remembering
 * the rest and hiding a class would silently delete every box in it the next
 * time the annotator nudged something.
 */
let withheld = [];
/** Which backend estimates depth. Empty until the catalogue has been read. */
let depthModel = '';
const FIELDS = [
    ['length', 'box3d-length'], ['width', 'box3d-width'], ['height', 'box3d-height'],
    ['cx', 'box3d-cx'], ['cy', 'box3d-cy'], ['cz', 'box3d-cz'],
];
/** Stored in radians, shown and typed in degrees: nobody thinks in radians. */
const ANGLES = ['yaw', 'pitch', 'roll'];
const toDegrees = (radians) => (radians * 180) / Math.PI;
const toRadians = (degrees) => (degrees * Math.PI) / 180;
/** An angle folded into (-180, 180], so ten turns read as the turn they are. */
function wrapDegrees(degrees) {
    const folded = ((degrees + 180) % 360 + 360) % 360 - 180;
    return folded === -180 ? 180 : folded;
}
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
async function depthFor(name, refresh = false) {
    const cached = depthByImage.get(name);
    if (cached && !refresh && (!depthModel || cached.model === depthModel))
        return cached;
    const body = depthModel ? { model: depthModel, refresh } : { refresh };
    const info = await api.depth.estimate(projectName, name, body);
    depthByImage.set(name, info);
    showCamera(info);
    return info;
}
/**
 * Say which camera the cloud is being built with.
 *
 * It matters more than it looks: unprojection is linear in 1/f, so a guessed
 * focal length shears the cloud and every box drawn in it leans with the
 * shear. MoGe infers the camera per image; the YOLO26 heads do not, and then
 * an assumed 60 degree lens is the best there is.
 */
function showCamera(info) {
    const line = byId('depth-camera');
    if (!line)
        return;
    const span = `${info.min_depth.toFixed(1)}-${info.max_depth.toFixed(1)} m`;
    line.textContent = info.camera
        ? `${span} - camera inferred, ${info.camera.hfov_degrees.toFixed(0)} degree lens`
        : `${span} - camera assumed, 60 degree lens`;
}
/** Fill the model picker once; the catalogue does not change under us. */
async function loadDepthModels() {
    const select = byId('depth-model');
    if (!select || select.options.length > 0)
        return;
    let models;
    try {
        models = await api.depth.models(projectName);
    }
    catch {
        return; // the picker stays empty and the server default applies
    }
    for (const model of models) {
        const option = document.createElement('option');
        option.value = model.name;
        option.textContent = model.label;
        option.title = model.note;
        option.selected = model.default;
        select.append(option);
        if (model.default)
            depthModel = model.name;
    }
    select.addEventListener('change', () => {
        depthModel = select.value;
        void reestimate();
    });
    byId('depth-reestimate')?.addEventListener('click', () => void reestimate(true));
}
/** Re-run depth for the current image and rebuild the cloud from it. */
async function reestimate(force = false) {
    const name = filename();
    const button = byId('depth-reestimate');
    if (!name || !viewer)
        return;
    if (button)
        button.disabled = true;
    try {
        await depthFor(name, force);
        await loadCloud(name);
    }
    catch (error) {
        console.error('Could not re-estimate depth:', error.message);
        alert(`Could not re-estimate depth: ${error.message}`);
    }
    finally {
        if (button)
            button.disabled = false;
    }
}
/** Fetch the packed cloud for one image and hand it to the viewer. */
async function loadCloud(name) {
    const { decodeCloud } = await import('./view3d.js');
    const buffer = await api.depth.cloud(projectName, name, { stride: CLOUD_STRIDE });
    viewer?.setCloud(decodeCloud(buffer));
}
/** Whether a box passes the same filters the 2D canvas applies. */
function passesFilters(annotation) {
    if (isAnnotationLabelHidden(annotation.label))
        return false;
    return !annotation.isPreannotation || (annotation.confidence ?? 0) >= confidenceThreshold;
}
/** Push the annotations into the viewer, splitting off the filtered ones. */
function pushBoxes() {
    if (!viewer)
        return;
    const all = annotations;
    withheld = all.filter((annotation) => !passesFilters(annotation));
    viewer.setBoxes(all.filter(passesFilters));
    const hidden = byId('view3d-hidden');
    if (hidden) {
        const count = withheld.filter((a) => a.type === 'box3d').length;
        hidden.textContent = count ? `${count} hidden by filters` : '';
    }
}
/**
 * Re-apply the class and confidence filters to the 3D view.
 *
 * Called from wherever those filters change. The 2D canvas redraws itself on
 * every such change; before this the 3D view just ignored them, so hiding a
 * class or moving the confidence slider did nothing to the boxes in the cloud.
 */
export function refreshBoxFilters() {
    if (mode !== '3d')
        return;
    pushBoxes();
}
function showPanel(box, label) {
    const panel = byId('view3d-panel');
    const chip = byId('view3d-label');
    if (!panel || !chip)
        return;
    // The cloud is the panel's home. On the photograph the box is adjusted
    // by its own handles instead: the panel is 268px of controls over a
    // canvas the annotator is trying to click small targets on, and whichever
    // way it was placed it swallowed the clicks meant for the box.
    panel.classList.toggle('hide', mode !== '3d');
    chip.textContent = box ? label : 'none selected';
    chip.classList.toggle('is-empty', box === null);
    for (const [field, id] of FIELDS) {
        const input = byId(id);
        if (!input)
            continue;
        input.value = box ? String(Number(fieldOf(box, field).toFixed(3))) : '';
        input.disabled = box === null;
    }
    for (const angle of ANGLES) {
        const shown = box ? Number(wrapDegrees(toDegrees(box[angle] ?? 0)).toFixed(1)) : 0;
        const input = byId(`box3d-${angle}`);
        if (input) {
            input.value = box ? String(shown) : '';
            input.disabled = box === null;
        }
        for (const value of queryAll(`.box3d-rotate-value[data-angle="${angle}"]`)) {
            value.textContent = `${shown}\u00b0`;
        }
    }
    for (const button of queryAll('[data-rotate]'))
        button.disabled = box === null;
    const remove = byId('box3d-delete');
    if (remove)
        remove.disabled = box === null;
    // The photograph gets the rotation strip only: the full panel covered the
    // box's own handles there.
    byId('box3d-rotate-bar')?.classList.toggle('hide', mode === '3d' || box === null);
}
function is3D() {
    return setupType === '3D Bounding Box';
}
/**
 * Apply a change to whichever box is selected, in whichever view.
 *
 * The viewer owns the box while it is open, because it is also drawing it;
 * on the photograph there is no viewer and the annotation is edited directly.
 */
function applyToSelected(edit) {
    if (mode === '3d' && viewer) {
        viewer.update(edit);
        return;
    }
    const chosen = selectedAnnotation;
    if (!chosen?.box3d)
        return;
    adopt(chosen);
    chosen.box3d = edit(chosen.box3d);
    showPanel(chosen.box3d, chosen.label);
    redrawCanvas?.();
    markBox3DEdited();
}
let panelBound = false;
function bindPanel() {
    // Bound once. The 3D viewer binds it on first open and a 3D project binds
    // it at start-up; twice would apply every edit twice.
    if (panelBound)
        return;
    panelBound = true;
    for (const [field, id] of FIELDS) {
        const input = byId(id);
        input?.addEventListener('change', () => {
            const value = Number(input.value);
            if (Number.isFinite(value))
                applyToSelected(box => withField(box, field, value));
        });
    }
    byId('box3d-delete')?.addEventListener('click', () => {
        if (mode === '3d' && viewer) {
            viewer.removeSelected();
            saveBox3DEdits();
            return;
        }
        const chosen = selectedAnnotation;
        if (!chosen)
            return;
        setAnnotations(annotations.filter(a => a !== chosen));
        showPanel(null, '');
        redrawCanvas?.();
        // Deleting is an action complete in itself, so it saves straight away.
        markBox3DEdited();
        saveBox3DEdits();
    });
    for (const angle of ANGLES) {
        const input = byId(`box3d-${angle}`);
        input?.addEventListener('change', () => {
            const value = Number(input.value);
            if (input.value !== '' && Number.isFinite(value)) {
                applyToSelected(box => withField(box, angle, toRadians(value)));
            }
        });
    }
    // Turning by hand: a single view does not measure orientation, so it is
    // nudged until the wireframe sits on the object. Shift on the strip's
    // buttons is the fine step.
    for (const button of queryAll('[data-rotate]')) {
        button.addEventListener('click', (event) => {
            const angle = button.dataset.rotate;
            const fine = event.shiftKey && button.dataset.fine;
            const degrees = Number(fine || button.dataset.step);
            if (!ANGLES.includes(angle) || !Number.isFinite(degrees))
                return;
            if (mode === '3d') {
                viewer?.rotateSelected(angle, degrees);
                return;
            }
            applyToSelected(box => withField(box, angle, fieldOf(box, angle) + toRadians(degrees)));
        });
    }
}
async function enter3D() {
    const stage = byId('view3d-stage');
    const name = filename();
    if (!stage || !name)
        return;
    stage.classList.remove('hide');
    // Imported here rather than at the top of the module: three.js is 2.1 MB,
    // and an image project that never opens this view should not pay for it.
    const { View3D } = await import('./view3d.js');
    if (!viewer) {
        viewer = new View3D(stage, {
            onChange: boxes => {
                // Put the filtered-out boxes back: the viewer only ever knew
                // about the visible ones, and this list replaces the image's
                // annotations wholesale.
                setAnnotations([...withheld, ...boxes]);
                markBox3DEdited();
            },
            onSelect: (index, box, label) => {
                // The viewer reports every edit through here too, with the
                // same index; only a change of box ends an edit.
                if (index !== lastViewerIndex) {
                    lastViewerIndex = index;
                    saveBox3DEdits();
                }
                showPanel(box, label);
            },
            currentLabel: () => selectedClass,
        });
        bindPanel();
    }
    viewer.start();
    viewer.fit();
    await loadDepthModels();
    await depthFor(name);
    await loadCloud(name);
    pushBoxes();
    lastViewerIndex = -1;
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
            // The colour-mapped preview, not the stored 16-bit PNG: a browser
            // renders that one as a flat grey smear, because the range is
            // linear in metres and nearly all of it goes to the far field.
            await swapCanvasImage(info.preview_url || info.url, redraw);
        }
        else if (next === 'image') {
            await swapCanvasImage(`/projects/${encodeURIComponent(projectName)}/images/${encodeURIComponent(name)}`, redraw);
        }
        else {
            await enter3D();
        }
        mode = next;
        markActive(next);
        // The panel decides what to show from `mode`, which is only now the
        // new one: drawn any earlier, entering 3D hid the panel it opened.
        if (next === '3d')
            showPanel(null, '');
        else
            showPanel(selectedAnnotation?.box3d ?? null, selectedAnnotation?.label ?? '');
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
    redrawCanvas = options.redraw;
    if (is3D()) {
        bindPanel();
        // The panel follows the canvas as well as the viewer, so a box drawn
        // on the photograph is immediately adjustable.
        onSelectionChange((chosen) => {
            if (mode === '3d')
                return;
            // A drag re-selects the box it is dragging on every move; only a
            // different box, or none, means the annotator is done with it.
            if (chosen !== lastSelected) {
                lastSelected = chosen;
                saveBox3DEdits();
            }
            showPanel(chosen?.box3d ?? null, chosen?.label ?? '');
        });
        // An explicit save covers whatever was pending.
        byId('approve-btn')?.addEventListener('click', () => { editedSinceSave = false; });
        window.addEventListener('beforeunload', (event) => {
            if (editedSinceSave)
                event.preventDefault();
        });
    }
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