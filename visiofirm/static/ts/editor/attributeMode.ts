/** Attribute mode in the image editor: its objects, and the canvas that follows them. */
import { boundsOf, frameObject } from './shared/bounds.js';
import { resetView } from './drawing.js';
import { AttributeMode } from './shared/attributeMode.js';
import type { KeyLayer } from '../ui/keyboard/actions.js';
import { requireId, requireQuery } from '../core/dom.js';
import { onCanvasResize } from './canvasSize.js';
import { inView, onAnnotationsChange } from './state/image.js';
import { shownOtherView } from './state/otherView.js';
import { onSelectionChange, select, selection } from './state/selection.js';
import { ownTask, work } from './state/task.js';
import { showAt, viewport } from './state/view.js';
import { isAnnotationPickable } from './state/visible.js';
import { annotationNumber, attributesOf, focusAttribute, setAttribute } from './panels/object.js';
import { showPane } from './panels/side.js';
import type { Annotation } from '../core/types.js';

let mode: AttributeMode | null = null;
/** The view before the mode moved it. */
let before: { x: number; y: number; zoom: number; width: number } | null = null;

const objects = (): Annotation[] => inView.annotations.filter((annotation) =>
    !annotation.isPreannotation && ownTask(annotation) && isAnnotationPickable(annotation));

/** Centre the canvas on an object, close enough to see it. */
function zoomTo(annotation: Annotation): void {
    const bounds = boundsOf(annotation);
    // The 3D view has its own camera, and shows the selected box from three sides.
    if (bounds && !shownOtherView()) showAt(frameObject(bounds, viewport, viewport.fitZoom));
}

export const attributeModeKeys: KeyLayer = (combo, event) => mode?.keys(combo, event) ?? false;
export const hasObjects = (): boolean => (mode?.on ?? false) || objects().length > 0;
export const toggleAttributeMode = (): void => mode?.toggle();
/** Another task is in hand. */
export const attributesOnTask = (): void => mode?.changeTask();

export function initImageAttributes(): void {
    const editor = new AttributeMode({
        stage: requireQuery('.image-container'),
        form: requireId('pane-object'),
        objects,
        elsewhere: 'Open another image',
        selected: () => selection.annotation,
        show: (annotation) => {
            document.getElementById('select-mode')?.click();
            select(annotation);
            showPane('object');
            zoomTo(annotation);
        },
        name: (annotation) => `${annotation.label} #${annotationNumber(annotation) ?? 1}`,
        colour: (annotation) => work.colours[annotation.label] ?? '#64748b',
        attributes: attributesOf,
        set: setAttribute,
        focus: focusAttribute,
        enter: () => {
            const { x, y, zoom, width } = viewport;
            before = { x, y, zoom, width };
        },
        leave: () => {
            const was = before;
            before = null;
            // The panel that opened with the mode changed the canvas: the old view fits it no more.
            if (was && was.width === viewport.width) {
                showAt(was);
            } else if (!shownOtherView()) {
                resetView();
            }
        },
    });
    mode = editor;
    onCanvasResize(() => editor.reframe());
    onSelectionChange(() => editor.render());
    onAnnotationsChange(() => editor.render());
    // The next image opens fitted: the mode goes on with its first object.
    window.addEventListener('vf:image-details', () => (inView.readOnly ? editor.leave() : editor.restart()));
}
