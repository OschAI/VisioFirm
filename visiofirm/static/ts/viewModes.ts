/**
 * Switching one image between its three representations, and showing 3D scenes.
 *
 * The same photograph, shown three ways: as itself, as the depth the model
 * estimated for it, and as that depth lifted into a point cloud you can orbit.
 * The first two are the 2D canvas with a different source; the third is
 * `View3D`, which only loads when it is first asked for -- three.js and a
 * quarter of a million points are not worth paying for on an image someone
 * only wants to draw a rectangle on.
 *
 * A 3D Scene project has only the third: its scenes are point clouds and
 * meshes to begin with, and the same viewer, panel and saving rules serve it.
 *
 * While the viewer shows, it is the editor's canvas: the tools, buttons and
 * keys change the annotations as they always do, and the viewer is handed
 * them to show (see `OtherView`) instead of the canvas redrawing them.
 */

import { api } from './api.js';
import { byId, formatBytes, initPopover, queryAll } from './dom.js';
import {
    annotations, isAnnotationVisible, currentImageKey, gridEnabled, mode as tool,
    onSelectionChange, selectedAnnotation, selectedClass, setAnnotations, setOtherView, setSelectedAnnotation,
    setupType,
} from './globals.js';
import type { Annotation, Box3D, DepthInfo, DepthModel, SceneInfo, SceneUp } from './types.js';
import type { BoxAngles, ColourMode, SceneFrame, View3D } from './view3d.js';
import { axisDirection, fieldOf, withField, type Box3DField, type HandleAxis } from './camera3d.js';
import { pushToUndoStack } from './annotationCore.js';
import { SceneCache, type ScenePayload, type Vec3 } from './sceneData.js';
import { createLoaderMark } from './spinnerLoader.js';
import { bindSlider } from './slider.js';

export type ViewMode = 'image' | 'depth' | '3d';

/** Sample every Nth pixel. Two keeps a 1080p image near 260 000 points. */
const CLOUD_STRIDE = 2;

/** What a box placed on a photograph's cloud measures, before the annotator adjusts it: a car. */
const DEFAULT_EXTENT = { length: 4.0, width: 1.8, height: 1.5 };

/** A key moves a box this share of its own size, at least 5 mm; Shift, five times as far. */
const NUDGE_SHARE = 0.02;
const NUDGE_MIN = 0.005;
/** A key turns a box by this many degrees; Shift, five times as far. */
const TURN_DEGREES = 1;
const COARSE = 5;

let mode: ViewMode = 'image';
let viewer: View3D | null = null;
let depthByImage = new Map<string, DepthInfo>();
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
export function adopt(annotation: Annotation | null | undefined): void {
    if (!annotation?.isPreannotation) return;
    annotation.isPreannotation = false;
    delete annotation.confidence;
}
/** The box selected on the photograph, so a change of selection is noticed. */
let lastSelected: Annotation | null = null;
/** The same, by index, in the 3D viewer. */
let lastViewerIndex = -1;

/** Note that a 3D box changed; it is saved when the annotator moves on. */
export function markBox3DEdited(): void {
    editedSinceSave = true;
}

/** Save a draft now if a 3D box changed since the last save. */
export function saveBox3DEdits(): void {
    if (!editedSinceSave) return;
    editedSinceSave = false;
    const name = filename();
    if (!name || !projectName) return;
    // Copied now: on a change of image the list is replaced straight after.
    const snapshot = annotations.map((a) => ({ ...a }));
    api.images.saveAnnotations(projectName, name, snapshot, { draft: true }).catch((error) => {
        // Not lost: still in the page, and the next save or Approve sends it.
        editedSinceSave = true;
        console.error('Could not save the 3D boxes as a draft:', error);
    });
}
let redrawCanvas: (() => void) | null = null;
/**
 * Annotations the current filters keep out of the viewer.
 *
 * The viewer reports its own boxes back on every edit, and those become the
 * image's whole annotation set. Hand it a filtered list without remembering
 * the rest and hiding a class would silently delete every box in it the next
 * time the annotator nudged something.
 */
let withheld: Annotation[] = [];
/** Which backend estimates depth. Empty until the catalogue has been read. */
let depthModel = '';

