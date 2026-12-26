/**
 * Top, side and front views of the selected 3D box, for fitting it exactly.
 *
 * Each is an orthographic camera turned with the box and clipped to a slab
 * just deeper than it, so it shows the box's own points and nothing in front
 * or behind: the box's edges can be laid along the object's without
 * perspective or clutter in the way. They render into the main view's canvas
 * under the panels they sit in (three.js's scissor, as its "multiple
 * elements" example does), so the scene is uploaded to the GPU once.
 *
 * In each view the box's face is edited as an oriented box is on a
 * photograph, with the same handles (`obbHandles`): drag a corner or an edge
 * to resize along the view's two axes, the rotation handle to turn the box
 * about the axis the view looks along, or the inside to move it. A click
 * looks at the box that way in the main view; the wheel zooms.
 */

import { Euler, OrthographicCamera, Quaternion, Vector3, type Scene, type WebGLRenderer } from 'three';
import { centreOf, orientation } from './boxInSpace.js';
import { withField, type HandleAxis } from './camera.js';
import {
    ROTATION_HANDLE, ROTATION_LIFT, drawObbHandles, obbCursor, obbHandleAt, obbRotationTowards, resizeObb,
    type Obb,
} from '../core/annotypes/obbHandles.js';
import { contextOf } from '../core/canvas.js';
import { preferences } from '../core/preferences.js';
import type { Box3D, Point } from '../core/types.js';

const BOX_VIEWS = ['top', 'side', 'front'] as const;
export type BoxViewName = (typeof BOX_VIEWS)[number];

/**
 * Which way each view looks and which way is up on screen, in the box's own
 * axes: x is its width, y its height (pointing down, as in the frame the
 * boxes are levelled in) and z its length.
 */
const FACING: Record<BoxViewName, { look: Vector3; up: Vector3 }> = {
    top: { look: new Vector3(0, 1, 0), up: new Vector3(0, 0, 1) },
    side: { look: new Vector3(-1, 0, 0), up: new Vector3(0, -1, 0) },
    front: { look: new Vector3(0, 0, -1), up: new Vector3(0, -1, 0) },
};

const EXTENT: readonly HandleAxis[] = ['width', 'height', 'length'];
/** How much room a view leaves round the box, as a share of it. */
const MARGIN = 0.6;
/** A press that moves less than this many pixels is a click, not a drag. */
const CLICK_PIXELS = 4;
const MIN_SIDE = 0.01;

/** The box's extent along one of its own axes, and which one it is. */
function along(local: Vector3): HandleAxis {
    const index = [Math.abs(local.x), Math.abs(local.y), Math.abs(local.z)].indexOf(1);
    return EXTENT[index];
}

/** One view's camera, set up for a box: its axes in the scene and metres per pixel. */
interface Frame {
    right: Vector3;
    up: Vector3;
    look: Vector3;
    /** The box's own axis drawn left to right when the frame was set, in its own axes. */
    localRight: Vector3;
    horizontal: HandleAxis;
    vertical: HandleAxis;
    metresPerPixel: number;
}

/** One view: the panel it is in, and how it is looked at. */
interface Pane {
    view: BoxViewName;
    panel: HTMLElement;
    /** The handles, drawn over the view and under its name. */
    overlay: CanvasRenderingContext2D;
    camera: OrthographicCamera;
    zoom: number;
}

interface Drag {
    pane: Pane;
    pointer: number;
    /** A corner or edge (0-7) or the rotation handle; the face's inside, to move it; or outside it, only to click. */
    grip: number | 'move' | 'click';
    box: Box3D;
    face: Obb;
    frame: Frame;
    /** Where the panel was: the page may move and fold around it during the drag. */
    panelAt: DOMRect;
    start: Point;
    /** Still a click: the pointer has not moved far enough to be a drag. */
    pressed: boolean;
}

