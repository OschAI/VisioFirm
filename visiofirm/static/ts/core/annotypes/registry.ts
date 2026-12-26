/**
 * What the editor does for each annotation type: the browser half of
 * ``visiofirm/annotypes`` (``GET /annotation-types`` lists the server half).
 *
 * The editor asks the active task's type -- its tools, what it stores, whether
 * it turns, paints or lifts -- rather than the project's setup type, so a
 * project can mix tasks of several types and a new type is one entry here.
 * Provisional, like the server's registry: the fields may change before it is declared stable.
 */

import type { Annotation, AnnotationKind } from '../types.js';
import { KEYPOINTS_UI } from './keypoints.js';
import { POINT_UI } from './point.js';
import { POLYLINE_UI } from './polyline.js';

/** The weights a type's pre-annotation picks from: a segmentation task wants -seg. */
export type ModelTask = 'detect' | 'obb' | 'segment' | 'classify' | 'semantic' | 'pose' | 'ocr';

/** The editor's drawing tools; each has a ``#<tool>-mode`` button. */
export type Tool = 'rect' | 'polygon' | 'magic' | 'brush' | 'eraser' | 'fill' | 'box3d' | 'select'
    | 'keypoints' | 'polyline' | 'point' | 'order' | 'mark' | 'span';

/** The object SAM outlined, as the one-click tool returns it. */
export interface Outline {
    polygon: Array<[number, number]>;
    x: number;
    y: number;
    width: number;
    height: number;
}

export interface AnnotationTypeUI {
    /** The registry key, as the server's. */
    readonly key: string;
    /** Font Awesome classes for its tasks' chips. */
    readonly icon: string;
    /** What the editor stores an object of this type as. */
    readonly shape: AnnotationKind;
    /** One per image (a class for the whole picture) rather than objects on it. */
    readonly perItem: boolean;
    /** The tools that make this type's objects, the first one in hand when the task is picked. */
    readonly tools: readonly Tool[];
    /** A drawn rectangle can be turned: Alt+drag, or R held. */
    readonly rotates: boolean;
    /** A label map, painted pixel by pixel, rather than shapes to pick and move. */
    readonly paints: boolean;
    readonly models: ModelTask;
    /** What the one-click tool's outline becomes; ``null`` for nothing usable. */
    fromOutline(outline: Outline, label: string): Annotation | null;
}

function rectangle(shape: AnnotationKind) {
    return (o: Outline, label: string): Annotation => ({
        type: shape, x: o.x, y: o.y, width: o.width, height: o.height, rotation: 0, label, isPreannotation: false,
    });
}

const BOX: AnnotationTypeUI = {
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

const ROTATED_BOX: AnnotationTypeUI = {
    ...BOX,
    key: 'obb',
    icon: 'fa-solid fa-diamond',
    shape: 'obbox',
    rotates: true,
    models: 'obb',
    fromOutline: rectangle('obbox'),
};

const POLYGON: AnnotationTypeUI = {
    key: 'polygon',
    icon: 'fa-solid fa-draw-polygon',
    shape: 'polygon',
    perItem: false,
    tools: ['polygon', 'magic'],
    rotates: false,
    paints: false,
    models: 'segment',
    fromOutline(o: Outline, label: string): Annotation | null {
        if (o.polygon.length < 3) return null;
        return {
            type: 'polygon', points: o.polygon.map(([x, y]) => ({ x, y })), closed: true, label,
            rotation: 0, isPreannotation: false,
        };
    },
};

const CLASSIFICATION: AnnotationTypeUI = {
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

const MASK: AnnotationTypeUI = {
    key: 'mask',
    icon: 'fa-solid fa-paintbrush',
    shape: 'mask',
    perItem: false,
    tools: ['brush', 'eraser', 'fill', 'polygon', 'magic'],
    rotates: false,
    paints: true,
    models: 'semantic',
    // The label map takes SAM's pixels itself (editor/tools/mask.ts), not an outline.
    fromOutline: () => null,
};

const BOX_3D: AnnotationTypeUI = {
    key: 'box3d',
    icon: 'fa-solid fa-cube',
    shape: 'box3d',
    perItem: false,
    tools: ['box3d', 'magic'],
    rotates: false,
    paints: false,
    models: 'detect',
    // The one-click 3D box is lifted on the server (editor/tools/box3d.ts).
    fromOutline: () => null,
};

const TEXT_REGION: AnnotationTypeUI = {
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
const EVENT: AnnotationTypeUI = {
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

const SEGMENT: AnnotationTypeUI = {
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
export const isTimeline = (type: string): boolean => type === EVENT.key || type === SEGMENT.key;

const TYPES = new Map<string, AnnotationTypeUI>();

/** A task's key from its name: "Traffic signs" is ``traffic-signs``, then ``traffic-signs-2`` when taken. */
export function taskKey(name: string, taken: readonly string[] = []): string {
    const base = name.toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60) || 'task';
    let key = base;
    for (let n = 2; taken.includes(key); n += 1) key = `${base}-${n}`;
    return key;
}

/** Add a type's editor half. A key already taken is refused, as on the server. */
export function registerAnnotationTypeUI(type: AnnotationTypeUI): void {
    if (TYPES.has(type.key)) throw new Error(`Annotation type ${type.key} is already registered`);
    TYPES.set(type.key, type);
}

for (const type of [BOX, ROTATED_BOX, POLYGON, CLASSIFICATION, MASK, BOX_3D,
                    KEYPOINTS_UI, POLYLINE_UI, POINT_UI, TEXT_REGION, EVENT, SEGMENT]) {
    registerAnnotationTypeUI(type);
}

/** A type's editor half; a type the editor does not know draws nothing and offers no tool. */
export function annotationTypeUI(key: string): AnnotationTypeUI {
    return TYPES.get(key) ?? { ...CLASSIFICATION, key, icon: 'fa-solid fa-shapes', perItem: false, models: 'detect' };
}
