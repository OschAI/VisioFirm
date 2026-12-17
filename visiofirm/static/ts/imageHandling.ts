import {
    adoptEtag, baseOf, geometry, readTab, saveDraft, showingFinal, type ReloadOptions, type TabRead,
} from './annotationTabs.js';
import { api } from './api.js';
import { preferences } from './preferences.js';
import { showImageDetails } from './sidePanel.js';
import {
    changedSince, discardEdits, forgetFailure, markOf, noteEdit, pendingSaves, showSavesOf, unsavedEdits,
} from './editorSaves.js';
import { openTask } from './workflow.js';
import { notifyError } from './ui/tray.js';
import {
    activeType, annotationCache, annotations, canvas, ctx, currentAnnotation, currentEditKey, currentImage,
    currentImageKey, filenameOf, media, mode, projectName, setAnnotations, setCurrentEditKey,
    setCurrentImage, setCurrentImageIndex, setCurrentImageKey, viewport,
} from './globals.js';
import { drawImage, resetView } from './annotationDrawing.js';
import { saveBox3DEdits, showScene } from './viewModes.js';
import { updateClassTags } from './main.js';
import { selectForTask } from './editorTasks.js';
import { resetReveal, updateAnnotationSummary } from './predictionFilter.js';
import { setImageStatus } from './imageBrowser.js';
import { resetKeypointsPlacement, updateKeypointsHint } from './keypointsTool.js';

/** Keep the current image's edits as a draft before it is shown in another tab; false when they could not be. */
export const keepCurrentEdits = async (): Promise<boolean> =>
    !currentEditKey || !unsavedEdits(currentEditKey) || saveDraft();

/**
 * Someone changed an image while the page held unsaved edits to it: add the
 * objects they added since the page read it beside these edits, and check the
 * next save against what they saved. What this page deleted or moved stays
 * so; what they deleted and the page still has stays too, and the person
 * sorts that out before approving.
 */
export async function mergeServerCopy(editKey: string): Promise<number> {
    const filename = filenameOf(editKey);
    const page = await api.images.annotations(projectName, filename);
    const shown = editKey === currentEditKey;
    const mine = shown ? annotations : annotationCache[editKey] ?? [];
    const server = [...page.annotations, ...page.preannotations];
    const known = new Set([...mine.map(geometry), ...baseOf(filename)]);
    const theirs = server.filter((t) => !known.has(geometry(t)));
    mine.push(...theirs);
    if (!shown) annotationCache[editKey] = mine;
    adoptEtag(filename, page.etag, server);
    forgetFailure(editKey);
    if (theirs.length) noteEdit(editKey);
    if (shown) {
        updateAnnotationSummary();
        drawImage();
    }
    return theirs.length;
}

/**
 * Leave the image in view: its edits are saved as a draft when the person
 * wants that, and the page's copy is kept for as long as the server lacks it.
 */
function leaveImage(): void {
    if (!currentEditKey) return;
    // Moving on ends any 3D box edit.
    saveBox3DEdits();
    const unsaved = unsavedEdits(currentEditKey) > 0;
    if (unsaved && preferences.autosave) void saveDraft();
    if (unsaved || pendingSaves().has(currentEditKey)) annotationCache[currentEditKey] = [...annotations];
    else delete annotationCache[currentEditKey];
}

/** An image's photo, decoded. */
function loadPicture(url: string): Promise<HTMLImageElement> {
    return new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => resolve(img);
        img.onerror = () => reject(new Error('The picture could not be read'));
        img.src = url;
    });
}

/** Counts the images asked for: one that loads after a later one is not shown. */
let asked = 0;
/** The index of the image in view. */
let shownIndex = -1;

/** Show the image in view again, from the server, whatever image was asked for since. */
export const reloadCurrentImage = (options: ReloadOptions = { fresh: true }): Promise<boolean> =>
    selectImage(currentImageKey, shownIndex, options);

/**
 * Show an image; false when it was not, because another was asked for
 * meanwhile or it could not be read. The one before stays in view, whole and
 * editable, until this one is here: nothing is ever shown, or saved, under
 * another image's name. Unsaved edits come back with their image and tab;
 * `fresh` lets go of them for what the server has, for when something else
 * (the assistant, a reload after a conflict) changed it there. Edits made
 * while it is read are newer than that, and stay.
 */
