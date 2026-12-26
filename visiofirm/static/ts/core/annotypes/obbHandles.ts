/**
 * An oriented box's handles: where they are, which one a pointer is on, what
 * dragging one does, and how they are drawn.
 *
 * The 2D editor's boxes use it on the canvas, and the 3D box views on the
 * face of a 3D box each shows, so a 3D box is resized and turned in those
 * views exactly as an oriented box is on a photograph.
 */

import type { Point } from '../types.js';

/** A box on a plane whose y runs down: its top-left before turning, its size, and its turn in degrees about its centre. */
export interface Obb {
    x: number;
    y: number;
    width: number;
    height: number;
    rotation: number;
}

/** How far above its top edge the rotation handle sits, in screen pixels at 100%. */
export const ROTATION_LIFT = 20;

/** The rotation handle. 0-3 are the corners -- top-left, top-right, bottom-left, bottom-right -- and 4-7 the edges: top, bottom, left, right. */
export const ROTATION_HANDLE = -2;

/** Each handle in the box's own axes, as a share of its half-width and half-height. */
const UNIT_HANDLES: readonly Point[] = [
    { x: -1, y: -1 }, { x: 1, y: -1 }, { x: -1, y: 1 }, { x: 1, y: 1 },
    { x: 0, y: -1 }, { x: 0, y: 1 }, { x: -1, y: 0 }, { x: 1, y: 0 },
];

