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

import { api } from '../core/api.js';
import type { Box3D, Camera, Point } from '../core/types.js';
import { latest } from '../core/latest.js';

let camera: Camera | null = null;
/** The camera asked for, so that it is asked for once however many need it. */
let asked: { filename: string; read: Promise<Camera | null> } | null = null;
const cameras = latest();
const listeners: Array<() => void> = [];

/** Told when there is a camera to draw the boxes with, or no longer. */
export function onCameraChange(listener: () => void): void {
    listeners.push(listener);
}

function setCamera(next: Camera | null): void {
    if (next === camera) return;
    camera = next;
    for (const listener of listeners) listener();
}

/**
 * Fetch the camera for one image. Cheap and idempotent: the server reads it
 * from the depth record rather than re-estimating anything.
 */
export function loadCamera(project: string, filename: string): Promise<Camera | null> {
    if (asked?.filename === filename) return asked.read;
    forgetCamera();
    const isLatest = cameras.watch();
    const read = api.depth.camera(project, filename).then((found) => {
        if (isLatest()) setCamera(found);
        return found;
    }).catch((): null => {
        // The boxes are not drawn until there is a camera to draw them with; the next to need it asks again.
        if (isLatest()) forgetCamera();
        return null;
    });
    asked = { filename, read };
    return read;
}

export function forgetCamera(): void {
    setCamera(null);
    asked = null;
    cameras.begin();
}

type Vec3 = [number, number, number];

/**
 * The box's own width, height and length directions, in the camera frame.
 *
 * The columns of `Ry(yaw) Rx(pitch) Rz(roll)` -- the same rotation as the
 * server's `Box3D.rotation()`, and three.js's Euler order 'YXZ'. Pitch and
 * roll default to zero, which is what a box stored before they existed means.
 */
function basis(box: Box3D): { width: Vec3; height: Vec3; length: Vec3 } {
    const cy = Math.cos(box.yaw), sy = Math.sin(box.yaw);
    const cp = Math.cos(box.pitch ?? 0), sp = Math.sin(box.pitch ?? 0);
    const cr = Math.cos(box.roll ?? 0), sr = Math.sin(box.roll ?? 0);
    return {
        width: [cy * cr + sy * sp * sr, cp * sr, -sy * cr + cy * sp * sr],
        height: [-cy * sr + sy * sp * cr, cp * cr, sy * sr + cy * sp * cr],
        length: [sy * cp, -sp, cy * cp],
    };
}

/** A point given in the box's own axes, in the camera frame. */
function fromBox(box: Box3D, dx: number, dy: number, dz: number): Vec3 {
    const { width: w, height: h, length: l } = basis(box);
    return [
        box.cx + w[0] * dx + h[0] * dy + l[0] * dz,
        box.cy + w[1] * dx + h[1] * dy + l[1] * dz,
        box.cz + w[2] * dx + h[2] * dy + l[2] * dz,
    ];
}

/** The eight corners of a box, in metres, in the camera frame. */
export function corners(box: Box3D): Array<[number, number, number]> {
    const halfW = box.width / 2;
    const halfH = box.height / 2;
    const halfL = box.length / 2;
    const points: Array<[number, number, number]> = [];
    // +y is down, so the bottom face comes first -- the same order the server
    // uses in Box3D.corners(), which keeps EDGES valid on both sides.
    for (const dy of [halfH, -halfH]) {
        for (const [dx, dz] of [[-halfW, -halfL], [halfW, -halfL],
                                [halfW, halfL], [-halfW, halfL]] as const) {
            points.push(fromBox(box, dx, dy, dz));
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
    const cross = (o: Point, a: Point, b: Point) => (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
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

/** A number a box is made of: its centre, its extents, its angles. */
export type Box3DField = 'cx' | 'cy' | 'cz' | HandleAxis | 'yaw' | 'pitch' | 'roll';

/** One of the box's numbers; an angle an old box lacks is 0. */
export function fieldOf(box: Box3D, field: Box3DField): number {
    switch (field) {
        case 'cx': return box.cx;
        case 'cy': return box.cy;
        case 'cz': return box.cz;
        case 'width': return box.width;
        case 'height': return box.height;
        case 'length': return box.length;
        case 'yaw': return box.yaw;
        case 'pitch': return box.pitch ?? 0;
        case 'roll': return box.roll ?? 0;
    }
}

/** ``box`` with one of its numbers replaced. */
export function withField(box: Box3D, field: Box3DField, value: number): Box3D {
    switch (field) {
        case 'cx': return { ...box, cx: value };
        case 'cy': return { ...box, cy: value };
        case 'cz': return { ...box, cz: value };
        case 'width': return { ...box, width: value };
        case 'height': return { ...box, height: value };
        case 'length': return { ...box, length: value };
        case 'yaw': return { ...box, yaw: value };
        case 'pitch': return { ...box, pitch: value };
        case 'roll': return { ...box, roll: value };
    }
}

/** The unit vector of a box axis, with its rotation applied. */
export function axisDirection(box: Box3D, axis: HandleAxis): Vec3 {
    return basis(box)[axis];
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

    // The turn handle stands off the top face, clear of the box itself. It
    // turns yaw, about the camera's vertical, so it stands straight up from
    // the centre even when the box is tilted.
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
