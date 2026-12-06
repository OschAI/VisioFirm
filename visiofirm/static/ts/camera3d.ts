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
