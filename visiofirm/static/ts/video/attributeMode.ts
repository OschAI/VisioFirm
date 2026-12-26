/** Attribute mode in the video editor: the objects of the shown frame, and the canvas that follows them. */
import { requireId, requireQuery } from '../core/dom.js';
import { AttributeMode } from '../editor/shared/attributeMode.js';
import { boundsOf, frameObject } from '../editor/shared/bounds.js';
import type { KeyLayer } from '../ui/keyboard/actions.js';
import { attributesOf, focusAttribute, objectName, setAttribute } from './panel.js';
import { isPlaying, onFrame } from './player.js';
import { inView } from './state/frames.js';
import { colourOf } from './state/page.js';
import { onSelection, select, selection } from './state/selection.js';
import { fitZoom, resetView, showAt, viewport } from './state/view.js';
import { pickTool } from './toolbar.js';

let mode: AttributeMode | null = null;
/** The track last worked on: the next frame starts on it. */
let trackId: number | null | undefined = null;

export const attributeModeKeys: KeyLayer = (combo, event) => mode?.keys(combo, event) ?? false;
export const hasObjects = (): boolean => (mode?.on ?? false) || inView.annotations.length > 0;
export const toggleAttributeMode = (): void => mode?.toggle();
/** The canvas took another size, and shows the whole frame: go back to the object. */
export const attributesOnResize = (): void => mode?.reframe();

export function initAttributeMode(): void {
    /** The view before the mode moved it. */
    let before: { x: number; y: number; zoom: number; width: number; height: number } | null = null;
    const editor = new AttributeMode({
        stage: requireQuery('.vv-stage'),
        form: requireId('video-object-panel'),
        objects: () => inView.annotations,
        elsewhere: 'Go to another frame',
        selected: () => selection.annotation,
        show: (annotation) => {
            pickTool('select');
            select(annotation);
            trackId = annotation.track_id;
            const bounds = boundsOf(annotation);
            if (bounds) showAt(frameObject(bounds, viewport, fitZoom()));
        },
        name: objectName,
        colour: (annotation) => colourOf(annotation.label, '#64748b'),
        attributes: attributesOf,
        set: (annotation, key, value) => void setAttribute(annotation, key, value),
        focus: focusAttribute,
        enter: () => {
            const { x, y, zoom, width, height } = viewport;
            before ??= { x, y, zoom, width, height };
        },
        leave: () => {
            const kept = before;
            before = null;
            if (kept?.width === viewport.width && kept.height === viewport.height) showAt({ x: kept.x, y: kept.y, zoom: kept.zoom });
            else resetView();
        },
    });
    mode = editor;
    onSelection(() => editor.render());
    // Another frame is shown: the mode goes on with the same track, when it is there.
    onFrame(() => {
        if (!isPlaying()) editor.restart(inView.annotations.find((annotation) => trackId != null && annotation.track_id === trackId));
    });
}
