import { api } from './api.js';
import type { Annotation } from './types.js';
import {
    currentImageKey,
    mode,
    currentImage,
    annotations,
    annotationCache,
    undoStack,
    thumbnailImages,
    viewport,
    canvas,
    ctx,
    setupType,
    confidenceThreshold,
    setSelectedLabel,
    setCurrentImageKey,
    setCurrentImage,
    setAnnotations,
    setAnnotationCache,
    setUndoStack,
    setSelectedAnnotation,
    setCurrentImageIndex,
    updateTagHighlights,
    isAnnotationLabelHidden
} from './globals.js';
import { drawImage, resetView } from './annotationDrawing.js';
import { saveBox3DEdits } from './viewModes.js';
import { updateAnnotationStatus, updateClassTags } from './main.js';

export function updateAnnotationSummary() {
    const summary = document.getElementById('annotation-summary');
    if (!summary) return;

    const totalPreannotations = annotations.filter(anno => anno.isPreannotation).length;
    const shownPreannotations = annotations.filter(anno => (
        anno.isPreannotation &&
        anno.confidence >= confidenceThreshold &&
        !isAnnotationLabelHidden(anno.label)
    )).length;
    const hiddenByClass = annotations.filter(anno => anno.isPreannotation && isAnnotationLabelHidden(anno.label)).length;

    if (totalPreannotations === 0) {
        summary.textContent = 'AI: no preannotations';
        return;
    }

    const parts = [`AI: ${totalPreannotations} predicted`, `${shownPreannotations} shown`];
    if (hiddenByClass > 0) {
        parts.push(`${hiddenByClass} hidden by class`);
    }
    summary.textContent = parts.join(' | ');
}

function isAnnotationCurrentlyVisible(anno: Annotation): boolean {
    return (
        !isAnnotationLabelHidden(anno.label) &&
        (!anno.isPreannotation || anno.confidence >= confidenceThreshold)
    );
}

export async function selectImage(imgElement: HTMLImageElement, index = -1): Promise<void> {
    if (!imgElement || !imgElement.getAttribute('src')) {
        console.error('Invalid image element provided to selectImage');
        return;
    }

    const img = new Image();
    let imageKey = imgElement.getAttribute('src');
    if (imageKey.startsWith('http')) {
        const url = new URL(imageKey);
        imageKey = url.pathname;
    }
    console.log('Selecting Image:', imageKey);

    // Moving on ends any 3D box edit: save it while the current image is
    // still the one being saved.
    saveBox3DEdits();
    if (currentImageKey) {
        setAnnotationCache({
            ...annotationCache,
            [currentImageKey]: [...annotations]
        });
    }

    img.onload = async () => {
        setCurrentImageKey(imageKey);
        if (mode === 'magic') {
            // The one-click tool is in hand: have the server encode this image.
            void import('./sam.js').then(({ prepareSegmentor }) => prepareSegmentor());
        }
        setCurrentImageIndex(index >= 0 ? index : Array.from(thumbnailImages).indexOf(imgElement));
        setCurrentImage(img);
        if (setupType === '3D Bounding Box') {
            // The camera is per image, and the 2D canvas needs it to project
            // this image's 3D boxes. Not awaited: the boxes appear as soon as
            // it lands, and the photograph should not wait on a round trip.
            const { forgetCamera, loadCamera } = await import('./camera3d.js');
            forgetCamera();
            const project = JSON.parse(
                document.getElementById('app-config')?.textContent ?? '{}').projectName;
            void loadCamera(project, imageKey.split('/').pop()).then(() => drawImage());
        }

        let loadedAnnotations: Annotation[] = [];
        let loadedPreannotations: Annotation[] = [];
        let isReviewed = false;
        try {
            const projectName = JSON.parse(document.getElementById('app-config').textContent).projectName;
            const imagePath = imageKey.split('/').slice(-1)[0];
            console.log('Fetching annotations for:', imagePath);
            // api.js maps the wire shape onto the one the canvas works in.
            const page = await api.images.annotations(projectName, imagePath);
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

            // Select the first annotation to show handles
            const firstVisibleAnnotation = allAnnotations.find(isAnnotationCurrentlyVisible) || null;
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
                const firstVisibleCachedAnnotation = updatedCachedAnnotations.find(isAnnotationCurrentlyVisible) || null;
                setSelectedAnnotation(firstVisibleCachedAnnotation);
                console.log('Using cached annotations:', updatedCachedAnnotations);
            }
        }

        setUndoStack({
            ...undoStack,
            [imageKey]: undoStack[imageKey] || []
        });

        resizeCanvas();

        const filename = imageKey.split('/').pop();
        const isAnnotated = loadedAnnotations.length > 0 || isReviewed;
        const isPreannotated = loadedPreannotations.length > 0 && !isAnnotated;
        updateAnnotationStatus(imageKey, isAnnotated, isPreannotated);

        const statusElement = document.querySelector<HTMLElement>(`[data-id="${filename}"] .image-status`);
        if (statusElement) {
            statusElement.textContent = isAnnotated ? 'Annotated' : (isPreannotated ? 'Pre-Annotated' : 'Not Annotated');
            statusElement.dataset.annotated = isAnnotated ? 'true' : 'false';
            statusElement.dataset.preannotated = isPreannotated ? 'true' : 'false';
        }

        const imageInfoText = document.querySelector<HTMLElement>('.image-info-text');
        if (imageInfoText) {
            imageInfoText.textContent = `${filename} | Resolution: ${currentImage.width}x${currentImage.height}`;
        }
        updateAnnotationSummary();
        drawImage();

        document.querySelectorAll<HTMLElement>('.thumbnail-row').forEach(row => row.classList.remove('selected'));
        const annotationRow = document.querySelector<HTMLElement>(`.thumbnail-row[data-id="${filename}"]`);
        if (annotationRow) {
            annotationRow.classList.add('selected');
            annotationRow.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        } else {
            console.warn(`No thumbnail-row found with data-id: ${filename}`);
        }
    };

    img.src = imageKey;

    document.querySelectorAll<HTMLElement>('.grid-card').forEach(card => card.classList.remove('selected'));
    const gridCard = imgElement.closest('.grid-card');
    if (gridCard) gridCard.classList.add('selected');
}

export function resizeCanvas() {
    const container = document.querySelector<HTMLElement>('.image-container');
    if (!container || !canvas) return;

    // The canvas fills its container. `.image-info` is position:absolute, so it
    // overlays the canvas and takes no layout space -- subtracting its height
    // (as this used to) shrank the backing store while CSS kept stretching the
    // element to 100%, which both distorted the image vertically and threw off
    // every pointer coordinate by the same ratio.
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
