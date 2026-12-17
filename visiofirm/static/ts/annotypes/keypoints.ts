/**
 * Keypoints with a per-class skeleton template: placed in template order,
 * each joint visible (2), occluded (1) or not labelled (0).
 */
import type { Keypoint, Skeleton } from '../types.js';
import type { AnnotationTypeUI } from './registry.js';
import type { Annotation } from '../types.js';

export const KEYPOINTS_UI: AnnotationTypeUI = {
    key: 'keypoints',
    icon: 'fa-solid fa-person',
    shape: 'keypoints',
    perItem: false,
    tools: ['keypoints', 'select'],
    rotates: false,
    paints: false,
    models: 'pose',
    fromOutline: () => null,
};

/** The class skeleton from the project's tasks, or null when it has none. */
export function skeletonOf(schemas: Record<string, { skeleton?: Skeleton | null }> | undefined,
                           label: string): Skeleton | null {
    return schemas?.[label]?.skeleton ?? null;
}

/** A joint's display name: the template's, or "Point N" without a template. */
export function keypointName(skeleton: Skeleton | null, index: number): string {
    return skeleton?.points[index]?.name ?? `Point ${index + 1}`;
}

/** Mirror a pose left to right about its own horizontal centre, swapping flip pairs. */
export function mirrorKeypoints(points: readonly Keypoint[], skeleton: Skeleton | null): Keypoint[] {
    const placed = points.filter(([, , v]) => v > 0);
    if (!placed.length) return points.map(([x, y, v]) => [x, y, v]);
    const xs = placed.map(([x]) => x);
    const centre = (Math.min(...xs) + Math.max(...xs)) / 2;
    const pair: number[] = points.map((_, index) => index);
    for (const [left, right] of skeleton?.flip ?? []) {
        if (left < points.length && right < points.length) {
            pair[left] = right;
            pair[right] = left;
        }
    }
    const out: Keypoint[] = points.map(([x, y, v]): Keypoint => (
        v === 0 ? [0, 0, 0] : [2 * centre - x, y, v]
    ));
    const swapped: Keypoint[] = new Array(points.length);
    points.forEach((_, index) => { swapped[pair[index]] = out[index]; });
    return swapped;
}

/** The box around the labelled joints, with at least a 1 px side; null when none are placed. */
export function keypointsBounds(points: readonly Keypoint[]):
    { x: number; y: number; width: number; height: number } | null {
    const placed = points.filter(([, , v]) => v > 0);
    if (!placed.length) return null;
    const xs = placed.map(([x]) => x);
    const ys = placed.map(([, y]) => y);
    const minX = Math.min(...xs), maxX = Math.max(...xs);
    const minY = Math.min(...ys), maxY = Math.max(...ys);
    return { x: minX, y: minY, width: Math.max(1, maxX - minX), height: Math.max(1, maxY - minY) };
}

/** Refresh an annotation's derived box after its joints moved. */
export function updateKeypointsBox(annotation: Annotation): void {
    if (!annotation.keypoints?.length) return;
    const box = keypointsBounds(annotation.keypoints);
    if (box) Object.assign(annotation, box);
    else Object.assign(annotation, { x: 0, y: 0, width: 0, height: 0 });
}
