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
import {
    annotations, confidenceThreshold, currentImageKey, isAnnotationLabelHidden,
    onSelectionChange, selectedAnnotation, selectedClass, setAnnotations, setupType,
} from './globals.js';
import type { Annotation, Box3D, DepthInfo, DepthModel } from './types.js';
import type { View3D } from './view3d.js';

export type ViewMode = 'image' | 'depth' | '3d';

/** Sample every Nth pixel. Two keeps a 1080p image near 260 000 points. */
const CLOUD_STRIDE = 2;

let mode: ViewMode = 'image';
let viewer: View3D | null = null;
let depthByImage = new Map<string, DepthInfo>();
let projectName = '';
let onSave: (() => void) | null = null;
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

const FIELDS: Array<[keyof Box3D, string]> = [
    ['length', 'box3d-length'], ['width', 'box3d-width'], ['height', 'box3d-height'],
    ['yaw', 'box3d-yaw'], ['cx', 'box3d-cx'], ['cy', 'box3d-cy'], ['cz', 'box3d-cz'],
];

function filename(): string {
    return (currentImageKey ?? '').split('/').pop() ?? '';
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
    viewer?.setCloud(decodeCloud(buffer));
}

/** Whether a box passes the same filters the 2D canvas applies. */
function passesFilters(annotation: Annotation): boolean {
    if (isAnnotationLabelHidden(annotation.label)) return false;
    return !annotation.isPreannotation || (annotation.confidence ?? 0) >= confidenceThreshold;
}

/** Push the annotations into the viewer, splitting off the filtered ones. */
function pushBoxes(): void {
    if (!viewer) return;
    const all = annotations as Annotation[];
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
export function refreshBoxFilters(): void {
    if (mode !== '3d') return;
    pushBoxes();
}

function showPanel(box: Box3D | null, label: string): void {
    const panel = byId('view3d-panel');
    const chip = byId('view3d-label');
    if (!panel || !chip) return;
    // Shown on the photograph too, not only in the cloud: a box drawn on the
    // image has to be adjustable without switching views to reach the only
    // controls that can adjust it. But only while one is selected -- it is a
    // wide panel over a wide canvas, and it has no business covering the
    // image while there is nothing for it to edit.
    const wanted = mode === '3d' || (mode === 'image' && is3D() && box !== null);
    panel.classList.toggle('hide', !wanted);
    chip.textContent = box ? label : 'none selected';
    chip.classList.toggle('is-empty', box === null);
    for (const [field, id] of FIELDS) {
        const input = byId<HTMLInputElement>(id);
        if (!input) continue;
        input.value = box ? String(Number(box[field].toFixed(3))) : '';
        input.disabled = box === null;
    }
    for (const id of ['box3d-yaw-left', 'box3d-yaw-square', 'box3d-yaw-right', 'box3d-delete']) {
        const button = byId<HTMLButtonElement>(id);
        if (button) button.disabled = box === null;
    }
}

function is3D(): boolean {
    return setupType === '3D Bounding Box';
}

/**
 * Apply a change to whichever box is selected, in whichever view.
 *
 * The viewer owns the box while it is open, because it is also drawing it;
 * on the photograph there is no viewer and the annotation is edited directly.
 */
function applyToSelected(patch: Partial<Box3D>): void {
    if (mode === '3d' && viewer) {
        viewer.update(patch);
        return;
    }
    const chosen = selectedAnnotation;
    if (!chosen?.box3d) return;
    chosen.box3d = { ...chosen.box3d, ...patch };
    showPanel(chosen.box3d, chosen.label);
    redrawCanvas?.();
    onSave?.();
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
            if (Number.isFinite(value)) applyToSelected({ [field]: value } as Partial<Box3D>);
        });
    }
    byId('box3d-delete')?.addEventListener('click', () => {
        if (mode === '3d' && viewer) { viewer.removeSelected(); return; }
        const chosen = selectedAnnotation;
        if (!chosen) return;
        setAnnotations((annotations as Annotation[]).filter(a => a !== chosen));
        showPanel(null, '');
        redrawCanvas?.();
        onSave?.();
    });
    // Yaw by hand is the one number a single view cannot give you, so it is
    // nudged rather than measured.
    for (const [id, degrees] of [['box3d-yaw-left', -15], ['box3d-yaw-square', 90],
                                 ['box3d-yaw-right', 15]] as const) {
        byId(id)?.addEventListener('click', () => {
            const current = mode === '3d' ? null : selectedAnnotation?.box3d ?? null;
            if (mode === '3d') viewer?.rotateSelected(degrees);
            else if (current) applyToSelected({ yaw: current.yaw + (degrees * Math.PI) / 180 });
        });
    }
}

async function enter3D(): Promise<void> {
    const stage = byId('view3d-stage');
    const name = filename();
    if (!stage || !name) return;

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
                onSave?.();
            },
            onSelect: (_index, box, label) => showPanel(box, label),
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
    showPanel(null, '');
}

function leave3D(): void {
    viewer?.stop();
    byId('view3d-stage')?.classList.add('hide');
    byId('view3d-panel')?.classList.add('hide');
}

/**
 * Show one representation. Swapping the canvas image is enough for `depth`:
 * every annotation tool keeps working, because the geometry is the same.
 */
export async function setViewMode(next: ViewMode, redraw: () => void): Promise<void> {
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
    save: () => void;
}

export function initViewModes(options: ViewModeOptions): void {
    projectName = options.project;
    setCurrentCanvasImage = options.setImage;
    onSave = options.save;
    redrawCanvas = options.redraw;

    if (is3D()) {
        bindPanel();
        // The panel follows the canvas as well as the viewer, so a box drawn
        // on the photograph is immediately adjustable.
        onSelectionChange((chosen) => {
            if (mode === '3d') return;
            showPanel(chosen?.box3d ?? null, chosen?.label ?? '');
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
    if (mode !== 'image') void setViewMode('image', redraw);
}

export function currentViewMode(): ViewMode {
    return mode;
}
