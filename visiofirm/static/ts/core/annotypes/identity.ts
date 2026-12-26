/** Which shape an annotation is, through the copies the undo history makes of it. */
import type { Annotation } from '../types.js';

const shapes = new WeakMap<Annotation, symbol>();

/** What stays the same through its copies. */
export function shapeOf(annotation: Annotation): symbol {
    const known = shapes.get(annotation);
    if (known) return known;
    const shape = Symbol('shape');
    shapes.set(annotation, shape);
    return shape;
}

/** `next` takes the place of `previous`, as the same shape edited. */
export function succeed(previous: Annotation, next: Annotation): void {
    shapes.set(next, shapeOf(previous));
}

/** `copies` are of these annotations, in their order: each is the same shape; they are given back. */
export function asCopies(annotations: readonly Annotation[], copies: Annotation[]): Annotation[] {
    copies.forEach((copy, index) => succeed(annotations[index], copy));
    return copies;
}

/** A copy of the annotations, each still the same shape. */
export const copyShapes = (annotations: Annotation[]): Annotation[] => asCopies(annotations, structuredClone(annotations));

/** The annotation that is the same shape as `annotation`, or null when it is not there. */
export function sameShape(annotations: Annotation[], annotation: Annotation | null): Annotation | null {
    if (!annotation) return null;
    const shape = shapeOf(annotation);
    return annotations.find((other) => shapes.get(other) === shape) ?? null;
}
