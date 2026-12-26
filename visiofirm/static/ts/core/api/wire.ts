/** Where the two shapes of an annotation meet: as it crosses the wire, and as the canvas works in it. */
import { maskBox } from '../annotypes/maskBox.js';
import { plainText } from '../json.js';
import type { Annotation, Keypoint, ProjectTask, WireAnnotation } from '../types.js';

/** Task id to key: the server answers with ids, and is told keys. */
const taskKeys = new Map<number, string>();

/** The editor's tasks, so its annotations can be read and written by task key. */
export function rememberTasks(tasks: readonly ProjectTask[]): void {
    taskKeys.clear();
    for (const task of tasks) taskKeys.set(task.id, task.key);
}

/** A joint as the server has it: whatever its third number, it is unlabelled, occluded or visible. */
const joint = ([x, y, v]: number[]): Keypoint => [x, y, v === 1 || v === 0 ? v : 2];

export function fromServer(annotation: WireAnnotation, isPrediction = false): Annotation {
    const out: Annotation = {
        id: annotation.id,
        image_id: annotation.image_id,
        type: annotation.type,
        label: annotation.label,
        rotation: annotation.rotation || 0,
        isPreannotation: isPrediction,
    };
    if (isPrediction && annotation.confidence !== null) out.confidence = annotation.confidence;
    if (isPrediction && annotation.origin) out.origin = annotation.origin;
    if (annotation.run_id) out.run_id = annotation.run_id;
    const task = annotation.task_id === null ? undefined : taskKeys.get(annotation.task_id);
    if (task) out.task = task;

    if (annotation.bbox) {
        const [x, y, width, height] = annotation.bbox;
        Object.assign(out, { x, y, width, height });
    }
    if (annotation.box3d) out.box3d = annotation.box3d;
    if (annotation.attributes) out.attributes = { ...annotation.attributes };
    if (annotation.track_id != null) out.track_id = annotation.track_id;
    if (annotation.keypoints?.length) {
        out.keypoints = annotation.keypoints.map(joint);
    } else if (annotation.type === 'keypoints' && annotation.geometry?.points) {
        out.keypoints = (annotation.geometry.points as number[][]).map(joint);
    }
    if (annotation.geometry) out.geometry = { ...annotation.geometry };
    if (annotation.type === 'polyline' && annotation.geometry?.points) {
        out.points = (annotation.geometry.points as number[][]).map(([x, y]) => ({ x, y }));
        out.closed = false;
    }
    if (annotation.type === 'point' && annotation.geometry) {
        out.points = [{ x: Number(annotation.geometry.x), y: Number(annotation.geometry.y) }];
    }
    if (annotation.mask) {
        out.mask = annotation.mask;
        // The API takes a mask without its box; the editor goes by it.
        if (!annotation.bbox) Object.assign(out, maskBox(annotation.mask));
    }
    if (annotation.segmentation?.length) {
        const flat = annotation.segmentation[0];
        out.points = [];
        for (let i = 0; i + 1 < flat.length; i += 2) out.points.push({ x: flat[i], y: flat[i + 1] });
        out.closed = true;
    }
    if (annotation.text != null) out.text = annotation.text;
    if (annotation.reading_order != null) out.readingOrder = annotation.reading_order;
    if (annotation.text_meta) out.textMeta = annotation.text_meta;
    if (!isPrediction && annotation.confidence !== null) out.confidence = annotation.confidence;
    return out;
}

export function toServer(annotation: Annotation): Record<string, unknown> {
    const out: Record<string, unknown> = {
        label: annotation.label,
        type: annotation.type,
        rotation: annotation.rotation || 0,
    };
    // A 3D box is the whole geometry, and the server's 3D path rejects an
    // annotation without one -- so it is written before anything else.
    if (annotation.box3d) out.box3d = annotation.box3d;
    if (annotation.mask) out.mask = annotation.mask;
    if (annotation.attributes !== undefined) out.attributes = annotation.attributes;
    if (annotation.keypoints) out.keypoints = annotation.keypoints.map(([x, y, v]) => [x, y, v]);
    if (annotation.geometry && !['keypoints', 'polyline', 'point'].includes(annotation.type)) {
        out.geometry = annotation.geometry;
    }
    // The editor moves x/y/width/height and points; those are the geometry.
    if (annotation.type === 'keypoints') {
        // Its joints are above. Without a box of its own, the server puts one around them.
        if (annotation.geometry?.bbox) out.bbox = annotation.geometry.bbox;
    } else if (annotation.points?.length) out.points = annotation.points;
    else if (Number.isFinite(annotation.width)) {
        out.bbox = [annotation.x, annotation.y, annotation.width, annotation.height];
    }
    if (annotation.isPreannotation) {
        out.confidence = annotation.confidence ?? annotation.textMeta?.confidence ?? 1;
        if (annotation.origin) out.origin = annotation.origin;
    }
    if (annotation.text !== undefined) out.text = annotation.text;
    if (annotation.readingOrder !== undefined) out.reading_order = annotation.readingOrder;
    if (annotation.textMeta) {
        // Keep a prediction's confidence in text_meta too, so acceptance does not lose it.
        const meta = annotation.isPreannotation && annotation.confidence !== undefined
            ? { ...annotation.textMeta, confidence: annotation.textMeta.confidence ?? annotation.confidence }
            : annotation.textMeta;
        out.text_meta = meta;
    }
    if (annotation.task) out.task = annotation.task;
    if (annotation.track_id != null) out.track_id = annotation.track_id;
    if (annotation.run_id) out.run_id = annotation.run_id;
    return out;
}

/** What the server has once it stores these: the same text for the same objects, whatever their ids and their order. */
export const contentOf = (annotations: readonly Annotation[]): string =>
    [...new Set(annotations.map((annotation) => plainText(toServer(annotation))))].sort().join('\n');