const FIELDS: Array<[Box3DField, string]> = [
    ['length', 'box3d-length'], ['width', 'box3d-width'], ['height', 'box3d-height'],
    ['cx', 'box3d-cx'], ['cy', 'box3d-cy'], ['cz', 'box3d-cz'],
];

type Angle = 'yaw' | 'pitch' | 'roll';
/** Stored in radians, shown and typed in degrees: nobody thinks in radians. */
const ANGLES: readonly Angle[] = ['yaw', 'pitch', 'roll'];
const toDegrees = (radians: number): number => (radians * 180) / Math.PI;
const toRadians = (degrees: number): number => (degrees * Math.PI) / 180;

/** An angle folded into (-180, 180], so ten turns read as the turn they are. */
function wrapDegrees(degrees: number): number {
    const folded = ((degrees + 180) % 360 + 360) % 360 - 180;
    return folded === -180 ? 180 : folded;
}

/**
 * A box's angles as the panel shows them: on a scene's level, so yaw turns
 * it about the vertical whichever way up the file is. On a photograph the
 * stored ones, in the camera frame, as its photograph and exports read them.
 */
function anglesOf(box: Box3D): BoxAngles {
    return viewer && isScene() ? viewer.levelledAngles(box) : { yaw: box.yaw, pitch: box.pitch ?? 0, roll: box.roll ?? 0 };
}

/** `box` with one of its panel angles set. */
function withAngle(box: Box3D, angle: Angle, radians: number): Box3D {
    const angles = { ...anglesOf(box), [angle]: radians };
    return viewer && isScene() ? viewer.withLevelledAngles(box, angles) : { ...box, ...angles };
}

function filename(): string {
    return decodeURIComponent((currentImageKey ?? '').split('/').pop() ?? '');
}

function setBusy(busy: boolean): void {
    for (const button of queryAll<HTMLButtonElement>('.view-switch-btn')) button.disabled = busy;
}

function markActive(active: ViewMode): void {
    for (const button of queryAll<HTMLElement>('.view-switch-btn')) {
        button.classList.toggle('active', button.dataset.view === active);
    }
}