/** What the views show and change: the main view's selected box, and its camera. */
export interface BoxViewsHost {
    /** The box being shown, or null to show nothing. */
    selected: () => Box3D | null;
    /** Whether the box may be changed here: if not, it has no handles and a press only looks. */
    mayEdit: () => boolean;
    /** Called once as a drag starts changing the box; false when it may not. */
    begin: () => boolean;
    /** The box as the drag leaves it, at each move. */
    edit: (box: Box3D) => void;
    /** Called once a drag that changed the box is let go. */
    end: () => void;
    /** The views must be drawn again: one was zoomed. */
    redraw: () => void;
    /** Point the main camera along `look`, with `up` up on screen. */
    look: (look: Vector3, up: Vector3) => void;
}

function paneOf(view: BoxViewName, panel: HTMLElement): Pane {
    const overlay = document.createElement('canvas');
    overlay.className = 'box-view-handles';
    panel.prepend(overlay);
    return { view, panel, overlay: contextOf(overlay), camera: new OrthographicCamera(), zoom: 1 };
}

export class BoxViews {
    private readonly panes: Pane[];
    private drag: Drag | null = null;
    private readonly listening = new AbortController();

    constructor(panels: Record<BoxViewName, HTMLElement>, private readonly host: BoxViewsHost) {
        this.panes = BOX_VIEWS.map((view) => paneOf(view, panels[view]));
        const { signal } = this.listening;
        for (const pane of this.panes) {
            const { panel } = pane;
            panel.addEventListener('pointerdown', (event) => this.press(pane, event), { signal });
            panel.addEventListener('pointermove', (event) => this.move(pane, event), { signal });
            panel.addEventListener('pointerup', () => this.release(true), { signal });
            panel.addEventListener('pointercancel', () => this.release(false), { signal });
            panel.addEventListener('wheel', (event) => {
                event.preventDefault();
                pane.zoom = Math.min(8, Math.max(0.25, pane.zoom * Math.exp(-event.deltaY / 400)));
                this.host.redraw();
            }, { passive: false, signal });
        }
    }

    /** Take the views out of their panels. */
    dispose(): void {
        this.listening.abort();
        for (const { panel, overlay } of this.panes) {
            overlay.canvas.remove();
            panel.hidden = true;
        }
    }

    private frame({ view, panel, zoom }: Pane, box: Box3D): Frame {
        const turn = orientation(box);
        const { look, up } = FACING[view];
        const right = new Vector3().crossVectors(look, up);
        const horizontal = along(right);
        const vertical = along(up);
        const fit = Math.max(
            box[horizontal] / Math.max(1, panel.clientWidth),
            box[vertical] / Math.max(1, panel.clientHeight),
        );
        return {
            right: right.clone().applyQuaternion(turn),
            up: up.clone().applyQuaternion(turn),
            look: look.clone().applyQuaternion(turn),
            localRight: right,
            horizontal, vertical,
            metresPerPixel: fit * (1 + MARGIN) / zoom,
        };
    }

    /**
     * The face of `box` a view shows, in the view's pixels: centred on
     * `anchor`, with the turn the box has made in the view since `frame`.
     */
    private face({ panel }: Pane, box: Box3D, frame: Frame, anchor: Vector3): Obb {
        const offset = centreOf(box).sub(anchor);
        const width = box[frame.horizontal] / frame.metresPerPixel;
        const height = box[frame.vertical] / frame.metresPerPixel;
        const x = panel.clientWidth / 2 + offset.dot(frame.right) / frame.metresPerPixel;
        const y = panel.clientHeight / 2 - offset.dot(frame.up) / frame.metresPerPixel;
        // Screen y runs down, so a turn anticlockwise in the view is a negative rotation.
        const axis = frame.localRight.clone().applyQuaternion(orientation(box));
        const rotation = -Math.atan2(axis.dot(frame.up), axis.dot(frame.right)) * 180 / Math.PI;
        return { x: x - width / 2, y: y - height / 2, width, height, rotation };
    }

