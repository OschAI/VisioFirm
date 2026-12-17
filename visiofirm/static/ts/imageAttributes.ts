/** Attribute mode in the image editor: its objects, and the canvas that follows them. */
import { boundsOf, frameObject } from './annotationBounds.js';
import { drawImage, resetView } from './annotationDrawing.js';
import { AttributeMode } from './attributeMode.js';
import type { KeyLayer } from './actions.js';
import { query, requireId } from './dom.js';
import { onCanvasResize } from './imageHandling.js';
import {
    annotations, classColors, isAnnotationLabelHidden, onAnnotationsChange, onSelectionChange, ownTask, readOnly,
    selectedAnnotation, setSelectedAnnotation, shownOtherView, viewport,
} from './globals.js';
import { annotationNumber, attributesOf, focusAttribute, setAttribute } from './objectPanel.js';
import { showPane } from './sidePanel.js';
import type { Annotation } from './types.js';

let mode: AttributeMode | null = null;
/** The view before the mode moved it. */
let before: { x: number; y: number; zoom: number; width: number; height: number } | null = null;

const objects = (): Annotation[] => annotations.filter((annotation) =>
    !annotation.isPreannotation && ownTask(annotation) && !isAnnotationLabelHidden(annotation.label));

/** Centre the canvas on an object, close enough to see it. */
function zoomTo(annotation: Annotation): void {
    const bounds = boundsOf(annotation);
    // The 3D view has its own camera, and shows the selected box from three sides.
    if (bounds && !shownOtherView()) Object.assign(viewport, frameObject(bounds, viewport, viewport.fitZoom));
}

export const attributeModeKeys: KeyLayer = (combo, event) => mode?.keys(combo, event) ?? false;
export const hasObjects = (): boolean => (mode?.on ?? false) || objects().length > 0;
export const toggleAttributeMode = (): void => mode?.toggle();

export function initImageAttributes(): void {
    const editor = new AttributeMode({
        stage: query('.image-container'),
        form: requireId('pane-object'),
        objects,
        elsewhere: 'Open another image',
        selected: () => selectedAnnotation,
        show: (annotation) => {
            document.getElementById('select-mode')?.click();
            setSelectedAnnotation(annotation);
            showPane('object');
            zoomTo(annotation);
            drawImage();
        },
        name: (annotation) => `${annotation.label} #${annotationNumber(annotation) ?? 1}`,
        colour: (annotation) => classColors[annotation.label] ?? '#64748b',
        attributes: attributesOf,
        set: setAttribute,
        focus: focusAttribute,
        enter: () => {
            const { x, y, zoom, width, height } = viewport;
            before = { x, y, zoom, width, height };
        },
        leave: () => {
            const same = before?.width === viewport.width && before.height === viewport.height;
            if (same) Object.assign(viewport, before);
            before = null;
            // The panel that opened with the mode changed the canvas: the old view fits it no more.
            if (same) drawImage();
            else if (!shownOtherView()) resetView();
        },
    });
    mode = editor;
    onCanvasResize(() => editor.reframe());
    onSelectionChange(() => editor.render());
    onAnnotationsChange(() => editor.render());
    // The next image opens fitted: the mode goes on with its first object.
    window.addEventListener('vf:image-details', () => (readOnly ? editor.leave() : editor.restart()));
}