/** The depth map for the current image, estimating it the first time. */
async function depthFor(name: string, refresh = false): Promise<DepthInfo> {
    const cached = depthByImage.get(name);
    if (cached && !refresh && (!depthModel || cached.model === depthModel)) return cached;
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
function showCamera(info: DepthInfo): void {
    const line = byId('depth-camera');
    if (!line) return;
    const span = `${info.min_depth.toFixed(1)}-${info.max_depth.toFixed(1)} m`;
    line.textContent = info.camera
        ? `${span} - camera inferred, ${info.camera.hfov_degrees.toFixed(0)} degree lens`
        : `${span} - camera assumed, 60 degree lens`;
}

/** Fill the model picker once; the catalogue does not change under us. */
async function loadDepthModels(): Promise<void> {
    const select = byId<HTMLSelectElement>('depth-model');
    if (!select || select.options.length > 0) return;
    let models: DepthModel[];
    try {
        models = await api.depth.models(projectName);
    } catch {
        return;  // the picker stays empty and the server default applies
    }
    for (const model of models) {
        const option = document.createElement('option');
        option.value = model.name;
        option.textContent = model.label;
        option.title = model.note;
        option.selected = model.default;
        select.append(option);
        if (model.default) depthModel = model.name;
    }
    select.addEventListener('change', () => {
        depthModel = select.value;
        void reestimate();
    });
    byId('depth-reestimate')?.addEventListener('click', () => void reestimate(true));
}

/** Re-run depth for the current image and rebuild the cloud from it. */
async function reestimate(force = false): Promise<void> {
    const name = filename();
    const button = byId<HTMLButtonElement>('depth-reestimate');
    if (!name || !viewer) return;
    if (button) button.disabled = true;
    try {
        await depthFor(name, force);
        await loadCloud(name);
    } catch (error) {
        console.error('Could not re-estimate depth:', (error as Error).message);
        alert(`Could not re-estimate depth: ${(error as Error).message}`);
    } finally {
        if (button) button.disabled = false;
    }
}

/** Fetch the packed cloud for one image and hand it to the viewer. */
async function loadCloud(name: string): Promise<void> {
    const { decodeCloud } = await import('./view3d.js');
    const buffer = await api.depth.cloud(projectName, name, { stride: CLOUD_STRIDE });
    if (!viewer) return;
    viewer.setCloud(decodeCloud(buffer));
    byId('view3d-stage').dataset.up = JSON.stringify(viewer.cameraUp());
}

/** The annotation list the viewer was last handed: another one means they changed elsewhere. */
let shownAnnotations: Annotation[] | null = null;

/** Push the annotations into the viewer, splitting off the filtered ones. */
function pushBoxes(): void {
    if (!viewer) return;
    const all = annotations;
    shownAnnotations = all;
    withheld = all.filter((annotation) => !isAnnotationVisible(annotation));
    viewer.setBoxes(all.filter(isAnnotationVisible), selectedAnnotation);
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
export function refreshBoxFilters(): void {
    if (mode !== '3d') return;
    pushBoxes();
}

function showPanel(box: Box3D | null, label: string): void {
    const panel = byId('view3d-panel');
    const chip = byId('view3d-label');
    if (!panel || !chip) return;
    // The cloud is the panel's home. On the photograph the box is adjusted
    // by its own handles instead: the panel is 268px of controls over a
    // canvas the annotator is trying to click small targets on, and whichever
    // way it was placed it swallowed the clicks meant for the box.
    panel.classList.toggle('hide', mode !== '3d');
    chip.textContent = box ? label : 'none selected';
    chip.classList.toggle('is-empty', box === null);
    for (const [field, id] of FIELDS) {
        const input = byId<HTMLInputElement>(id);
        if (!input) continue;
        input.value = box ? String(Number(fieldOf(box, field).toFixed(3))) : '';
        input.disabled = box === null;
    }
    const angles = box ? anglesOf(box) : null;
    for (const angle of ANGLES) {
        const shown = angles ? Number(wrapDegrees(toDegrees(angles[angle])).toFixed(1)) : 0;
        const input = byId<HTMLInputElement>(`box3d-${angle}`);
        if (input) {
            input.value = box ? String(shown) : '';
            input.disabled = box === null;
        }
        for (const value of queryAll<HTMLElement>(`.box3d-rotate-value[data-angle="${angle}"]`)) {
            value.textContent = `${shown}\u00b0`;
        }
    }
    for (const button of queryAll<HTMLButtonElement>('[data-rotate]')) button.disabled = box === null;
    const remove = byId<HTMLButtonElement>('box3d-delete');
    if (remove) remove.disabled = box === null;
    // The photograph gets the rotation strip only: the full panel covered the
    // box's own handles there.
    byId('box3d-rotate-bar')?.classList.toggle('hide', mode === '3d' || box === null);
}

function is3D(): boolean {
    return setupType === '3D Bounding Box' || isScene();
}

function isScene(): boolean {
    return setupType === '3D Scene';
}

/**
 * Apply a change to whichever box is selected, in whichever view.
 *
 * The viewer owns the box while it is open, because it is also drawing it;
 * on the photograph there is no viewer and the annotation is edited directly.
 */
function applyToSelected(edit: (box: Box3D) => Box3D): void {
    pushToUndoStack();
    if (mode === '3d' && viewer) {
        viewer.update(edit);
        return;
    }
    const chosen = selectedAnnotation;
    if (!chosen?.box3d) return;
    adopt(chosen);
    chosen.box3d = edit(chosen.box3d);
    showPanel(chosen.box3d, chosen.label);
    redrawCanvas?.();
    markBox3DEdited();
}

let panelBound = false;

function bindPanel(): void {
    // Bound once. The 3D viewer binds it on first open and a 3D project binds
    // it at start-up; twice would apply every edit twice.
    if (panelBound) return;
    panelBound = true;
    for (const [field, id] of FIELDS) {
        const input = byId<HTMLInputElement>(id);
        input?.addEventListener('change', () => {
            const value = Number(input.value);
            if (Number.isFinite(value)) applyToSelected(box => withField(box, field, value));
        });
    }
    byId('box3d-delete')?.addEventListener('click', () => {
        if (mode === '3d' && viewer) { viewer.removeSelected(); saveBox3DEdits(); return; }
        const chosen = selectedAnnotation;
        if (!chosen) return;
        setAnnotations(annotations.filter(a => a !== chosen));
        showPanel(null, '');
        redrawCanvas?.();
        // Deleting is an action complete in itself, so it saves straight away.
        markBox3DEdited();
        saveBox3DEdits();
    });
    for (const angle of ANGLES) {
        const input = byId<HTMLInputElement>(`box3d-${angle}`);
        input?.addEventListener('change', () => {
            const value = Number(input.value);
            if (input.value !== '' && Number.isFinite(value)) {
                applyToSelected(box => withAngle(box, angle, toRadians(value)));
            }
        });
    }
    // Turning by hand: a single view does not measure orientation, so it is
    // nudged until the wireframe sits on the object. Shift on the strip's
    // buttons is the fine step.
    for (const button of queryAll<HTMLButtonElement>('[data-rotate]')) {
        button.addEventListener('click', (event) => {
            const angle = button.dataset.rotate as Angle;
            const fine = event.shiftKey && button.dataset.fine;
            const degrees = Number(fine || button.dataset.step);
            if (!ANGLES.includes(angle) || !Number.isFinite(degrees)) return;
            applyToSelected(box => withAngle(box, angle, anglesOf(box)[angle] + toRadians(degrees)));
        });
    }
}

/** The viewer, made the first time it is needed. */
async function openViewer(stage: HTMLElement): Promise<View3D> {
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
                shownAnnotations = annotations;
                markBox3DEdited();
            },
            onSelect: (index, chosen) => {
                // The viewer reports every edit through here too, with the
                // same index; only a change of box ends an edit.
                if (index !== lastViewerIndex) {
                    lastViewerIndex = index;
                    saveBox3DEdits();
                }
                // The editor's selection is the viewer's: Delete, Ctrl+D and
                // the rest act on it, as on the photograph.
                setSelectedAnnotation(chosen);
                showPanel(chosen?.box3d ?? null, chosen?.label ?? '');
            },
            beforeEdit: pushToUndoStack,
            // A drag in the top, side or front view is a finished edit, as a
            // handle drag on the photograph's oriented box is: saved now.
            afterEdit: saveBox3DEdits,
            currentLabel: () => selectedClass,
            // On a scene the box tool places through "Add a shape", and a
            // plain click with it selects.
            adds: () => (tool === 'magic' ? 'fitted' : tool === 'box3d' && !isScene() ? 'plain' : null),
            newBox,
            boxViews: {
                top: byId('box-view-top'),
                side: byId('box-view-side'),
                front: byId('box-view-front'),
            },
        });
        bindPanel();
    }
    viewer.start();
    viewer.fit();
    byId('grid-btn')?.classList.toggle('active', viewer.gridShown());
    return viewer;
}

