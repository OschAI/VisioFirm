/** Moving a whole shape over its picture: it stops at the edges and keeps its form. */
import type { Point } from '../types.js';
import { keypointsBounds, updateKeypointsBox } from './keypoints.js';
import type { PathShape, PoseShape } from './shapes.js';

export interface Size {
    width: number;
    height: number;
}

/** How far [min, max] may move by `by` and stay in [0, limit]. */
const within = (by: number, min: number, max: number, limit: number): number => Math.max(-min, Math.min(by, limit - max));

export function shiftPath(path: PathShape, by: Point, picture: Size): void {
    if (!path.points.length) return;
    const xs = path.points.map((point) => point.x);
    const ys = path.points.map((point) => point.y);
    const dx = within(by.x, Math.min(...xs), Math.max(...xs), picture.width);
    const dy = within(by.y, Math.min(...ys), Math.max(...ys), picture.height);
    path.points = path.points.map(({ x, y }) => ({ x: x + dx, y: y + dy }));
}

export function shiftPose(pose: PoseShape, by: Point, picture: Size): void {
    const box = keypointsBounds(pose.keypoints);
    if (!box) return;
    const dx = within(by.x, box.x, box.x + box.width, picture.width);
    const dy = within(by.y, box.y, box.y + box.height, picture.height);
    pose.keypoints = pose.keypoints.map(([x, y, v]) => (v > 0 ? [x + dx, y + dy, v] : [x, y, v]));
    updateKeypointsBox(pose);
}
