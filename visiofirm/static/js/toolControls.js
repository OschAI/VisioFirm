import { mode, gridEnabled, viewport, setupType, setMode, setGridEnabled, setSelectedAnnotation, setCurrentAnnotation, shownOtherView, } from './globals.js';
import { drawImage, resetView } from './annotationDrawing.js';
import { stepImage } from './imageBrowser.js';
import { deleteSelected, duplicateSelected, redo, undo } from './annotationCore.js';
import { requireId } from './dom.js';
export function initToolControls() {
    // The page renders only the drawing tools the project's type uses.
    document.getElementById('rect-mode')?.addEventListener('click', () => {
        setMode('rect');
        setCurrentAnnotation(null);
        updateButtonStates();
        drawImage();
    });
    // A Semantic Segmentation project's label-map tools.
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
    const box3dBtn = document.getElementById('box3d-mode');
    if (box3dBtn) {
        box3dBtn.addEventListener('click', () => {
            setMode('box3d');
            setSelectedAnnotation(null);
            updateButtonStates();
            drawImage();
        });
        // A 3D project offers no other drawing tool, so it starts on this one
        // rather than on a rectangle mode whose button is not even rendered;
        // a 3D scene on the one-click box, which fits itself to what is clicked.
        if (setupType === '3D Bounding Box' || setupType === '3D Scene') {
            setMode(setupType === '3D Scene' ? 'magic' : 'box3d');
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
    const resetBtn = document.getElementById('reset-view');
    if (resetBtn) {
        resetBtn.addEventListener('click', resetView);
    }
    document.getElementById('undo-btn')?.addEventListener('click', undo);
    document.getElementById('redo-btn')?.addEventListener('click', redo);
    document.getElementById('delete-btn')?.addEventListener('click', deleteSelected);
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
            if (setupType !== '3D Scene')
                void import('./sam.js').then(({ prepareSegmentor }) => prepareSegmentor());
        });
    }
    updateButtonStates();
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