/**
 * The box a click on the cloud makes. On a scene, `fitted` fits it to the
 * object clicked; otherwise it is a plain box to size by hand: a car on a
 * photograph's street, a twentieth of the scene across in a scene.
 */
async function newBox(at: Vec3, fitted: boolean): Promise<Box3D | null> {
    const placed = { cx: at[0], cy: at[1], cz: at[2], yaw: 0, pitch: 0, roll: 0 };
    if (!isScene()) return { ...placed, ...DEFAULT_EXTENT };
    sceneNote('');
    if (fitted) {
        try {
            return await api.scenes.clickBox(projectName, filename(), at);
        } catch (error) {
            sceneNote((error as Error).message);
            return null;
        }
    }
    return shapeFor(selectedClass ?? '', at);
}

/**
 * The box "Add a shape" and the scene's plain box start as, at `at`: the size
 * of the class's last box in the scene, or a twentieth of the scene across,
 * standing upright on its floor however the file is turned.
 */
function shapeFor(label: string, at: Vec3): Box3D {
    const last = annotations.filter((a) => a.label === label && a.box3d).at(-1)?.box3d;
    const low = shownScene?.bounds_min ?? [0, 0, 0];
    const high = shownScene?.bounds_max ?? [1, 1, 1];
    const side = Math.min(4, Math.max(0.1, Math.hypot(high[0] - low[0], high[1] - low[1], high[2] - low[2]) / 20));
    const upright = {
        cx: at[0], cy: at[1], cz: at[2], yaw: 0, pitch: 0, roll: 0,
        length: last?.length ?? side, width: last?.width ?? side, height: last?.height ?? side,
    };
    return viewer ? viewer.withLevelledAngles(upright, { yaw: 0, pitch: 0, roll: 0 }) : upright;
}

