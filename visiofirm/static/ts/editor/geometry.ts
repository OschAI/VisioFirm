/** Keeping shapes on the image, and copies of them for this image or another. */
import { updateKeypointsBox } from '../core/annotypes/keypoints.js';
import type { Size } from '../core/annotypes/moving.js';
import { updatePolylineBox } from '../core/annotypes/polyline.js';
import { isBox, isBox3D, isPath, isPoint, isPose, type BoxShape, type PathShape, type PointShape, type PoseShape } from '../core/annotypes/shapes.js';
import type { Annotation, Keypoint, Point } from '../core/types.js';
import { axisDirection } from '../scene3d/camera.js';
import { inView } from './state/image.js';
import { GRID_SIZE, grid } from './state/view.js';

const snapped = (value: number): number => (grid.shown ? Math.round(value / GRID_SIZE) * GRID_SIZE : value);

export function clampToImageBounds(point: Point): Point {
    const { picture } = inView;
    if (!picture) return point;
    return {
        x: snapped(Math.max(0, Math.min(point.x, picture.width))),
        y: snapped(Math.max(0, Math.min(point.y, picture.height))),
    };
}

/** The corners of a box as it is turned. */
function cornersOf(box: BoxShape): Point[] {
    const centerX = box.x + box.width / 2;
    const centerY = box.y + box.height / 2;
    const rad = (box.rotation || 0) * Math.PI / 180;
    const cos = Math.cos(rad);
    const sin = Math.sin(rad);
    return [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([sx, sy]) => {
        const dx = sx * box.width / 2;
        const dy = sy * box.height / 2;
        return { x: centerX + (dx * cos - dy * sin), y: centerY + (dx * sin + dy * cos) };
    });
}

/** How far to move a span [min, max] into [0, limit]; one too long is aligned at 0. */
function shiftInto(min: number, max: number, limit: number): number {
    const shift = max > limit ? limit - max : 0;
    return min + shift < 0 ? -min : shift;
}

function clampPath(path: PathShape): void {
    path.points = path.points.map(clampToImageBounds);
    if (path.type === 'polyline') updatePolylineBox(path);
}

/** Put a point somewhere: the click itself and the place it is saved with. */
export function movePoint(annotation: PointShape, to: Point): void {
    annotation.points = [to];
    annotation.x = to.x;
    annotation.y = to.y;
}

function clampPose(pose: PoseShape): void {
    pose.keypoints = pose.keypoints.map(([x, y, v]): Keypoint => {
        if (v === 0) return [x, y, v];
        const point = clampToImageBounds({ x, y });
        return [point.x, point.y, v];
    });
    updateKeypointsBox(pose);
}

/** Keep a box on the image, by its (rotated) corners. */
export function clampBox(box: BoxShape): void {
    if (!inView.picture) return;
    const corners = cornersOf(box);
    const xs = corners.map((corner) => corner.x);
    const ys = corners.map((corner) => corner.y);
    box.x += shiftInto(Math.min(...xs), Math.max(...xs), inView.picture.width);
    box.y += shiftInto(Math.min(...ys), Math.max(...ys), inView.picture.height);
}

/** A copy of ``annotation`` sized for another image: the pasted end of copy-paste. */
export function scaleAnnotation(annotation: Annotation, from: Size, to: Size): Annotation {
    const sx = to.width / from.width;
    const sy = to.height / from.height;
    const scaled = structuredClone(annotation);
    const place = ({ x, y }: Point): Point => ({ x: x * sx, y: y * sy });
    if (isBox(scaled)) {
        Object.assign(scaled, place(scaled), { width: scaled.width * sx, height: scaled.height * sy });
    } else if (isPath(scaled)) {
        scaled.points = scaled.points.map(place);
        if (scaled.type === 'polyline') updatePolylineBox(scaled);
    } else if (isPose(scaled)) {
        scaled.keypoints = scaled.keypoints.map(([x, y, v]): Keypoint => [x * sx, y * sy, v]);
        updateKeypointsBox(scaled);
    } else if (isPoint(scaled)) {
        movePoint(scaled, place(scaled.points[0]));
    }
    return scaled;
}

/** A copy of ``annotation`` offset from it and kept on the image. */
export function duplicateAnnotation(annotation: Annotation): Annotation {
    const duplicate = structuredClone(annotation);
    if (isBox(duplicate)) {
        if (!inView.picture) return duplicate;
        duplicate.x = Math.max(0, Math.min(1.3 * duplicate.x, inView.picture.width - duplicate.width));
        duplicate.y = Math.max(0, Math.min(1.3 * duplicate.y, inView.picture.height - duplicate.height));
    } else if (isPath(duplicate)) {
        clampPath(duplicate);
    } else if (isPoint(duplicate)) {
        movePoint(duplicate, clampToImageBounds(duplicate.points[0]));
    } else if (isPose(duplicate)) {
        clampPose(duplicate);
    } else if (isBox3D(duplicate)) {
        // Beside the original, along its width: the next chair in a row.
        const box = duplicate.box3d;
        const [x, y, z] = axisDirection(box, 'width');
        duplicate.box3d = { ...box, cx: box.cx + x * box.width, cy: box.cy + y * box.width, cz: box.cz + z * box.width };
    }
    return duplicate;
}
