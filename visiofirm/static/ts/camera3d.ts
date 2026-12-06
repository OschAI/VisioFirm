/**
 * The camera a 3D project's boxes live in, and how to draw them on the photograph.
 *
 * A 3D box is stored in metres in the camera frame, so showing it on the 2D
 * canvas means projecting its eight corners back through the camera that
 * produced the depth map. MoGe infers that camera per image; where nothing
 * inferred one the server falls back to an assumed 60 degree lens and says so.
 *
 * Held per image and refreshed when the annotator moves, because the focal
 * length is a property of the shot, not of the project.
 */

import { api } from './api.js';
import type { Box3D, Camera } from './types.js';

let camera: Camera | null = null;
let loadedFor = '';

/** The camera for the image on the canvas, or null before it has arrived. */
export function currentCamera(): Camera | null {
    return camera;
}

/**
 * Fetch the camera for one image. Cheap and idempotent: the server reads it
 * from the depth record rather than re-estimating anything.
 */
export async function loadCamera(project: string, filename: string): Promise<Camera | null> {
    if (loadedFor === filename && camera) return camera;
    loadedFor = filename;
    try {
        camera = await api.depth.camera(project, filename);
    } catch {
        // No depth map yet is the ordinary case on a fresh image: the boxes
        // simply are not drawn until there is a camera to draw them with.
        camera = null;
    }
    return camera;
}

export function forgetCamera(): void {
    camera = null;
    loadedFor = '';
}

/** The eight corners of a box, in metres, in the camera frame. */
export function corners(box: Box3D): Array<[number, number, number]> {
    const cos = Math.cos(box.yaw);
    const sin = Math.sin(box.yaw);
    const halfW = box.width / 2;
    const halfH = box.height / 2;
    const halfL = box.length / 2;
    const points: Array<[number, number, number]> = [];
    // +y is down, so the bottom face comes first -- the same order the server
    // uses in Box3D.corners(), which keeps EDGES valid on both sides.
    for (const dy of [halfH, -halfH]) {
        for (const [dx, dz] of [[-halfW, -halfL], [halfW, -halfL],
                                [halfW, halfL], [-halfW, halfL]] as const) {
            points.push([
                box.cx + dx * cos + dz * sin,
                box.cy + dy,
                box.cz - dx * sin + dz * cos,
            ]);
        }
    }
    return points;
}

/** Bottom face, top face, then the four uprights. */
export const EDGES: ReadonlyArray<readonly [number, number]> = [
    [0, 1], [1, 2], [2, 3], [3, 0],
    [4, 5], [5, 6], [6, 7], [7, 4],
    [0, 4], [1, 5], [2, 6], [3, 7],
];

/** A point in metres to image pixels, or null if it is behind the camera. */
export function project(point: readonly [number, number, number]): { x: number; y: number } | null {
    if (!camera || point[2] <= 0.01) return null;
    return {
        x: point[0] * camera.fx / point[2] + camera.cx,
        y: point[1] * camera.fy / point[2] + camera.cy,
    };
}


/**
 * Is an image-space point inside a box's silhouette?
 *
 * The silhouette, not the bounding rectangle: a box seen end-on is a thin
 * parallelogram across a wide rectangle, and hit-testing the rectangle would
 * select it from well outside anything drawn. The convex hull of the eight
 * projected corners is exactly what the wireframe encloses.
 */
export function silhouetteContains(box: Box3D, x: number, y: number): boolean {
    const points = corners(box).map(project).filter((p): p is { x: number; y: number } => p !== null);
    if (points.length < 3) return false;
    const hull = convexHull(points);
    let inside = false;
    for (let i = 0, j = hull.length - 1; i < hull.length; j = i++) {
        const a = hull[i];
        const b = hull[j];
        if ((a.y > y) !== (b.y > y) && x < ((b.x - a.x) * (y - a.y)) / (b.y - a.y) + a.x) {
            inside = !inside;
        }
    }
    return inside;
}

