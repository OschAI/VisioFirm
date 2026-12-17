import { activeType, mode, gridEnabled, media, viewport, setMode, setGridEnabled, setSelectedAnnotation, setCurrentAnnotation, setSelectedPointIndex, shownOtherView, currentAnnotation, tasks, } from './globals.js';
import { annotationTypeUI } from './annotypes/registry.js';
import { drawImage, resetView } from './annotationDrawing.js';
import { stepImage } from './imageBrowser.js';
import { deleteSelected, duplicateSelected, redo, undo } from './annotationCore.js';
import { query, requireId } from './dom.js';
import { resetKeypointsPlacement, updateKeypointsHint } from './keypointsTool.js';
import { showOverflow } from './ui/overflow.js';
import { setTip } from './ui/tooltip.js';
import { keyOfAction } from './actions.js';
/** The pickable modes, as the template's ``#<tool>-mode`` buttons name them. */
const MODES = [
    'rect', 'polygon', 'magic', 'brush', 'eraser', 'fill', 'box3d', 'keypoints', 'polyline', 'point', 'select',
    'order',
];
/**
 * Show the active task's tools only. The page renders the tools of every task
 * the project has; a project of one task shows them all, as it always did.
 */
export function showTaskTools() {
    // Select picks shapes, whichever type drew them, and from an image's class those of the other
    // tasks; a label map has none, nor has a project of image classes alone.
    const pickable = !activeType.paints && tasks.some((task) => !annotationTypeUI(task.type).perItem);
    for (const tool of MODES) {
        const button = document.getElementById(`${tool}-mode`);
        if (button)
            button.hidden = tool === 'select' ? !pickable : !activeType.tools.includes(tool);
    }
    const ocr = activeType.key === 'text_region';
    const rect = document.getElementById('rect-mode');
    if (rect) {
        rect.dataset.action = ocr ? 'tool.text_box' : 'tool.rect';
        setTip(rect, ocr ? 'Text box' : 'Rectangle', keyOfAction(rect.dataset.action));
    }
    updateButtonStates();
}
export function initToolControls() {
    for (const strip of ['.canvas-controls', '#class-tags-container'])
        showOverflow(query(strip));
    // The page renders only the drawing tools the project's tasks use.
    document.getElementById('rect-mode')?.addEventListener('click', () => {
        setMode('rect');
        setCurrentAnnotation(null);
        updateButtonStates();
        drawImage();
    });
    // A label map's tools.
    for (const tool of ['brush', 'eraser', 'fill']) {
        document.getElementById(`${tool}-mode`)?.addEventListener('click', () => {
            setMode(tool);
            setSelectedAnnotation(null);
            setCurrentAnnotation(null);
            updateButtonStates();
            drawImage();
        });
    }
    document.getElementById('polygon-mode')?.addEventListener('click', () => {
        setMode('polygon');
        setSelectedAnnotation(null);
        setCurrentAnnotation(null);
        updateButtonStates();
        drawImage();
    });
    for (const tool of ['keypoints', 'polyline', 'point']) {
        document.getElementById(`${tool}-mode`)?.addEventListener('click', () => {
            if (tool === 'keypoints' || currentAnnotation?.type === 'keypoints')
                resetKeypointsPlacement();
            setMode(tool);
            setSelectedAnnotation(null);
            setSelectedPointIndex(-1);
            if (tool !== 'keypoints')
                setCurrentAnnotation(null);
            updateButtonStates();
            updateKeypointsHint();
            drawImage();
        });
    }
    const box3dBtn = document.getElementById('box3d-mode');
    if (box3dBtn) {
        box3dBtn.addEventListener('click', () => {
            setMode('box3d');
            setSelectedAnnotation(null);
            updateButtonStates();
            drawImage();
        });
        // A 3D scene starts on the one-click box, which fits itself to what is clicked.
        if (media === 'scene') {
            setMode('magic');
            updateButtonStates();
        }
    }
    const selectBtn = document.getElementById('select-mode');
    if (selectBtn) {
        selectBtn.addEventListener('click', () => {
            setMode('select');
            updateButtonStates();
        });
    }
    const orderBtn = document.getElementById('order-mode');
    if (orderBtn) {
        orderBtn.addEventListener('click', () => {
            setMode('order');
            setCurrentAnnotation(null);
            updateButtonStates();
        });
    }
    const resetBtn = document.getElementById('reset-view');
    if (resetBtn) {
        resetBtn.addEventListener('click', resetView);
    }
    document.getElementById('undo-btn')?.addEventListener('click', undo);
    document.getElementById('redo-btn')?.addEventListener('click', redo);
    document.getElementById('delete-btn')?.addEventListener('click', () => void deleteSelected());
    const zoomInBtn = document.getElementById('zoom-in-btn');
    if (zoomInBtn) {
        zoomInBtn.addEventListener('click', () => {
            const other = shownOtherView();
            if (other) {
                other.zoom(1.1);
                return;
            }
            viewport.zoom = Math.min(viewport.maxZoom, viewport.zoom * 1.1);
            drawImage();
        });
    }
    const zoomOutBtn = document.getElementById('zoom-out-btn');
    if (zoomOutBtn) {
        zoomOutBtn.addEventListener('click', () => {
            const other = shownOtherView();
            if (other) {
                other.zoom(0.9);
                return;
            }
            viewport.zoom = Math.max(viewport.minZoom, viewport.zoom * 0.9);
            drawImage();
        });
    }
    document.getElementById('duplicate-btn')?.addEventListener('click', duplicateSelected);
    document.getElementById('save-btn')?.addEventListener('click', () => requireId('approve-btn').click());
    const gridBtn = document.getElementById('grid-btn');
    if (gridBtn) {
        gridBtn.addEventListener('click', () => gridBtn.classList.toggle('active', toggleGrid()));
    }
    document.getElementById('prev-image-btn')?.addEventListener('click', () => stepImage(-1));
    document.getElementById('next-image-btn')?.addEventListener('click', () => stepImage(1));
    // Optional buttons
    const magicModeBtn = document.getElementById('magic-mode');
    if (magicModeBtn) {
        magicModeBtn.addEventListener('click', () => {
            setMode('magic');
            updateButtonStates();
            // Load the server's model and encode this image now, so the
            // first click does not wait for both. A scene's one click needs
            // no model: it is fitted to the points.
            if (media !== 'scene')
                void import('./sam.js').then(({ prepareSegmentor }) => prepareSegmentor());
        });
    }
    showTaskTools();
}
/** Show or hide the grid of whichever view is showing; true when it is now shown. */
export function toggleGrid() {
    const other = shownOtherView();
    if (other)
        return other.toggleGrid();
    setGridEnabled(!gridEnabled);
    drawImage();
    return gridEnabled;
}
function updateButtonStates() {
    document.querySelectorAll('.control-btn').forEach(btn => {
        if (btn.id === `${mode}-mode`) {
            btn.classList.add('active');
        }
        else if (btn.id !== 'grid-btn') {
            btn.classList.remove('active');
        }
    });
}
//# sourceMappingURL=toolControls.js.map