/**
 * Move the selected 3D box with an arrow key, along its own axes: left and
 * right across it, up and down along it, or with `vertical` up and down.
 */
export function nudgeBox3D(key: string, vertical: boolean): void {
    const box = selectedAnnotation?.box3d;
    if (!box) return;
    const moves: Record<string, [HandleAxis, number]> = vertical
        ? { ArrowUp: ['height', -1], ArrowDown: ['height', 1] }
        : { ArrowLeft: ['width', -1], ArrowRight: ['width', 1], ArrowUp: ['length', 1], ArrowDown: ['length', -1] };
    const move = moves[key];
    if (!move) return;
    const [axis, sign] = move;
    const step = Math.max(NUDGE_MIN, box[axis] * NUDGE_SHARE) * sign;
    const [x, y, z] = axisDirection(box, axis);
    applyToSelected(current => ({ ...current, cx: current.cx + x * step, cy: current.cy + y * step, cz: current.cz + z * step }));
}

/** Turn the selected 3D box about the vertical by a degree, `sign` saying which way; five with `coarse`. */
export function turnBox3D(sign: number, coarse: boolean): void {
    if (!selectedAnnotation?.box3d) return;
    const degrees = sign * TURN_DEGREES * (coarse ? COARSE : 1);
    applyToSelected(box => withAngle(box, 'yaw', anglesOf(box).yaw + toRadians(degrees)));
}

async function enter3D(): Promise<void> {
    const stage = byId('view3d-stage');
    const name = filename();
    if (!stage || !name) return;

    stage.classList.remove('hide');
    await openViewer(stage);

    await loadDepthModels();
    await depthFor(name);
    await loadCloud(name);
    pushBoxes();
    lastViewerIndex = -1;
    showPanel(null, '');
}

function leave3D(): void {
    byId('grid-btn')?.classList.toggle('active', gridEnabled);
    viewer?.stop();
    byId('view3d-stage')?.classList.add('hide');
    byId('view3d-panel')?.classList.add('hide');
}

/**
 * Show one representation. Swapping the canvas image is enough for `depth`:
 * every annotation tool keeps working, because the geometry is the same.
 */
async function setViewMode(next: ViewMode, redraw: () => void): Promise<void> {
    const name = filename();
    if (!name) return;
    setBusy(true);
    try {
        if (next !== '3d') leave3D();
        if (next === 'depth') {
            const info = await depthFor(name);
            // The colour-mapped preview, not the stored 16-bit PNG: a browser
            // renders that one as a flat grey smear, because the range is
            // linear in metres and nearly all of it goes to the far field.
            await swapCanvasImage(info.preview_url || info.url, redraw);
        } else if (next === 'image') {
            await swapCanvasImage(
                `/projects/${encodeURIComponent(projectName)}/images/${encodeURIComponent(name)}`,
                redraw,
            );
        } else {
            await enter3D();
        }
        mode = next;
        markActive(next);
        // The panel decides what to show from `mode`, which is only now the
        // new one: drawn any earlier, entering 3D hid the panel it opened.
        // The box selected on the photograph stays selected in the cloud.
        showPanel(selectedAnnotation?.box3d ?? null, selectedAnnotation?.label ?? '');
    } catch (error) {
        console.error('Could not switch view:', (error as Error).message);
        alert(`Could not switch view: ${(error as Error).message}`);
    } finally {
        setBusy(false);
    }
}

