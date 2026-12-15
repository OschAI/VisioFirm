import { isTypingTarget, requireId } from './dom.js';
import { selectedAnnotation, setupType, annotations, undoStack, currentAnnotation, currentImage, viewport, currentImageKey, setSelectedAnnotation, setSelectedPointIndex, setAnnotations, setMode, clipboardImageResolution, setClipboardImageResolution, setIsRotating, isRotating, } from './globals.js';
import { drawImage, resetView } from './annotationDrawing.js';
import { stepImage } from './imageBrowser.js';
import { deleteSelected, duplicateSelected, pushToUndoStack, redo, scaleAnnotation, undo } from './annotationCore.js';
import { resizeBrush } from './maskEditor.js';
import { commitPolygon } from './annotationInteraction.js';
import { toggleGrid } from './toolControls.js';
import { nudgeBox3D, turnBox3D } from './viewModes.js';
export function initKeyboardShortcuts() {
    document.addEventListener('keydown', (e) => {
        // Check if we are in annotation-view; if not, skip all shortcuts
        const annotationView = document.getElementById('annotation-view');
        if (!annotationView || !annotationView.classList.contains('show')) {
            return;
        }
        // Skip all custom shortcuts if focus is on an input, textarea, or contenteditable element.
        // This allows default browser behavior (e.g., typing, arrow navigation in text) without interference.
        if (isTypingTarget(e.target)) {
            return; // Do nothing; let the default key behavior happen.
        }
        if (e.ctrlKey && e.key === 'a') {
            e.preventDefault();
            setSelectedAnnotation(null);
            setSelectedPointIndex(-1);
            drawImage();
        }
        else if (e.ctrlKey && e.key === 'c') {
            e.preventDefault();
            if (selectedAnnotation) {
                const copyText = JSON.stringify(selectedAnnotation);
                navigator.clipboard.writeText(copyText).then(() => {
                    // A 3D box is in metres and a scene has no picture: there is nothing to scale by.
                    if (currentImage) {
                        setClipboardImageResolution({ width: currentImage.width, height: currentImage.height });
                    }
                    console.log('Annotation copied to clipboard');
                }).catch(err => {
                    console.error('Failed to copy annotation: ', err);
                });
            }
        }
        else if (e.ctrlKey && e.key === 'v') {
            e.preventDefault();
            navigator.clipboard.readText().then(text => {
                try {
                    const pastedAnnotation = JSON.parse(text);
                    if (pastedAnnotation && pastedAnnotation.type) {
                        pushToUndoStack();
                        // A 3D box is pasted where it was: its metres mean the same in any scene.
                        const scaledAnnotation = pastedAnnotation.type === 'box3d' ? pastedAnnotation
                            : scaleAnnotation(pastedAnnotation, clipboardImageResolution, currentImage);
                        if (scaledAnnotation.type !== 'box3d') {
                            scaledAnnotation.x += 10;
                            scaledAnnotation.y += 10;
                        }
                        setAnnotations([...annotations, scaledAnnotation]);
                        setSelectedAnnotation(scaledAnnotation);
                        drawImage();
                    }
                }
                catch (err) {
                    console.error('Failed to paste annotation: ', err);
                }
            }).catch(err => {
                console.error('Failed to read clipboard contents: ', err);
            });
        }
        else if (e.ctrlKey && e.key === 'd') {
            e.preventDefault();
            duplicateSelected();
        }
        else if (e.ctrlKey && (e.key.toLowerCase() === 'y' || (e.shiftKey && e.key.toLowerCase() === 'z'))) {
            e.preventDefault();
            redo();
        }
        else if (e.ctrlKey && e.key === 'z' && undoStack[currentImageKey]?.length > 0) {
            e.preventDefault();
            undo();
        }
        else if (e.key === 'Delete' && selectedAnnotation) {
            e.preventDefault();
            deleteSelected();
        }
        else if (e.key === 'Escape' && currentAnnotation) {
            e.preventDefault();
            commitPolygon();
        }
        else if (e.key === 'r' && setupType === "Oriented Bounding Box" && selectedAnnotation && (selectedAnnotation.type === 'rect' || selectedAnnotation.type === 'obbox')) {
            e.preventDefault();
            setIsRotating(!isRotating);
            drawImage();
        }
        else if (e.key === 'r' && !e.ctrlKey && !e.altKey && !e.shiftKey) {
            e.preventDefault();
            // Present only on a project that draws rectangles.
            document.getElementById('rect-mode')?.click();
        }
        else if (e.ctrlKey && e.key === 's') {
            e.preventDefault();
            requireId('approve-btn').click();
        }
        else if (!e.ctrlKey && (e.key === 'ArrowRight' || e.key === 'ArrowLeft')) {
            e.preventDefault();
            stepImage(e.key === 'ArrowRight' ? 1 : -1);
        }
        else if (e.ctrlKey && selectedAnnotation?.type === 'box3d' && e.key.startsWith('Arrow')) {
            // A 3D box moves along its own axes, in metres; with Shift, up and down.
            e.preventDefault();
            nudgeBox3D(e.key, e.shiftKey);
        }
        else if (!e.ctrlKey && !e.altKey && selectedAnnotation?.type === 'box3d' && ['z', 'x'].includes(e.key.toLowerCase())) {
            e.preventDefault();
            turnBox3D(e.key.toLowerCase() === 'z' ? -1 : 1, e.shiftKey);
        }
        else if (e.ctrlKey && selectedAnnotation && ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(e.key)) {
            e.preventDefault();
            pushToUndoStack();
            const nudge = 1 / viewport.zoom;
            const updatedAnnotation = { ...selectedAnnotation };
            if (updatedAnnotation.type === 'rect' || updatedAnnotation.type === 'obbox') {
                if (e.key === 'ArrowUp')
                    updatedAnnotation.y -= nudge;
                else if (e.key === 'ArrowDown')
                    updatedAnnotation.y += nudge;
                else if (e.key === 'ArrowLeft')
                    updatedAnnotation.x -= nudge;
                else if (e.key === 'ArrowRight')
                    updatedAnnotation.x += nudge;
            }
            else if (updatedAnnotation.type === 'polygon') {
                updatedAnnotation.points = updatedAnnotation.points.map(p => {
                    if (e.key === 'ArrowUp')
                        return { x: p.x, y: p.y - nudge };
                    else if (e.key === 'ArrowDown')
                        return { x: p.x, y: p.y + nudge };
                    else if (e.key === 'ArrowLeft')
                        return { x: p.x - nudge, y: p.y };
                    else if (e.key === 'ArrowRight')
                        return { x: p.x + nudge, y: p.y };
                    return p;
                });
            }
            setAnnotations(annotations.map(a => a === selectedAnnotation ? updatedAnnotation : a));
            setSelectedAnnotation(updatedAnnotation);
            drawImage();
        }
        else if (e.key === 'p' && !e.ctrlKey && !e.altKey && !e.shiftKey) {
            e.preventDefault();
            document.getElementById('polygon-mode')?.click();
        }
        else if (e.key === 's' && !e.ctrlKey && !e.altKey && !e.shiftKey) {
            e.preventDefault();
            setMode('select');
            drawImage();
        }
        else if (e.key === ' ' && !e.ctrlKey && !e.altKey && !e.shiftKey) {
            e.preventDefault();
            resetView();
        }
        else if (e.key === 'g' && !e.ctrlKey && !e.altKey && !e.shiftKey) {
            e.preventDefault();
            document.getElementById('grid-btn')?.classList.toggle('active', toggleGrid());
        }
        // The label map's tools; their buttons exist on a Semantic Segmentation project only.
        else if (['b', 'e', 'f'].includes(e.key) && !e.ctrlKey && !e.altKey && !e.shiftKey) {
            const tool = { b: 'brush', e: 'eraser', f: 'fill' }[e.key];
            document.getElementById(`${tool}-mode`)?.click();
        }
        else if ((e.key === '[' || e.key === ']') && setupType === 'Semantic Segmentation') {
            e.preventDefault();
            resizeBrush(e.key === ']' ? 0.05 : -0.05);
            drawImage();
        }
    });
    document.addEventListener('keyup', (e) => {
        // Check if we are in annotation-view; if not, skip
        const annotationView = document.getElementById('annotation-view');
        if (!annotationView || !annotationView.classList.contains('show')) {
            return;
        }
        // Apply the same input focus check for keyup events as well.
        if (isTypingTarget(e.target)) {
            return;
        }
        if (e.key === 'r' && setupType === "Oriented Bounding Box") {
            setIsRotating(false);
            drawImage();
        }
    });
}
//# sourceMappingURL=keyboardShortcuts.js.map