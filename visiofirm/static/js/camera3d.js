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
let camera = null;
let loadedFor = '';
/** The camera for the image on the canvas, or null before it has arrived. */
export function currentCamera() {
    return camera;
}
/**
 * Fetch the camera for one image. Cheap and idempotent: the server reads it
 * from the depth record rather than re-estimating anything.
 */
export async function loadCamera(project, filename) {
    if (loadedFor === filename && camera)
        return camera;
    loadedFor = filename;
    try {
        camera = await api.depth.camera(project, filename);
    }
    catch {
        // No depth map yet is the ordinary case on a fresh image: the boxes
        // simply are not drawn until there is a camera to draw them with.
        camera = null;
    }
    return camera;
}
export function forgetCamera() {
    camera = null;
    loadedFor = '';
}
/** The eight corners of a box, in metres, in the camera frame. */
export function corners(box) {
    const cos = Math.cos(box.yaw);
    const sin = Math.sin(box.yaw);
    const halfW = box.width / 2;
    const halfH = box.height / 2;
    const halfL = box.length / 2;
    const points = [];
    // +y is down, so the bottom face comes first -- the same order the server
    // uses in Box3D.corners(), which keeps EDGES valid on both sides.
    for (const dy of [halfH, -halfH]) {
        for (const [dx, dz] of [[-halfW, -halfL], [halfW, -halfL],
            [halfW, halfL], [-halfW, halfL]]) {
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
export const EDGES = [
    [0, 1], [1, 2], [2, 3], [3, 0],
    [4, 5], [5, 6], [6, 7], [7, 4],
    [0, 4], [1, 5], [2, 6], [3, 7],
];
/** A point in metres to image pixels, or null if it is behind the camera. */
export function project(point) {
    if (!camera || point[2] <= 0.01)
        return null;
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
export function silhouetteContains(box, x, y) {
    const points = corners(box).map(project).filter((p) => p !== null);
    if (points.length < 3)
        return false;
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
function convexHull(points) {
    const sorted = [...points].sort((a, b) => (a.x - b.x) || (a.y - b.y));
    const cross = (o, a, b) => (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
    const half = (source) => {
        const out = [];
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
//# sourceMappingURL=camera3d.js.map