/** Point the canvas at a different source without disturbing the viewport. */
function swapCanvasImage(url: string, redraw: () => void): Promise<void> {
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

let setCurrentCanvasImage: (image: HTMLImageElement) => void = () => {};

export interface ViewModeOptions {
    project: string;
    setImage: (image: HTMLImageElement) => void;
    redraw: () => void;
}

export function initViewModes(options: ViewModeOptions): void {
    projectName = options.project;
    setCurrentCanvasImage = options.setImage;
    redrawCanvas = options.redraw;
    if (isScene()) {
        // A scene is only ever shown in 3D.
        mode = '3d';
        bindScenePanel();
    }

    if (is3D()) {
        setOtherView({
            open: () => mode === '3d' && viewer !== null,
            draw: () => {
                // Undo, Delete, Ctrl+D, a paste: changed by the editor, not the viewer.
                if (annotations !== shownAnnotations) markBox3DEdited();
                pushBoxes();
            },
            reset: () => viewer?.resetCamera(),
            zoom: (factor) => viewer?.zoom(factor),
            toggleGrid: () => viewer?.toggleGrid() ?? false,
        });
        bindPanel();
        // The panel follows the canvas as well as the viewer, so a box drawn
        // on the photograph is immediately adjustable.
        onSelectionChange((chosen) => {
            if (mode === '3d') return;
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
            if (editedSinceSave) event.preventDefault();
        });
    }

    for (const button of queryAll<HTMLElement>('.view-switch-btn')) {
        button.addEventListener('click', () => {
            const next = button.dataset.view as ViewMode | undefined;
            if (next && next !== mode) void setViewMode(next, options.redraw);
        });
    }
}

/** Called when the annotator moves to another image. */
export function resetViewMode(redraw: () => void): void {
    depthByImage = new Map();
    if (mode !== 'image' && !isScene()) void setViewMode('image', redraw);
}

// ---------------------------------------------------------------- 3D scenes

const scenes = new SceneCache();
/** Bumped on every scene opened, so a slow load of the last one cannot land on this one. */
let sceneToken = 0;
let shownScene: SceneInfo | null = null;
/** How often a conversion under way is asked after, in milliseconds. */
const CONVERSION_POLL_MS = 1000;

/** The loader inside the 3D view: the VisioFirm mark, what is happening, and how far it has got. */
function sceneLoader(): { root: HTMLElement; text: HTMLElement; bar: HTMLElement } {
    const root = byId('scene-loader');
    if (!root.querySelector('.vf-loader')) root.prepend(createLoaderMark());
    return { root, text: root.querySelector('.scene-loader__text'), bar: root.querySelector('.scene-loader__bar span') };
}

function showLoader(message: string, share: number | null, detail = false): void {
    const { root, text, bar } = sceneLoader();
    root.hidden = false;
    // Once the preview is up, only a thin bar says the rest is still coming.
    root.classList.toggle('is-detail', detail);
    text.textContent = message;
    bar.style.width = share === null ? '0' : `${Math.round(share * 100)}%`;
}

function hideLoader(): void {
    sceneLoader().root.hidden = true;
}

/** A scene's state once it is converted, converting it first if nobody has. */
async function convertedScene(name: string, token: number): Promise<SceneInfo | null> {
    for (;;) {
        const info = await api.scenes.get(projectName, name);
        if (token !== sceneToken) return null;
        if (info.ready) return info;
        if (info.error) throw new Error(info.error);
        // Nothing is converting it: an import made without the job queue, or
        // a server restarted mid-way. Ask, and wait as for any other.
        const job = info.job ?? await api.scenes.convert(projectName, name, 'auto');
        showLoader(`Converting ${name}${job.detail ? `: ${job.detail}` : ''}`, job.progress);
        await new Promise((resolve) => setTimeout(resolve, CONVERSION_POLL_MS));
    }
}

/** Show the scene behind the current image: its boxes at once, its points as they arrive. */
export async function showScene(name: string): Promise<void> {
    const token = ++sceneToken;
    const stage = byId('view3d-stage');
    const view = await openViewer(stage);
    view.setPointSize(Number(byId<HTMLInputElement>('scene-point-size').value));
    pushBoxes();
    lastViewerIndex = -1;
    showPanel(null, '');
    showLoader(`Opening ${name}`, null);
    try {
        const info = await convertedScene(name, token);
        if (!info) return;
        shownScene = info;
        showSceneInfo(info);
        const stream = scenes.open(info.data_url);
        stream.onProgress = (loaded, total) => {
            if (token !== sceneToken) return;
            const detail = stream.previewed !== null;
            showLoader(`${detail ? 'Full detail' : 'Loading'}: ${formatBytes(loaded)} of ${formatBytes(total)}`,
                       loaded / total, detail);
        };
        const preview = stream.previewed ?? await Promise.race([
            new Promise<ScenePayload>((resolve) => { stream.onPreview = resolve; }),
            stream.done,
        ]);
        if (token !== sceneToken) return;
        view.setScene(preview, sceneFrame(info));
        stage.dataset.up = JSON.stringify(view.cameraUp());
        const full = await stream.done;
        if (token !== sceneToken) return;
        view.addDetail(full);
        hideLoader();
        // What the GPU holds once the full scene has been drawn, for checking
        // that moving between scenes lets go of the last one.
        await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        stage.dataset.geometries = String(view.gpuGeometries());
        stage.dataset.scene = name;
    } catch (error) {
        if (token !== sceneToken) return;
        showLoader(`Could not open ${name}: ${(error as Error).message}`, null);
    }
}

/** Start downloading a scene the annotator is likely to open next. */
export async function prefetchScene(name: string): Promise<void> {
    const info = await api.scenes.get(projectName, name);
    if (info.ready) scenes.prefetch(info.data_url, shownScene?.data_url ?? null);
}

/** Where a ready scene's points sit in its file, and how its view is levelled. */
function sceneFrame(info: SceneInfo): SceneFrame {
    return { origin: info.origin ?? [0, 0, 0], rotation: info.rotation ?? [1, 0, 0, 0, 1, 0, 0, 0, 1] };
}

function showSceneInfo(info: SceneInfo): void {
    const parts = [`${info.points.toLocaleString()} points`];
    if (info.faces) parts.push(`${info.faces.toLocaleString()} triangles`);
    parts.push(info.up_axis === 'levelled' ? 'levelled on its floor' : `${info.up_axis} up`);
    byId('scene-info').textContent = parts.join(' \u00b7 ');
    byId<HTMLOptionElement>('scene-colour-rgb').disabled = !info.colour;
    byId<HTMLOptionElement>('scene-colour-intensity').disabled = !info.intensity;
}

function sceneNote(message: string): void {
    byId('scene-note').textContent = message;
}

function bindScenePanel(): void {
    // The box tool's flyout: "Add a shape" carries a box under the pointer
    // until a click puts it down.
    const closeFlyout = initPopover(byId('box3d-flyout'));
    byId('box3d-add').addEventListener('click', () => {
        closeFlyout();
        sceneNote('');
        if (!viewer) return;
        if (!selectedClass) {
            sceneNote('Choose a class to add a box in.');
            return;
        }
        viewer.startAdding(shapeFor(selectedClass, [0, 0, 0]), selectedClass);
    });
    const size = byId<HTMLInputElement>('scene-point-size');
    bindSlider(size, byId('scene-point-size-value'), (value) => `${value} px`);
    size.addEventListener('input', () => viewer?.setPointSize(Number(size.value)));
    const colour = byId<HTMLSelectElement>('scene-colour');
    colour.addEventListener('change', () => viewer?.setColourMode(colour.value as ColourMode));
    byId('box3d-fit').addEventListener('click', async () => {
        const box = selectedAnnotation?.box3d;
        if (!box || !viewer) return;
        sceneNote('');
        try {
            const fitted = await api.scenes.fitBox(projectName, filename(), box);
            applyToSelected(() => fitted);
        } catch (error) {
            sceneNote((error as Error).message);
        }
    });
    byId('scene-reorient').addEventListener('click', async () => {
        const name = filename();
        const up = byId<HTMLSelectElement>('scene-up').value as SceneUp;
        sceneNote('');
        try {
            const info = await api.scenes.setUp(projectName, name, up);
            if (name !== filename() || !viewer) return;
            shownScene = info;
            showSceneInfo(info);
            viewer.level(sceneFrame(info));
            byId('view3d-stage').dataset.up = JSON.stringify(viewer.cameraUp());
            // The angles shown are on the level, which has just changed.
            showPanel(selectedAnnotation?.box3d ?? null, selectedAnnotation?.label ?? '');
        } catch (error) {
            sceneNote((error as Error).message);
        }
    });
}