    /** Draw the views into `renderer`'s canvas, after the main view has been drawn, and their handles over them. */
    render(renderer: WebGLRenderer, scene: Scene): void {
        const shown = this.host.selected();
        for (const { panel } of this.panes) panel.hidden = shown === null;
        if (!shown) return;
        const canvas = renderer.domElement.getBoundingClientRect();
        renderer.setScissorTest(true);
        for (const pane of this.panes) {
            const rect = pane.panel.getBoundingClientRect();
            if (rect.width < 2 || rect.height < 2) continue;
            // While dragging, the drag's frame and the box as it was: the view
            // stays still under the pointer while the box changes in it.
            const dragged = this.drag?.pane === pane ? this.drag : null;
            const frame = dragged ? dragged.frame : this.frame(pane, shown);
            const anchor = centreOf(dragged ? dragged.box : shown);
            const { camera } = pane;
            const halfWidth = rect.width * frame.metresPerPixel / 2;
            const halfHeight = rect.height * frame.metresPerPixel / 2;
            // Along the axis looked along, which a turn in the view leaves alone.
            const depth = shown[along(FACING[pane.view].look)] / 2;
            const distance = depth + 1;
            camera.left = -halfWidth; camera.right = halfWidth;
            camera.top = halfHeight; camera.bottom = -halfHeight;
            // A slab a little deeper than the box: what is in front or behind is clipped away.
            camera.near = distance - depth * (1 + MARGIN) - 0.05;
            camera.far = distance + depth * (1 + MARGIN) + 0.05;
            camera.position.copy(anchor).addScaledVector(frame.look, -distance);
            camera.up.copy(frame.up);
            camera.lookAt(anchor.x, anchor.y, anchor.z);
            camera.updateProjectionMatrix();
            const left = rect.left - canvas.left;
            const bottom = canvas.bottom - rect.bottom;
            renderer.setViewport(left, bottom, rect.width, rect.height);
            renderer.setScissor(left, bottom, rect.width, rect.height);
            renderer.render(scene, camera);
            const grip = dragged && typeof dragged.grip === 'number' ? dragged.grip : -1;
            this.drawHandles(pane, this.face(pane, shown, frame, anchor), grip);
        }
        renderer.setScissorTest(false);
        renderer.setViewport(0, 0, canvas.width, canvas.height);
    }

    private drawHandles({ overlay: ctx }: Pane, face: Obb, active: number): void {
        const overlay = ctx.canvas;
        const ratio = window.devicePixelRatio || 1;
        const width = Math.round(overlay.clientWidth * ratio), height = Math.round(overlay.clientHeight * ratio);
        if (overlay.width !== width || overlay.height !== height) {
            overlay.width = width;
            overlay.height = height;
        }
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        ctx.clearRect(0, 0, overlay.clientWidth, overlay.clientHeight);
        if (this.host.mayEdit()) drawObbHandles(ctx, face, active, preferences.handle_size, ROTATION_LIFT, true);
    }

    /** Where a pointer is in a view's panel, in its pixels. */
    private pixel(panelAt: DOMRect, event: PointerEvent): Point {
        return { x: event.clientX - panelAt.left, y: event.clientY - panelAt.top };
    }

    /** The handle under the pointer, or null; and whether it is inside the face. Neither, where the box may only be looked at. */
    private target(face: Obb, at: Point): { handle: number | null; inside: boolean } {
        if (!this.host.mayEdit()) return { handle: null, inside: false };
        const reach = Math.max(12, preferences.handle_size + 2);
        const handle = obbHandleAt(face, at, reach, ROTATION_LIFT, true);
        const rad = face.rotation * Math.PI / 180;
        const dx = at.x - (face.x + face.width / 2), dy = at.y - (face.y + face.height / 2);
        const inside = Math.abs(dx * Math.cos(rad) + dy * Math.sin(rad)) <= face.width / 2
            && Math.abs(-dx * Math.sin(rad) + dy * Math.cos(rad)) <= face.height / 2;
        return { handle, inside };
    }