export async function selectImage(
    url: string, index: number, { fresh = false, tab }: ReloadOptions = {},
): Promise<boolean> {
    const turn = ++asked;
    const filename = filenameOf(url);
    // A 3D scene has no picture to load first: its points stream into the
    // viewer once its boxes are in.
    const scene = media === 'scene';
    // Saves that land while it is read are not in what was read.
    const pending = pendingSaves();
    const before = markOf(currentEditKey);
    let img: HTMLImageElement | null;
    let read: TabRead;
    try {
        [img, read] = await Promise.all([scene ? null : loadPicture(url), readTab(url, tab)]);
    } catch (error) {
        if (turn !== asked) return false;
        setCurrentImageIndex(shownIndex);
        notifyError(`Could not open ${filename}`, error, { retry: () => void selectImage(url, index, { fresh, tab }) });
        return false;
    }
    if (turn !== asked) return false;

    const { page, editKey } = read;
    const newer = editKey === currentEditKey && changedSince(editKey, before);
    if (newer) {
        // The same tab again, edited or saved meanwhile: it stays as it is here.
    } else if (fresh) {
        for (const key of new Set([currentEditKey, editKey])) {
            delete annotationCache[key];
            if (key) discardEdits(key);
        }
    } else {
        leaveImage();
    }
    const kept = newer ? annotations
        : !fresh && (pending.has(editKey) || unsavedEdits(editKey) > 0) ? annotationCache[editKey] : undefined;
    read.adopt();
    setCurrentImageKey(url);
    setCurrentEditKey(editKey);
    setCurrentImageIndex(index);
    shownIndex = index;
    if (img) setCurrentImage(img);
    // Saves are checked against the copy the page shows: the server's,
    // or the one kept from an earlier visit, read under an earlier ETag.
    const server = [...page.annotations, ...page.preannotations];
    if (!kept && showingFinal()) adoptEtag(filename, page.etag, server);
    setAnnotations(kept ?? server);
    showSavesOf(editKey);

    if (mode === 'magic' && !scene) {
        // The one-click tool is in hand: have the server encode this image.
        void import('./sam.js').then(({ prepareSegmentor }) => prepareSegmentor());
    }
    if (activeType.shape === 'box3d' && !scene) {
        // The camera is per image, and the 2D canvas needs it to project
        // this image's 3D boxes. Not awaited: the boxes appear as soon as
        // it lands, and the photograph should not wait on a round trip.
        void import('./camera3d.js').then(({ forgetCamera, loadCamera }) => {
            forgetCamera();
            return loadCamera(projectName, filename);
        }).then(() => drawImage());
    }
    // The active task's label, or its first object to show handles; a scene's
    // are selected in its viewer, a label map has none, and a pass shown
    // read-only cannot be edited.
    if (currentAnnotation?.type === 'keypoints') resetKeypointsPlacement();
    selectForTask({ scene });
    updateKeypointsHint();
    updateClassTags();
    resizeCanvas();

    // Someone's own pass says nothing about the image's final status.
    const isAnnotated = page.annotations.length > 0 || page.reviewed;
    if (showingFinal()) setImageStatus(filename, isAnnotated, page.preannotations.length > 0 && !isAnnotated);

    const imageInfoText = document.querySelector<HTMLElement>('.image-info-text');
    if (imageInfoText) {
        imageInfoText.textContent = img ? `${filename} \u00b7 ${img.width}\u00d7${img.height}` : filename;
    }
    resetReveal();
    updateAnnotationSummary();
    showImageDetails(filename);
    openTask(filename);
    if (scene) void showScene(filename);
    else drawImage();
    return true;
}

export function resizeCanvas() {
    const container = document.querySelector<HTMLElement>('.image-container');
    if (!container || !canvas) return;

    // The canvas fills its container exactly; the image's header is a row
    // above the container, so there is nothing to subtract.
    const cssWidth = container.clientWidth;
    const cssHeight = container.clientHeight;
    if (cssWidth === 0 || cssHeight === 0) return;

    // Pin the element to exactly the size we draw into, so getBoundingClientRect
    // and the backing store agree and mouse mapping needs no correction factor.
    canvas.style.width = `${cssWidth}px`;
    canvas.style.height = `${cssHeight}px`;

    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(cssWidth * ratio);
    canvas.height = Math.round(cssHeight * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);

    viewport.width = cssWidth;
    viewport.height = cssHeight;

    if (!currentImage) return;

    const fitZoom = Math.min(cssWidth / currentImage.width, cssHeight / currentImage.height) * 0.9;
    viewport.fitZoom = fitZoom;
    viewport.minZoom = fitZoom * 0.5;
    viewport.zoom = Math.max(viewport.minZoom, viewport.zoom);
    resetView();
}

// Track the container itself, not just the window: the sidebar and the
// thumbnail strip collapse without a window resize ever firing.
const resizeListeners: Array<() => void> = [];

/** Told after the canvas took another size, which shows the whole image again. */
export function onCanvasResize(listener: () => void): void {
    resizeListeners.push(listener);
}

let canvasResizeObserver: ResizeObserver | null = null;
export function observeCanvasContainer() {
    const container = document.querySelector<HTMLElement>('.image-container');
    if (!container || canvasResizeObserver) return;
    canvasResizeObserver = new ResizeObserver(() => {
        resizeCanvas();
        for (const listener of resizeListeners) listener();
    });
    canvasResizeObserver.observe(container);
}
