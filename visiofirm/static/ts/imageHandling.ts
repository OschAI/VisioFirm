import { api } from './api.js';
import { readConfig } from './dom.js';
import { preferences } from './preferences.js';
import type { Annotation, AppConfig } from './types.js';
import {
    currentImageKey,
    mode,
    currentImage,
    annotations,
    annotationCache,
    undoStack,
    viewport,
    canvas,
    ctx,
    setupType,
    isAnnotationVisible,
    setSelectedLabel,
    setCurrentImageKey,
    setCurrentImage,
    setAnnotations,
    setAnnotationCache,
    setUndoStack,
    setSelectedAnnotation,
    setCurrentImageIndex,
    updateTagHighlights,
    projectName,
} from './globals.js';
import { drawImage, resetView } from './annotationDrawing.js';
import { saveBox3DEdits, showScene } from './viewModes.js';
import { updateClassTags } from './main.js';
import { updateAnnotationSummary } from './predictionFilter.js';
import { setImageStatus } from './imageBrowser.js';

/** How many edits each image had at its last autosave, so an untouched image is not saved again. */
const autosaved = new Map<string, number>();

/** Keep the edits on the image being left as a draft on the server, when the person wants that. */
function autosave(imageKey: string): void {
    const edits = undoStack[imageKey]?.length ?? 0;
    if (!preferences.autosave || edits === 0 || autosaved.get(imageKey) === edits) return;
    autosaved.set(imageKey, edits);
    const filename = decodeURIComponent(imageKey.split('/').pop() ?? '');
    api.images.saveAnnotations(readConfig<AppConfig>().projectName, filename, [...annotations], { draft: true })
        .catch((error: unknown) => {
            // Still in the page's cache: the next save sends it.
            autosaved.delete(imageKey);
            console.warn('Autosave failed:', error);
        });
}

/**
 * Show an image. Leaving one keeps its annotations in the cache, so unsaved
 * edits survive moving around the set. `fresh` reloads from the server
 * instead: the current image's cached copy is dropped rather than refreshed,
 * for when something else (the assistant) changed it on the server.
 */
export async function selectImage(
    url: string, index: number, { fresh = false }: { fresh?: boolean } = {},
): Promise<void> {
    const imageKey = url;
    const filename = decodeURIComponent(url.split('/').pop());

    // Moving on ends any 3D box edit: save it while the current image is
    // still the one being saved.
    saveBox3DEdits();
    if (fresh) {
        const cache = { ...annotationCache };
        delete cache[imageKey];
        if (currentImageKey) delete cache[currentImageKey];
        setAnnotationCache(cache);
    } else if (currentImageKey) {
        autosave(currentImageKey);
        setAnnotationCache({
            ...annotationCache,
            [currentImageKey]: [...annotations]
        });
    }

    // A 3D scene has no picture to load first: its points stream into the
    // viewer once its boxes are in.
    const scene = setupType === '3D Scene';
    const show = async (img: HTMLImageElement | null) => {
        setCurrentImageKey(imageKey);
        if (mode === 'magic' && !scene) {
            // The one-click tool is in hand: have the server encode this image.
            void import('./sam.js').then(({ prepareSegmentor }) => prepareSegmentor());
        }
        setCurrentImageIndex(index);
        if (img) setCurrentImage(img);
        if (setupType === '3D Bounding Box') {
            // The camera is per image, and the 2D canvas needs it to project
            // this image's 3D boxes. Not awaited: the boxes appear as soon as
            // it lands, and the photograph should not wait on a round trip.
            const { forgetCamera, loadCamera } = await import('./camera3d.js');
            forgetCamera();
            void loadCamera(projectName, filename).then(() => drawImage());
        }

        let loadedAnnotations: Annotation[] = [];
        let loadedPreannotations: Annotation[] = [];
        let isReviewed = false;
        try {
            // api.js maps the wire shape onto the one the canvas works in.
            const page = await api.images.annotations(projectName, filename);
            loadedAnnotations = page.annotations;
            loadedPreannotations = page.preannotations;
            isReviewed = page.reviewed;
        } catch (error) {
            console.error('Error fetching annotations:', error);
        }

        // Combine into a single array
        const allAnnotations = [...loadedAnnotations, ...loadedPreannotations];
        
        if (setupType === 'Classification') {
            setAnnotations(allAnnotations);
            setSelectedAnnotation(null);
            if (allAnnotations.length > 0) {
                setSelectedLabel(allAnnotations[0].label);
            } else {
                setSelectedLabel(null);
            }
            updateClassTags(); // Refresh UI with selected label
        } else {
            setAnnotations(allAnnotations);

            // Select the first annotation to show handles; a scene's are
            // selected in its viewer, and a label map has none.
            const firstVisibleAnnotation = scene || setupType === 'Semantic Segmentation'
                ? null : allAnnotations.find(isAnnotationVisible) || null;
            setSelectedAnnotation(firstVisibleAnnotation);
            updateTagHighlights();
        }
        
        const cachedAnnotations = annotationCache[imageKey] || [];
        if (cachedAnnotations.length > 0) {
            const updatedCachedAnnotations = cachedAnnotations.map(anno => ({
                ...anno,
                type: setupType === "Oriented Bounding Box" ? 'obbox' : anno.type,
                rotation: anno.rotation || 0,
                isPreannotation: anno.isPreannotation || false // Preserve flag if cached
            }));
            if (setupType === 'Classification') {
                setAnnotations(updatedCachedAnnotations);
                setSelectedAnnotation(null);
                if (updatedCachedAnnotations.length > 0) {
                    setSelectedLabel(updatedCachedAnnotations[0].label);
                    updateClassTags();
                } else {
                    setSelectedLabel(null);
                }
            } else {
                setAnnotations(updatedCachedAnnotations);
                const firstVisibleCachedAnnotation = scene ? null
                    : updatedCachedAnnotations.find(isAnnotationVisible) || null;
                setSelectedAnnotation(firstVisibleCachedAnnotation);
            }
        }

        setUndoStack({
            ...undoStack,
            [imageKey]: undoStack[imageKey] || []
        });

        resizeCanvas();

        const isAnnotated = loadedAnnotations.length > 0 || isReviewed;
        setImageStatus(filename, isAnnotated, loadedPreannotations.length > 0 && !isAnnotated);

        const imageInfoText = document.querySelector<HTMLElement>('.image-info-text');
        if (imageInfoText) {
            imageInfoText.textContent = img
                ? `${filename} \u00b7 ${img.width}\u00d7${img.height}` : filename;
        }
        updateAnnotationSummary();
        if (scene) void showScene(filename);
        else drawImage();
    };

    if (scene) {
        await show(null);
        return;
    }
    const img = new Image();
    img.onload = () => void show(img);
    img.src = imageKey;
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
let canvasResizeObserver: ResizeObserver | null = null;
export function observeCanvasContainer() {
    const container = document.querySelector<HTMLElement>('.image-container');
    if (!container || canvasResizeObserver) return;
    canvasResizeObserver = new ResizeObserver(() => resizeCanvas());
    canvasResizeObserver.observe(container);
}