function centreOf(box: Obb): Point {
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

/** A point given in the box's own axes, from its centre, on the plane. */
function onPlane(box: Obb, local: Point): Point {
    const centre = centreOf(box);
    const rad = (box.rotation || 0) * Math.PI / 180;
    const cos = Math.cos(rad), sin = Math.sin(rad);
    return { x: centre.x + local.x * cos - local.y * sin, y: centre.y + local.x * sin + local.y * cos };
}

/** A point on the plane, in the box's own axes from its centre. */
function inBox(box: Obb, point: Point): Point {
    const centre = centreOf(box);
    const rad = (box.rotation || 0) * Math.PI / 180;
    const cos = Math.cos(rad), sin = Math.sin(rad);
    const dx = point.x - centre.x, dy = point.y - centre.y;
    return { x: dx * cos + dy * sin, y: -dx * sin + dy * cos };
}

/** Whether a point of the plane is in the box, as it is turned. */
export function isInObb(box: Obb, point: Point): boolean {
    const { x, y } = inBox(box, point);
    return Math.abs(x) <= box.width / 2 && Math.abs(y) <= box.height / 2;
}

/** Where the handles are: the eight, then the rotation handle, `lift` above the top edge. */
function handlePoints(box: Obb, lift: number): Point[] {
    const halfWidth = box.width / 2, halfHeight = box.height / 2;
    return [
        ...UNIT_HANDLES.map(unit => onPlane(box, { x: unit.x * halfWidth, y: unit.y * halfHeight })),
        onPlane(box, { x: 0, y: -halfHeight - lift }),
    ];
}

/**
 * The handle within `reach` of `point`, or null: the rotation handle first,
 * when the box has one, then the corners, then the edges.
 */
export function obbHandleAt(box: Obb, point: Point, reach: number, lift: number, rotatable: boolean): number | null {
    const near = (handle: Point) => Math.hypot(point.x - handle.x, point.y - handle.y) < reach;
    const at = handlePoints(box, lift);
    if (rotatable && near(at[8])) return ROTATION_HANDLE;
    const index = at.slice(0, 8).findIndex(near);
    return index >= 0 ? index : null;
}

/** The pointer a handle shows when hovered. */
export function obbCursor(handle: number | null): string {
    if (handle === null) return 'default';
    if (handle === ROTATION_HANDLE) return 'grab';
    if (handle < 4) return 'all-scroll';
    return handle < 6 ? 'ns-resize' : 'ew-resize';
}

/**
 * `box` with corner or edge `handle` dragged to `pointer`: the opposite
 * corner or edge stays where it is, and no side goes under `minSide`.
 */
export function resizeObb(box: Obb, handle: number, pointer: Point, minSide: number): Obb {
    const unit = UNIT_HANDLES[handle];
    const local = inBox(box, pointer);
    const anchor = { x: -unit.x * box.width / 2, y: -unit.y * box.height / 2 };
    const width = unit.x === 0 ? box.width : Math.max(minSide, (local.x - anchor.x) * unit.x);
    const height = unit.y === 0 ? box.height : Math.max(minSide, (local.y - anchor.y) * unit.y);
    const fixed = onPlane(box, anchor);
    const rad = (box.rotation || 0) * Math.PI / 180;
    const cos = Math.cos(rad), sin = Math.sin(rad);
    const moved = { x: -unit.x * width / 2, y: -unit.y * height / 2 };
    const centre = { x: fixed.x - (moved.x * cos - moved.y * sin), y: fixed.y - (moved.x * sin + moved.y * cos) };
    return { x: centre.x - width / 2, y: centre.y - height / 2, width, height, rotation: box.rotation };
}

/** No side of a box gets shorter than this by dragging, in image pixels: one of no size cannot be saved. */
export const MIN_SIDE = 1;

/**
 * The side between an end that stays and one dragged to `to`, which was
 * `before` it so far; `before` says whether it is now. It lies within 0 and
 * `limit`, so an end that stays closer to either than `MIN_SIDE` gives way.
 */
function span(fixed: number, to: number, before: boolean, limit: number): { start: number; size: number; before: boolean } {
    const now = to === fixed ? before : to < fixed;
    const size = Math.max(MIN_SIDE, Math.abs(to - fixed));
    return { start: Math.max(0, Math.min(now ? fixed - size : fixed, limit - size)), size, before: now };
}

/**
 * An upright box with corner or edge `handle` dragged to `pointer`, in a
 * picture of this size. A corner goes past the opposite one, and is then the
 * corner beside it: `handle` says which. An edge stops at the opposite one.
 */
export function resizeUpright(
    box: Omit<Obb, 'rotation'>, handle: number, pointer: Point, picture: { width: number; height: number },
): Omit<Obb, 'rotation'> & { handle: number } {
    const [left, top, right, bottom] = [box.x, box.y, box.x + box.width, box.y + box.height];
    if (handle < 4) {
        const fixed = { x: handle % 2 ? left : right, y: handle < 2 ? bottom : top };
        const across = span(fixed.x, pointer.x, handle % 2 === 0, picture.width);
        const down = span(fixed.y, pointer.y, handle < 2, picture.height);
        return {
            x: across.start, y: down.start, width: across.size, height: down.size,
            handle: (down.before ? 0 : 2) + (across.before ? 0 : 1),
        };
    }
    const at = { x: left, y: top, width: box.width, height: box.height, handle };
    if (handle < 6) {
        const down = handle === 4 ? span(bottom, Math.min(pointer.y, bottom), true, picture.height)
            : span(top, Math.max(pointer.y, top), false, picture.height);
        return { ...at, y: down.start, height: down.size };
    }
    const across = handle === 6 ? span(right, Math.min(pointer.x, right), true, picture.width)
        : span(left, Math.max(pointer.x, left), false, picture.width);
    return { ...at, x: across.start, width: across.size };
}

/** The turn, in degrees, that points the rotation handle at `pointer`. */
export function obbRotationTowards(box: Obb, pointer: Point): number {
    const centre = centreOf(box);
    return Math.atan2(pointer.y - centre.y, pointer.x - centre.x) * 180 / Math.PI + 90;
}

/**
 * Draw the handles of a selected box given in `ctx`'s own units: red dots on
 * its corners and edges, `selected` ringed, and the rotation handle with its
 * arrow when the box can be turned.
 */
export function drawObbHandles(
    ctx: CanvasRenderingContext2D, box: Obb, selected: number, radius: number, lift: number, rotatable: boolean,
): void {
    ctx.save();
    const centre = centreOf(box);
    ctx.translate(centre.x, centre.y);
    if (box.rotation) ctx.rotate(box.rotation * Math.PI / 180);
    const halfWidth = box.width / 2, halfHeight = box.height / 2;
    ctx.fillStyle = 'red';
    UNIT_HANDLES.forEach((unit, index) => {
        const x = unit.x * halfWidth, y = unit.y * halfHeight;
        ctx.beginPath();
        ctx.arc(x, y, radius, 0, Math.PI * 2);
        ctx.fill();
        if (index === selected) {
            ctx.beginPath();
            ctx.arc(x, y, radius + 10, 0, Math.PI * 2);
            ctx.strokeStyle = 'blue';
            ctx.lineWidth = 3;
            ctx.stroke();
        }
    });
    if (rotatable) {
        const handle = { x: 0, y: -halfHeight - lift };
        ctx.fillStyle = 'blue';
        ctx.beginPath();
        ctx.arc(handle.x, handle.y, radius + 2, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = 'white';
        ctx.fillStyle = 'white';
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(handle.x, handle.y, 8, -Math.PI / 2, Math.PI / 3);
        ctx.stroke();
        const angle = Math.PI / 3;
        const arrowSize = 5;
        const arrowX = handle.x + 8 * Math.cos(angle);
        const arrowY = handle.y + 8 * Math.sin(angle);
        ctx.beginPath();
        ctx.moveTo(arrowX, arrowY);
        ctx.lineTo(arrowX - arrowSize * 0.8, arrowY - arrowSize * 0.6);
        ctx.lineTo(arrowX - arrowSize * 0.3, arrowY - arrowSize * 0.3);
        ctx.lineTo(arrowX + arrowSize * 0.4, arrowY - arrowSize * 1.2);
        ctx.fill();
    }
    ctx.restore();
}
