import { boundsOf } from './annotationBounds.js';
import { AttributeMode } from './attributeMode.js';
import { query, requireId } from './dom.js';
import { attributesOf, focusAttribute, objectName, setAttribute } from './videoPanel.js';
import { globals, onVideoSelection, selectAnnotation } from './video_globals.js';
let mode = null;
/** The track last worked on: the next frame starts on it. */
let trackId = null;
export const attributeModeKeys = (combo, event) => mode?.keys(combo, event) ?? false;
export const hasObjects = () => (mode?.on ?? false) || globals.annotations.length > 0;
export const toggleAttributeMode = () => mode?.toggle();
/** Another frame is shown: the mode goes on with the same track, when it is there. */
export function attributesOnFrame() {
    mode?.restart(globals.annotations.find((annotation) => trackId != null && annotation.track_id === trackId));
}
/** The canvas took another size, and shows the whole frame: go back to the object. */
export const attributesOnResize = () => mode?.reframe();
export function initVideoAttributes(view) {
    /** The view before the mode moved it. */
    let before = null;
    const editor = new AttributeMode({
        stage: query('.vv-stage'),
        form: requireId('video-object-panel'),
        objects: () => globals.annotations,
        elsewhere: 'Go to another frame',
        selected: () => globals.selectedAnnotation,
        show: (annotation) => {
            view.select();
            selectAnnotation(annotation);
            trackId = annotation.track_id;
            const bounds = boundsOf(annotation);
            if (bounds)
                view.frame(bounds);
            view.draw();
        },
        name: objectName,
        colour: (annotation) => globals.classColors[annotation.label] ?? '#64748b',
        attributes: attributesOf,
        set: (annotation, key, value) => void setAttribute(annotation, key, value),
        focus: focusAttribute,
        enter: () => {
            const { x, y, zoom } = globals.viewport;
            before ??= { x, y, zoom, width: globals.canvas.width, height: globals.canvas.height };
        },
        leave: () => {
            const kept = before;
            before = null;
            if (kept?.width === globals.canvas.width && kept.height === globals.canvas.height) {
                Object.assign(globals.viewport, { x: kept.x, y: kept.y, zoom: kept.zoom });
                view.draw();
            }
            else
                view.fit();
        },
    });
    mode = editor;
    onVideoSelection(() => editor.render());
}
//# sourceMappingURL=videoAttributes.js.map