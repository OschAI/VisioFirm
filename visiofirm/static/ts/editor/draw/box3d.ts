/** 3D boxes on the photograph. */
import type { Box3DShape } from '../../core/annotypes/shapes.js';
import type { DrawStyle } from '../../core/annotypes/styles.js';
import type { Point } from '../../core/types.js';
import { EDGES, corners, handles, project, type Handle } from '../../scene3d/camera.js';
import { selection } from '../state/selection.js';
import { ctx, toCanvasCoords } from '../state/view.js';
import { goesOn, outline } from './motion.js';
import { styleOf } from './style.js';

const CORNERS = 8;

function strokeEdges(screen: readonly Point[], edges: typeof EDGES): void {
    ctx.beginPath();
    for (const [from, to] of edges) {
        ctx.moveTo(screen[from].x, screen[from].y);
        ctx.lineTo(screen[to].x, screen[to].y);
    }
    ctx.stroke();
}

/**
 * A 3D box on the photograph: its eight corners projected back through the
 * camera that produced the depth map, drawn as a wireframe.
 *
 * The front face is drawn heavier than the back one, which is what makes a
 * flat wireframe read as a solid at a glance. Nothing is drawn until the
 * camera has arrived -- without it there is no way to know where the corners
 * land, and guessing would put the box somewhere confidently wrong.
 */
export function drawBox3D(anno: Box3DShape): void {
    const flat = corners(anno.box3d).map(project).filter((point): point is Point => point !== null);
    if (flat.length < CORNERS) return;

    const style = styleOf(anno);
    const screen = flat.map(point => toCanvasCoords(point.x, point.y));

    ctx.save();
    ctx.setLineDash(style.dash);
    ctx.strokeStyle = style.strokeColor;
    ctx.lineJoin = 'round';

    // The back face and the uprights, then the front face over them.
    ctx.lineWidth = Math.max(1, style.strokeWidth * 0.7);
    ctx.globalAlpha = 0.55 * style.alpha;
    strokeEdges(screen, EDGES.slice(4));

    ctx.globalAlpha = style.alpha;
    ctx.lineWidth = style.strokeWidth;
    strokeEdges(screen, EDGES.slice(0, 4));

    if (style.renderMode !== 'outline') fillBox3DFaces(screen, style.fillColor);

    if (anno === selection.annotation) drawBox3DHandles(anno, screen, style);
    ctx.restore();
}

/** The six faces, as corner indices into `corners()`: bottom, top, then sides. */
const FACES: ReadonlyArray<readonly number[]> = [
    [0, 1, 2, 3], [4, 5, 6, 7],
    [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7],
];

/**
 * Wash every face in the class's fill colour, under the edges.
 *
 * Each face at a fraction of the fill opacity, so where faces overlap the
 * box reads deeper, the way a tinted glass box would -- one flat hull would
 * look like a 2D patch. The colour already carries the style's opacity.
 */
function fillBox3DFaces(screen: Point[], fillColor: string): void {
    ctx.save();
    ctx.setLineDash([]);
    ctx.globalAlpha *= 0.6;
    ctx.fillStyle = fillColor;
    for (const face of FACES) {
        ctx.beginPath();
        ctx.moveTo(screen[face[0]].x, screen[face[0]].y);
        for (const index of face.slice(1)) ctx.lineTo(screen[index].x, screen[index].y);
        ctx.closePath();
        ctx.fill();
    }
    ctx.restore();
}

/** Radius of a face grab point, and of the corner markers, in canvas pixels. */
const HANDLE_RADIUS = 5.5;
const CORNER_RADIUS = 3;
const HANDLE_FACE_COLOUR = '#2563eb';
const HANDLE_TURN_COLOUR = '#f59e0b';

/**
 * The grab points on a selected box, and the marching outline that says it is
 * selected.
 *
 * Corners are marked but not grabbable: in one view a corner could be moving
 * along any of three axes, so a drag on it has no single meaning. The face
 * handles each move along one axis, and the ring above turns it.
 */
function drawBox3DHandles(anno: Box3DShape, screen: Point[], style: DrawStyle): void {
    // Marching ants round the near face say that this one is live.
    goesOn();
    ctx.save();
    ctx.setLineDash([6, 4]);
    ctx.lineDashOffset = -outline.dash;
    ctx.strokeStyle = style.strokeColor;
    ctx.lineWidth = Math.max(2, style.strokeWidth);
    ctx.globalAlpha = 0.9;
    strokeEdges(screen, EDGES.slice(0, 4));
    ctx.restore();

    ctx.save();
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
    ctx.fillStyle = '#ffffff';
    ctx.strokeStyle = style.strokeColor;
    ctx.lineWidth = 1.5;
    for (const corner of screen) {
        ctx.beginPath();
        ctx.arc(corner.x, corner.y, CORNER_RADIUS, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
    }

    for (const handle of handles(anno.box3d)) drawGrabPoint(handle);
    ctx.restore();
}

function drawGrabPoint(handle: Handle): void {
    const at = toCanvasCoords(handle.at.x, handle.at.y);
    ctx.beginPath();
    if (handle.axis === 'yaw') {
        // An open ring, so it does not read as one more face to push.
        ctx.arc(at.x, at.y, HANDLE_RADIUS + 1.5, 0.25 * Math.PI, 1.9 * Math.PI);
        ctx.lineWidth = 2.5;
        ctx.strokeStyle = HANDLE_TURN_COLOUR;
        ctx.stroke();
        return;
    }
    ctx.arc(at.x, at.y, HANDLE_RADIUS, 0, Math.PI * 2);
    ctx.fillStyle = HANDLE_FACE_COLOUR;
    ctx.fill();
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = '#ffffff';
    ctx.stroke();
}
