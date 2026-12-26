/** Copy and paste of a shape, on this image, another one or another page: it is on the clipboard as JSON. */
import { SHAPE_NAME } from '../core/annotypes/shapes.js';
import type { Annotation, AnnotationKind, Box3D, Keypoint, Point } from '../core/types.js';
import { isRecord } from '../core/json.js';
import { notify, notifyError } from '../ui/tray.js';
import { pushToUndoStack } from './annotations.js';
import type { Size } from '../core/annotypes/moving.js';
import { scaleAnnotation } from './geometry.js';
import { inView, setAnnotations } from './state/image.js';
import { select, selection } from './state/selection.js';
import { TEXT_LABEL, work } from './state/task.js';

interface Copied {
    annotation: Annotation;
    /** The size of the image it was copied from; a scene has none. */
    imageSize?: Size;
}

export async function copySelected(): Promise<void> {
    if (!selection.annotation) return;
    // With the size of its image, which a paste on another one is scaled by.
    const imageSize = inView.picture ? { width: inView.picture.width, height: inView.picture.height } : undefined;
    try {
        await navigator.clipboard.writeText(JSON.stringify({ ...selection.annotation, imageSize }));
    } catch (error) {
        notifyError('Could not copy the annotation', error);
    }
}

// ---------------------------------------------------------------- what is on the clipboard

const isNumber = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const hasNumbers = (value: unknown, names: readonly string[]): value is Record<string, unknown> =>
    isRecord(value) && names.every((name) => isNumber(value[name]));
const isPlace = (value: unknown): value is Point => hasNumbers(value, ['x', 'y']);
const isJoint = (value: unknown): value is Keypoint =>
    Array.isArray(value) && value.length === 3 && value.every(isNumber) && [0, 1, 2].includes(value[2]);
const isSolid = (value: unknown): value is Box3D =>
    hasNumbers(value, ['cx', 'cy', 'cz', 'length', 'width', 'height', 'yaw'])
    && [value.pitch, value.roll].every((angle) => angle === undefined || isNumber(angle));
const isSize = (value: unknown): value is Size =>
    hasNumbers(value, ['width', 'height']) && Number(value.width) > 0 && Number(value.height) > 0;

const isBoxed = (shape: Record<string, unknown>): boolean => hasNumbers(shape, ['x', 'y', 'width', 'height']);
/** A list of one or more, each as `each` says. */
const isListOf = (value: unknown, each: (entry: unknown) => boolean): boolean =>
    Array.isArray(value) && value.length > 0 && value.every(each);

/** What each type that can be copied has for a geometry. */
const HAS_GEOMETRY: Partial<Record<AnnotationKind, (shape: Record<string, unknown>) => boolean>> = {
    rect: isBoxed,
    obbox: isBoxed,
    polygon: ({ points }) => isListOf(points, isPlace),
    polyline: ({ points }) => isListOf(points, isPlace),
    point: ({ points }) => isListOf(points, isPlace),
    keypoints: ({ keypoints }) => isListOf(keypoints, isJoint),
    box3d: ({ box3d }) => isSolid(box3d),
};

/** Whether it is a shape as `copySelected` writes one: its geometry, and all that drawing and saving it reads. */
function isShape(value: Record<string, unknown>): value is Record<string, unknown> & Annotation {
    const hasGeometry = Object.entries(HAS_GEOMETRY).find(([type]) => type === value.type)?.[1];
    return Boolean(hasGeometry?.(value)) && typeof value.label === 'string' && isNumber(value.rotation)
        && (value.attributes === undefined || isRecord(value.attributes))
        && (value.textMeta === undefined || isRecord(value.textMeta))
        && (value.text === undefined || typeof value.text === 'string');
}

/** The shape a text holds, or null when it holds something else. */
function parseCopied(text: string): Copied | null {
    let found: unknown;
    try {
        found = JSON.parse(text);
    } catch {
        return null;
    }
    if (!isRecord(found)) return null;
    const { imageSize, ...annotation } = found;
    if (!isShape(annotation)) return null;
    return { annotation, imageSize: isSize(imageSize) ? imageSize : undefined };
}

/** Whether the task in hand has shapes of this type. */
function takesShape(type: AnnotationKind): boolean {
    const { shape, rotates, key } = work.type;
    return type === shape || (rotates && (type === 'rect' || type === 'obbox')) || (key === 'text_region' && type === 'polygon');
}

/** Why a shape cannot be pasted into the task in hand; null when it can. */
function misfit({ type, label }: Annotation): string | null {
    const { task } = work;
    if (!takesShape(type)) return `A ${SHAPE_NAME[type]} does not fit the task ${task.name}`;
    // A line of text needs no class.
    if (task.classes.includes(label) || (work.type.key === 'text_region' && label === TEXT_LABEL)) return null;
    return `The task ${task.name} has no class ${label}`;
}

export async function paste(): Promise<void> {
    let text: string;
    try {
        text = await navigator.clipboard.readText();
    } catch (error) {
        notifyError('Could not read the clipboard', error);
        return;
    }
    const copied = parseCopied(text);
    if (!copied) {
        notify({ tone: 'warn', title: 'Nothing to paste', body: 'The clipboard holds no shape. Select one and copy it first.' });
        return;
    }
    const { annotation, imageSize } = copied;
    if (inView.readOnly) return;
    const reason = misfit(annotation);
    if (reason) {
        notify({ tone: 'warn', title: 'Not pasted', body: `${reason}.` });
        return;
    }
    if (!pushToUndoStack()) return;
    // A 3D box is pasted where it was: its metres mean the same in any scene.
    const pasted = annotation.type === 'box3d' || !inView.picture ? annotation
        : scaleAnnotation(annotation, imageSize ?? inView.picture, inView.picture);
    if (pasted.type !== 'box3d') {
        pasted.x = (pasted.x ?? 0) + 10;
        pasted.y = (pasted.y ?? 0) + 10;
    }
    if (pasted.type === 'rect' && work.type.rotates) pasted.type = 'obbox';
    // The copy may come from another project: it answers the task in hand here.
    pasted.task = work.task.key;
    setAnnotations([...inView.annotations, pasted]);
    select(pasted);
}
