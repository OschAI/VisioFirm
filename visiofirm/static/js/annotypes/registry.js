/**
 * What the editor does for each annotation type: the browser half of
 * ``visiofirm/annotypes`` (``GET /annotation-types`` lists the server half).
 *
 * The editor asks the active task's type -- its tools, what it stores, whether
 * it turns, paints or lifts -- rather than the project's setup type, so a
 * project can mix tasks of several types and a new type is one entry here.
 * Provisional, like the server's registry: the fields may change before it is declared stable.
 */
import { KEYPOINTS_UI } from './keypoints.js';
import { POINT_UI } from './point.js';
import { POLYLINE_UI } from './polyline.js';
function rectangle(shape) {
    return (o, label) => ({
        type: shape, x: o.x, y: o.y, width: o.width, height: o.height, rotation: 0, label, isPreannotation: false,
    });
}
const BOX = {
    key: 'box',
    icon: 'fa-regular fa-square',
    shape: 'rect',
    perItem: false,
    tools: ['rect'],
    rotates: false,
    paints: false,
    models: 'detect',
    fromOutline: rectangle('rect'),
};
const ROTATED_BOX = {
    ...BOX,
    key: 'obb',
    icon: 'fa-solid fa-diamond',
    shape: 'obbox',
    rotates: true,
    models: 'obb',
    fromOutline: rectangle('obbox'),
};
const POLYGON = {
    key: 'polygon',
    icon: 'fa-solid fa-draw-polygon',
    shape: 'polygon',
    perItem: false,
    tools: ['polygon', 'magic'],
    rotates: false,
    paints: false,
    models: 'segment',
    fromOutline(o, label) {
        if (o.polygon.length < 3)
            return null;
        return {
            type: 'polygon', points: o.polygon.map(([x, y]) => ({ x, y })), closed: true, label,
            rotation: 0, isPreannotation: false,
        };
    },
};
const CLASSIFICATION = {
    key: 'classification',
    icon: 'fa-regular fa-circle-dot',
    shape: 'classification',
    perItem: true,
    tools: ['select'],
    rotates: false,
    paints: false,
    models: 'classify',
    fromOutline: () => null,
};
const MASK = {
    key: 'mask',
    icon: 'fa-solid fa-paintbrush',
    shape: 'mask',
    perItem: false,
    tools: ['brush', 'eraser', 'fill', 'polygon', 'magic'],
    rotates: false,
    paints: true,
    models: 'semantic',
    // The label map takes SAM's pixels itself (maskEditor.ts), not an outline.
    fromOutline: () => null,
};
const BOX_3D = {
    key: 'box3d',
    icon: 'fa-solid fa-cube',
    shape: 'box3d',
    perItem: false,
    tools: ['box3d', 'magic'],
    rotates: false,
    paints: false,
    models: 'detect',
    // The one-click 3D box is lifted on the server (box3dLift.ts).
    fromOutline: () => null,
};
const TEXT_REGION = {
    key: 'text_region',
    icon: 'fa-solid fa-font',
    shape: 'rect',
    perItem: false,
    tools: ['rect', 'polygon', 'order'],
    rotates: true,
    paints: false,
    models: 'ocr',
    fromOutline: rectangle('rect'),
};
// Timeline types: drawn as lanes under the tracks (P's video timeline), not as shapes on the canvas.
const EVENT = {
    key: 'event',
    icon: 'fa-solid fa-flag',
    shape: 'geometry',
    perItem: false,
    tools: ['mark'],
    rotates: false,
    paints: false,
    models: 'detect',
    fromOutline: () => null,
};
const SEGMENT = {
    key: 'segment',
    icon: 'fa-solid fa-ruler-horizontal',
    shape: 'geometry',
    perItem: false,
    tools: ['span'],
    rotates: false,
    paints: false,
    models: 'detect',
    fromOutline: () => null,
};
/** Whether a type's work is on a video's timeline: its events and segments. */
export const isTimeline = (type) => type === EVENT.key || type === SEGMENT.key;
const TYPES = new Map();
/** A task's key from its name: "Traffic signs" is ``traffic-signs``, then ``traffic-signs-2`` when taken. */
export function taskKey(name, taken = []) {
    const base = name.toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'task';
    let key = base;
    for (let n = 2; taken.includes(key); n += 1)
        key = `${base}-${n}`;
    return key;
}
/** Add a type's editor half. A key already taken is refused, as on the server. */
export function registerAnnotationTypeUI(type) {
    if (TYPES.has(type.key))
        throw new Error(`Annotation type ${type.key} is already registered`);
    TYPES.set(type.key, type);
}
for (const type of [BOX, ROTATED_BOX, POLYGON, CLASSIFICATION, MASK, BOX_3D,
    KEYPOINTS_UI, POLYLINE_UI, POINT_UI, TEXT_REGION, EVENT, SEGMENT]) {
    registerAnnotationTypeUI(type);
}
/** A type's editor half; a type the editor does not know draws nothing and offers no tool. */
export function annotationTypeUI(key) {
    return TYPES.get(key) ?? { ...CLASSIFICATION, key, icon: 'fa-solid fa-shapes', perItem: false, models: 'detect' };
}
//# sourceMappingURL=registry.js.map