    private press(pane: Pane, event: PointerEvent): void {
        const box = this.host.selected();
        if (!box || event.button !== 0) return;
        event.preventDefault();
        const frame = this.frame(pane, box);
        const face = this.face(pane, box, frame, centreOf(box));
        const panelAt = pane.panel.getBoundingClientRect();
        const start = this.pixel(panelAt, event);
        const { handle, inside } = this.target(face, start);
        const grip = handle ?? (inside ? 'move' : 'click');
        this.drag = { pane, pointer: event.pointerId, grip, box, face, frame, panelAt, start, pressed: true };
        pane.panel.setPointerCapture(event.pointerId);
    }

    private move(pane: Pane, event: PointerEvent): void {
        const drag = this.drag;
        const at = this.pixel(drag?.panelAt ?? pane.panel.getBoundingClientRect(), event);
        if (!drag) {
            const box = this.host.selected();
            if (!box) return;
            const frame = this.frame(pane, box);
            const { handle, inside } = this.target(this.face(pane, box, frame, centreOf(box)), at);
            pane.panel.style.cursor = handle !== null ? obbCursor(handle) : inside ? 'move' : 'pointer';
            return;
        }
        if (drag.grip === 'click') return;
        if (drag.pressed) {
            if (Math.hypot(at.x - drag.start.x, at.y - drag.start.y) < CLICK_PIXELS) return;
            if (!this.host.begin()) {
                this.drop();
                return;
            }
            drag.pressed = false;
        }
        this.host.edit(this.dragged(drag, drag.grip, at));
    }

    /** The box as a drag to `at` leaves it. */
    private dragged(drag: Drag, grip: number | 'move', at: Point): Box3D {
        const { box, face, frame } = drag;
        const metres = frame.metresPerPixel;
        if (grip === ROTATION_HANDLE) {
            // About the axis pointing out of the screen: clockwise on screen is a negative turn about it.
            const degrees = obbRotationTowards(face, at) - face.rotation;
            const turned = orientation(box).premultiply(
                new Quaternion().setFromAxisAngle(frame.look.clone().multiplyScalar(-1), -degrees * Math.PI / 180),
            );
            const euler = new Euler().setFromQuaternion(turned, 'YXZ');
            return { ...box, yaw: euler.y, pitch: euler.x, roll: euler.z };
        }
        const moved = grip === 'move'
            ? { ...face, x: face.x + at.x - drag.start.x, y: face.y + at.y - drag.start.y }
            : resizeObb(face, grip, at, MIN_SIDE / metres);
        // How far the face's centre went, back in the scene: along the view's axes from where the box was.
        const centre = centreOf(box)
            .addScaledVector(frame.right, (moved.x - face.x + (moved.width - face.width) / 2) * metres)
            .addScaledVector(frame.up, (face.y - moved.y + (face.height - moved.height) / 2) * metres);
        const resized = withField(withField(box, frame.horizontal, moved.width * metres), frame.vertical, moved.height * metres);
        return { ...resized, cx: centre.x, cy: centre.y, cz: centre.z };
    }

    private release(clicked: boolean): void {
        const { drag } = this;
        this.drop();
        if (!drag) return;
        if (!drag.pressed) this.host.end();
        // Pressed and let go in place: look at the box this way in the main view.
        else if (clicked) this.host.look(drag.frame.look, drag.frame.up);
    }

    /** End the drag under way as if the button were let go: what it did so far is the edit. */
    finish(): void {
        this.release(false);
    }

    /** Forget the drag under way: the box it had is no longer there. */
    drop(): void {
        if (!this.drag) return;
        const { pane: { panel }, pointer, pressed } = this.drag;
        this.drag = null;
        // The view was held still under the pointer: now the box is in its middle again.
        if (!pressed) this.host.redraw();
        if (panel.hasPointerCapture(pointer)) panel.releasePointerCapture(pointer);
    }
}
