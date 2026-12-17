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
import { Euler, OrthographicCamera, Quaternion, Vector3 } from './jslib/three/three.module.js';
import { withField } from './camera3d.js';
import { ROTATION_HANDLE, ROTATION_LIFT, drawObbHandles, obbCursor, obbHandleAt, obbRotationTowards, resizeObb, } from './obbHandles.js';
import { preferences } from './preferences.js';
/**
 * Which way each view looks and which way is up on screen, in the box's own
 * axes: x is its width, y its height (pointing down, as in the frame the
 * boxes are levelled in) and z its length.
 */
const FACING = {
    top: { look: new Vector3(0, 1, 0), up: new Vector3(0, 0, 1) },
    side: { look: new Vector3(-1, 0, 0), up: new Vector3(0, -1, 0) },
    front: { look: new Vector3(0, 0, -1), up: new Vector3(0, -1, 0) },
};
const EXTENT = ['width', 'height', 'length'];
/** How much room a view leaves round the box, as a share of it. */
const MARGIN = 0.6;
/** A press that moves less than this many pixels is a click, not a drag. */
const CLICK_PIXELS = 4;
const MIN_SIDE = 0.01;
/** The box's extent along one of its own axes, and which one it is. */
function along(local) {
    const index = [Math.abs(local.x), Math.abs(local.y), Math.abs(local.z)].indexOf(1);
    return EXTENT[index];
}
/** A box's turn, as three.js holds it. */
export function orientation(box) {
    // 'YXZ' is Ry(yaw) Rx(pitch) Rz(roll), the order the server stores.
    return new Quaternion().setFromEuler(new Euler(box.pitch ?? 0, box.yaw, box.roll ?? 0, 'YXZ'));
}
function centreOf(box) {
    return new Vector3(box.cx, box.cy, box.cz);
}
export class BoxViews {
    panels;
    host;
    cameras = new Map();
    overlays = new Map();
    zoom = new Map();
    drag = null;
    constructor(panels, host) {
        this.panels = panels;
        this.host = host;
        for (const view of Object.keys(panels)) {
            this.cameras.set(view, new OrthographicCamera());
            this.zoom.set(view, 1);
            const panel = panels[view];
            // The handles are drawn over the view, under its name.
            const overlay = document.createElement('canvas');
            overlay.className = 'box-view-handles';
            panel.prepend(overlay);
            this.overlays.set(view, overlay);
            panel.addEventListener('pointerdown', (event) => this.press(view, event));
            panel.addEventListener('pointermove', (event) => this.move(view, event));
            panel.addEventListener('pointerup', (event) => this.release(event));
            panel.addEventListener('pointercancel', (event) => this.release(event));
            panel.addEventListener('wheel', (event) => {
                event.preventDefault();
                this.zoom.set(view, Math.min(8, Math.max(0.25, this.zoom.get(view) * Math.exp(-event.deltaY / 400))));
                this.host.redraw();
            }, { passive: false });
        }
    }
    frame(view, box) {
        const panel = this.panels[view];
        const turn = orientation(box);
        const { look, up } = FACING[view];
        const right = new Vector3().crossVectors(look, up);
        const horizontal = along(right);
        const vertical = along(up);
        const fit = Math.max(box[horizontal] / Math.max(1, panel.clientWidth), box[vertical] / Math.max(1, panel.clientHeight));
        return {
            right: right.clone().applyQuaternion(turn),
            up: up.clone().applyQuaternion(turn),
            look: look.clone().applyQuaternion(turn),
            localRight: right,
            horizontal, vertical,
            metresPerPixel: fit * (1 + MARGIN) / this.zoom.get(view),
        };
    }
    /**
     * The face of `box` a view shows, in the view's pixels: centred on
     * `anchor`, with the turn the box has made in the view since `frame`.
     */
    face(view, box, frame, anchor) {
        const panel = this.panels[view];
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
    render(renderer, scene) {
        const shown = this.host.selected();
        for (const panel of Object.values(this.panels))
            panel.hidden = shown === null;
        if (!shown)
            return;
        const canvas = renderer.domElement.getBoundingClientRect();
        renderer.setScissorTest(true);
        for (const view of Object.keys(this.panels)) {
            const rect = this.panels[view].getBoundingClientRect();
            if (rect.width < 2 || rect.height < 2)
                continue;
            // While dragging, the drag's frame and the box as it was: the view
            // stays still under the pointer while the box changes in it.
            const dragged = this.drag?.view === view ? this.drag : null;
            const frame = dragged ? dragged.frame : this.frame(view, shown);
            const anchor = centreOf(dragged ? dragged.box : shown);
            const camera = this.cameras.get(view);
            const halfWidth = rect.width * frame.metresPerPixel / 2;
            const halfHeight = rect.height * frame.metresPerPixel / 2;
            // Along the axis looked along, which a turn in the view leaves alone.
            const depth = shown[along(FACING[view].look)] / 2;
            const distance = depth + 1;
            camera.left = -halfWidth;
            camera.right = halfWidth;
            camera.top = halfHeight;
            camera.bottom = -halfHeight;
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
            this.drawHandles(view, this.face(view, shown, frame, anchor), grip);
        }
        renderer.setScissorTest(false);
        renderer.setViewport(0, 0, canvas.width, canvas.height);
    }
    drawHandles(view, face, active) {
        const overlay = this.overlays.get(view);
        const ratio = window.devicePixelRatio || 1;
        const width = Math.round(overlay.clientWidth * ratio), height = Math.round(overlay.clientHeight * ratio);
        if (overlay.width !== width || overlay.height !== height) {
            overlay.width = width;
            overlay.height = height;
        }
        const ctx = overlay.getContext('2d');
        ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        ctx.clearRect(0, 0, overlay.clientWidth, overlay.clientHeight);
        drawObbHandles(ctx, face, active, preferences.handle_size, ROTATION_LIFT, true);
    }
    /** Where a pointer is in a view's panel, in its pixels. */
    pixel(view, event) {
        const rect = this.panels[view].getBoundingClientRect();
        return { x: event.clientX - rect.left, y: event.clientY - rect.top };
    }
    /** The handle under the pointer, or null; and whether it is inside the face. */
    target(view, face, at) {
        const reach = Math.max(12, preferences.handle_size + 2);
        const handle = obbHandleAt(face, at, reach, ROTATION_LIFT, true);
        const rad = face.rotation * Math.PI / 180;
        const dx = at.x - (face.x + face.width / 2), dy = at.y - (face.y + face.height / 2);
        const inside = Math.abs(dx * Math.cos(rad) + dy * Math.sin(rad)) <= face.width / 2
            && Math.abs(-dx * Math.sin(rad) + dy * Math.cos(rad)) <= face.height / 2;
        return { handle, inside };
    }
    press(view, event) {
        const box = this.host.selected();
        if (!box || event.button !== 0)
            return;
        event.preventDefault();
        const frame = this.frame(view, box);
        const face = this.face(view, box, frame, centreOf(box));
        const start = this.pixel(view, event);
        const { handle, inside } = this.target(view, face, start);
        const grip = handle ?? (inside ? 'move' : 'click');
        this.drag = { view, grip, box, face, frame, start, pressed: true };
        this.panels[view].setPointerCapture(event.pointerId);
    }
    move(view, event) {
        const at = this.pixel(view, event);
        const drag = this.drag;
        if (!drag) {
            const box = this.host.selected();
            if (!box)
                return;
            const frame = this.frame(view, box);
            const { handle, inside } = this.target(view, this.face(view, box, frame, centreOf(box)), at);
            this.panels[view].style.cursor = handle !== null ? obbCursor(handle) : inside ? 'move' : 'pointer';
            return;
        }
        if (drag.grip === 'click')
            return;
        if (drag.pressed) {
            if (Math.hypot(at.x - drag.start.x, at.y - drag.start.y) < CLICK_PIXELS)
                return;
            if (!this.host.begin()) {
                this.drag = null;
                return;
            }
            drag.pressed = false;
        }
        const next = this.dragged(drag, drag.grip, at);
        this.host.edit(() => next);
    }
    /** The box as a drag to `at` leaves it. */
    dragged(drag, grip, at) {
        const { box, face, frame } = drag;
        const panel = this.panels[drag.view];
        const metres = frame.metresPerPixel;
        if (grip === ROTATION_HANDLE) {
            // About the axis pointing out of the screen: clockwise on screen is a negative turn about it.
            const degrees = obbRotationTowards(face, at) - face.rotation;
            const turned = orientation(box).premultiply(new Quaternion().setFromAxisAngle(frame.look.clone().multiplyScalar(-1), -degrees * Math.PI / 180));
            const euler = new Euler().setFromQuaternion(turned, 'YXZ');
            return { ...box, yaw: euler.y, pitch: euler.x, roll: euler.z };
        }
        const moved = grip === 'move'
            ? { ...face, x: face.x + at.x - drag.start.x, y: face.y + at.y - drag.start.y }
            : resizeObb(face, grip, at, MIN_SIDE / metres);
        // The face's centre, back in the scene: along the view's axes from where the box was.
        const centre = centreOf(box)
            .addScaledVector(frame.right, (moved.x + moved.width / 2 - panel.clientWidth / 2) * metres)
            .addScaledVector(frame.up, (panel.clientHeight / 2 - moved.y - moved.height / 2) * metres);
        const resized = withField(withField(box, frame.horizontal, moved.width * metres), frame.vertical, moved.height * metres);
        return { ...resized, cx: centre.x, cy: centre.y, cz: centre.z };
    }
    release(event) {
        const drag = this.drag;
        if (!drag)
            return;
        this.panels[drag.view].releasePointerCapture(event.pointerId);
        this.drag = null;
        // Pressed and let go in place: look at the box this way in the main view.
        if (drag.pressed) {
            if (event.type === 'pointerup')
                this.host.look(drag.frame.look, drag.frame.up);
            return;
        }
        this.host.end();
    }
}
//# sourceMappingURL=boxViews.js.map