/** Andrew's monotone chain, over at most eight points. */
function convexHull(points: Array<{ x: number; y: number }>): Array<{ x: number; y: number }> {
    const sorted = [...points].sort((a, b) => (a.x - b.x) || (a.y - b.y));
    const cross = (o, a, b) => (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
    const half = (source: Array<{ x: number; y: number }>) => {
        const out: Array<{ x: number; y: number }> = [];
        for (const point of source) {
            while (out.length >= 2 && cross(out[out.length - 2], out[out.length - 1], point) <= 0) {
                out.pop();
            }
            out.push(point);
        }
        out.pop();
        return out;
    };
    return [...half(sorted), ...half([...sorted].reverse())];
}

/** Which extent a face handle drags, and which way the face points. */
export type HandleAxis = 'width' | 'height' | 'length';

export interface Handle {
    /** `width+`, `height-`, `yaw`, … — stable, so a drag can be resumed. */
    readonly id: string;
    readonly axis: HandleAxis | 'yaw';
    /** +1 or -1: which of the pair of faces this one is. */
    readonly side: number;
    /** Where it sits on screen, in image pixels. */
    readonly at: { x: number; y: number };
    /**
     * A metre along this handle's axis, in image pixels. Dragging converts
     * through this, so a face moves with the pointer at any distance or zoom.
     */
    readonly perMetre: { x: number; y: number };
}

/** The unit vector of a box axis, with yaw applied. */
function axisDirection(box: Box3D, axis: HandleAxis): [number, number, number] {
    const cos = Math.cos(box.yaw);
    const sin = Math.sin(box.yaw);
    if (axis === 'height') return [0, 1, 0];
    // +x and +z turn with the yaw; +y is the axis it turns about.
    return axis === 'width' ? [cos, 0, -sin] : [sin, 0, cos];
}

const EXTENT: Record<HandleAxis, (box: Box3D) => number> = {
    width: (box) => box.width,
    height: (box) => box.height,
    length: (box) => box.length,
};

/**
 * The grab points for a selected box: one at the centre of each face, and one
 * to turn it by.
 *
 * Face handles rather than corner ones for the dragging, because a corner is
 * ambiguous in a single view -- it could be moving along any of three axes,
 * and picking one for the annotator guesses wrong half the time. A face moves
 * along its own normal and nothing else, which is a gesture with one meaning.
 */
export function handles(box: Box3D): Handle[] {
    const found: Handle[] = [];
    const centre: [number, number, number] = [box.cx, box.cy, box.cz];

    for (const axis of ['width', 'height', 'length'] as const) {
        const direction = axisDirection(box, axis);
        const half = EXTENT[axis](box) / 2;
        for (const side of [1, -1]) {
            const face: [number, number, number] = [
                centre[0] + direction[0] * half * side,
                centre[1] + direction[1] * half * side,
                centre[2] + direction[2] * half * side,
            ];
            const at = project(face);
            const along = project([
                face[0] + direction[0] * side,
                face[1] + direction[1] * side,
                face[2] + direction[2] * side,
            ]);
            if (!at || !along) continue;
            found.push({
                id: `${axis}${side > 0 ? '+' : '-'}`,
                axis, side, at,
                perMetre: { x: along.x - at.x, y: along.y - at.y },
            });
        }
    }

    // The turn handle stands off the top face, clear of the box itself.
    const up = project([box.cx, box.cy - box.height / 2 - YAW_HANDLE_METRES, box.cz]);
    const pivot = project(centre);
    if (up && pivot) {
        found.push({
            id: 'yaw', axis: 'yaw', side: 1, at: up,
            perMetre: { x: up.x - pivot.x, y: up.y - pivot.y },
        });
    }
    return found;
}

/** How far above the box the turn handle floats, in metres. */
const YAW_HANDLE_METRES = 0.45;
