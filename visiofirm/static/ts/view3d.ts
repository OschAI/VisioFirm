/**
 * The 3D view: a point cloud lifted from a monocular depth map, with the
 * image's 3D boxes drawn in it.
 *
 * Depth comes back in metres, so the scene is metric and a box's numbers mean
 * something: a car really is about 4.5 m long. The camera sits at the origin
 * looking down +z, which is the frame the server stores boxes in, so nothing
 * here converts coordinates.
 *
 * three.js is vendored under static/js/jslib rather than loaded from a CDN —
 * `pip install visiofirm` has to work offline.
 */

import {
    AxesHelper,
    BoxGeometry,
    BufferAttribute,
    BufferGeometry,
    Color,
    EdgesGeometry,
    Euler,
    GridHelper,
    LineBasicMaterial,
    LineDashedMaterial,
    Mesh,
    MeshBasicMaterial,
    DoubleSide,
    LineSegments,
    MOUSE,
    Object3D,
    PerspectiveCamera,
    Plane,
    Points,
    PointsMaterial,
    Raycaster,
    Scene,
    Vector3,
    WebGLRenderer,
} from './jslib/three/three.module.js';
import { getResolvedClassStyle } from './annotationStyles.js';
import { OrbitControls } from './jslib/three/OrbitControls.js';

import type { Annotation, Box3D, Camera } from './types.js';
import { fieldOf, withField } from './camera3d.js';

/** How close the ray must pass to a point to count as hitting it, in metres. */
const PICK_THRESHOLDS = [0.05, 0.2, 0.6, 1.5] as const;

/** What a freshly placed box measures, before the annotator adjusts it. */
const DEFAULT_EXTENT = { length: 4.0, width: 1.8, height: 1.5 };

/**
 * A box is drawn in its class's colour, the same one the class list and the
 * photograph use, so a car is the same colour in every view. What a colour
 * cannot say is carried by the line instead: predictions are dashed, as on
 * the photograph, and the selected box gets a white outline just outside it.
 */
const SELECTED_OUTLINE = 0xffffff;
/** How much larger the selection outline is than the box, as a fraction. */
const OUTLINE_GROWTH = 0.04;

export interface CloudData {
    points: Float32Array;
    colours: Uint8Array;
    camera: Pick<Camera, 'fx' | 'fy' | 'cx' | 'cy'>;
    count: number;
}

/**
 * Decode the server's packed cloud: a 32-byte header, then `count` XYZ
 * triples as float32, then `count` RGB triples as bytes.
 */
export function decodeCloud(buffer: ArrayBuffer): CloudData {
    const header = new DataView(buffer, 0, 32);
    const magic = String.fromCharCode(
        header.getUint8(0), header.getUint8(1), header.getUint8(2), header.getUint8(3),
    );
    if (magic !== 'VFPC') throw new Error(`Not a point cloud payload: ${magic}`);
    const version = header.getUint32(4, true);
    if (version !== 1) throw new Error(`Unsupported point cloud version ${version}`);

    const count = header.getUint32(8, true);
    const positionBytes = count * 3 * 4;
    return {
        count,
        points: new Float32Array(buffer, 32, count * 3),
        colours: new Uint8Array(buffer, 32 + positionBytes, count * 3),
        camera: {
            fx: header.getFloat32(12, true),
            fy: header.getFloat32(16, true),
            cx: header.getFloat32(20, true),
            cy: header.getFloat32(24, true),
        },
    };
}

/** Colours arrive as bytes; three.js wants 0..1 floats. */
function toFloatColours(bytes: Uint8Array): Float32Array {
    const floats = new Float32Array(bytes.length);
    for (let i = 0; i < bytes.length; i++) floats[i] = bytes[i] / 255;
    return floats;
}

function boxWireframe(box: Box3D, colour: string | number, dashed = false, grow = 0): LineSegments {
    const scale = 1 + grow;
    const geometry = new EdgesGeometry(
        new BoxGeometry(box.width * scale, box.height * scale, box.length * scale),
    );
    // A dash's length is in metres; a tenth of the box's smallest side keeps
    // a few dashes on every edge however large or small the box is.
    const dash = Math.max(0.03, Math.min(box.width, box.height, box.length) / 10);
    const material = dashed
        ? new LineDashedMaterial({ color: colour, dashSize: dash, gapSize: dash * 0.7 })
        : new LineBasicMaterial({ color: colour });
    const mesh = new LineSegments(geometry, material);
    if (dashed) mesh.computeLineDistances();
    mesh.position.set(box.cx, box.cy, box.cz);
    // 'YXZ' is Ry(yaw) Rx(pitch) Rz(roll), the order the server stores.
    mesh.quaternion.setFromEuler(new Euler(box.pitch ?? 0, box.yaw, box.roll ?? 0, 'YXZ'));
    return mesh;
}

/**
 * The box's faces, tinted in its class colour.
 *
 * Seen from either side, and not written to the depth buffer: the cloud
 * behind it stays visible through it, and two boxes overlapping do not cut
 * holes in each other. It is also a hit target, so a click anywhere inside a
 * box selects it rather than only a click on a one-pixel edge.
 */
function boxFill(box: Box3D, colour: string, opacity: number): Mesh {
    const mesh = new Mesh(
        new BoxGeometry(box.width, box.height, box.length),
        new MeshBasicMaterial({
            color: colour, transparent: true, opacity: Math.min(1, opacity * 1.5),
            depthWrite: false, side: DoubleSide,
        }),
    );
    mesh.position.set(box.cx, box.cy, box.cz);
    mesh.quaternion.setFromEuler(new Euler(box.pitch ?? 0, box.yaw, box.roll ?? 0, 'YXZ'));
    return mesh;
}

export interface View3DOptions {
    /** Called whenever a box is added, moved, resized or removed. */
    onChange: (boxes: Annotation[]) => void;
    /** Called when the selection changes, so a panel can follow it. */
    onSelect: (index: number, box: Box3D | null, label: string) => void;
    /** The class a newly placed box is labelled with. */
    currentLabel: () => string | null;
}

/**
 * An interactive point cloud with editable 3D boxes.
 *
 * Boxes are placed by clicking the cloud and adjusted through numeric
 * controls rather than a drag gizmo: depth from a single view is uncertain
 * enough that typing 4.5 m is both faster and more honest than dragging a
 * handle through a cloud that may be a metre out.
 */
export class View3D {
    private readonly scene = new Scene();
    private readonly camera: PerspectiveCamera;
    private readonly renderer: WebGLRenderer;
    private readonly controls: OrbitControls;
    private readonly raycaster = new Raycaster();
    private readonly boxLayer = new Object3D();

    private cloud: Points | null = null;
    private boxes: Annotation[] = [];
    private selected = -1;
    private dragging: { offset: Vector3; depth: Vector3 } | null = null;
    private readonly dragPlane = new Plane();
    private running = false;
    private readonly resize: () => void;

    constructor(
        private readonly container: HTMLElement,
        private readonly options: View3DOptions,
    ) {
        const { clientWidth: width, clientHeight: height } = container;
        this.camera = new PerspectiveCamera(60, Math.max(1, width) / Math.max(1, height), 0.05, 500);
        // The scene is in the camera frame the server stores boxes in, which is
        // OpenCV's: +y points DOWN. three.js assumes +y is up, so without this
        // the whole cloud rendered upside down -- and OrbitControls orbited
        // about the wrong pole with it.
        this.camera.up.set(0, -1, 0);
        this.camera.position.set(0, -1.5, -2.5);

        this.renderer = new WebGLRenderer({ antialias: true });
        this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
        this.renderer.setSize(Math.max(1, width), Math.max(1, height));
        this.renderer.setClearColor(0x11131a, 1);
        container.append(this.renderer.domElement);

        this.scene.background = new Color(0x11131a);
        // +y is down in the camera frame, so the grid is pushed below the
        // scene rather than above it, and the controls orbit the cloud.
        const grid = new GridHelper(40, 40, 0x2a2f3a, 0x1b1f28);
        grid.position.set(0, 3, 10);
        this.scene.add(grid, new AxesHelper(0.5), this.boxLayer);

        this.controls = new OrbitControls(this.camera, this.renderer.domElement);
        this.controls.enableDamping = true;
        // The left button is the annotator's, for the boxes. Unmapping it
        // here rather than toggling `enabled` from a pointer handler is what
        // makes that reliable: OrbitControls listens on the same element and
        // its listener runs first, so by the time a pointer handler could
        // disable it, it has already taken the drag. The wheel and middle
        // button zoom; the right button does nothing.
        this.controls.mouseButtons = {
            LEFT: null, MIDDLE: MOUSE.DOLLY, RIGHT: null,
        };
        this.controls.target.set(0, 0, 6);
        this.controls.update();

        this.raycaster.params.Points.threshold = 0.05;
        this.renderer.domElement.addEventListener('pointerdown', this.onPointerDown);
        this.renderer.domElement.addEventListener('pointermove', this.onPointerMove);
        this.renderer.domElement.addEventListener('pointerup', this.onPointerUp);
        this.renderer.domElement.addEventListener('pointercancel', this.onPointerUp);

        // Ctrl lends the left button back to the camera, for as long as it
        // is held.
        window.addEventListener('keydown', this.onModifier);
        window.addEventListener('keyup', this.onModifier);
        window.addEventListener('blur', this.onBlur);

        this.resize = () => this.fit();
        window.addEventListener('resize', this.resize);
    }

    /** Replace the rendered cloud and frame the camera on it. */
    setCloud(data: CloudData): void {
        this.disposeCloud();
        const geometry = new BufferGeometry();
        geometry.setAttribute('position', new BufferAttribute(data.points, 3));
        geometry.setAttribute('color', new BufferAttribute(toFloatColours(data.colours), 3));
        // Without this the cloud is culled the moment the camera turns.
        geometry.computeBoundingSphere();

        this.cloud = new Points(geometry, new PointsMaterial({
            size: 0.012, vertexColors: true, sizeAttenuation: true,
        }));
        this.scene.add(this.cloud);

        const centre = this.centroid(data);
        this.controls.target.copy(centre);
        this.camera.position.set(centre.x, centre.y - 1.2, centre.z - Math.max(2, centre.z));
        this.controls.update();
        this.fit();
    }

    private centroid(data: CloudData): Vector3 {
        if (data.count === 0) return new Vector3(0, 0, 5);
        // Every 64th point: a centroid does not need the whole cloud, and
        // this runs on the main thread while the view is being opened.
        let x = 0, y = 0, z = 0, taken = 0;
        for (let i = 0; i < data.count; i += 64) {
            x += data.points[i * 3];
            y += data.points[i * 3 + 1];
            z += data.points[i * 3 + 2];
            taken++;
        }
        return new Vector3(x / taken, y / taken, z / taken);
    }

    setBoxes(annotations: Annotation[]): void {
        this.boxes = annotations.filter(a => a.type === 'box3d' && a.box3d);
        // The selection is an index into the list that just changed. Hiding a
        // class shortens it, and a stale index then read as undefined the next
        // time the panel edited "the selected box".
        if (this.selected >= this.boxes.length) {
            this.select(-1);
            return;
        }
        this.redrawBoxes();
    }

    /** Every 3D annotation currently in the view. */
    getBoxes(): Annotation[] {
        return this.boxes;
    }

    select(index: number): void {
        this.selected = index >= 0 && index < this.boxes.length ? index : -1;
        this.redrawBoxes();
        const chosen = this.selected >= 0 ? this.boxes[this.selected] : null;
        this.options.onSelect(this.selected, chosen?.box3d ?? null, chosen?.label ?? '');
    }

    /** Apply a change to the selected box: from the panel, a button or a drag. */
    update(edit: (box: Box3D) => Box3D): void {
        const current = this.selected >= 0 ? this.boxes[this.selected] : undefined;
        if (!current?.box3d) return;
        // Edited, it is no longer the model's proposal but the annotator's.
        const { confidence: _dropped, ...owned } = current;
        this.boxes[this.selected] = {
            ...owned,
            isPreannotation: false,
            box3d: edit(current.box3d),
        };
        this.redrawBoxes();
        // The panel shows the box's numbers; a button or a drag changed them.
        this.options.onSelect(this.selected, this.boxes[this.selected].box3d ?? null, current.label);
        this.options.onChange(this.boxes);
    }

    removeSelected(): void {
        if (this.selected < 0) return;
        this.boxes.splice(this.selected, 1);
        this.selected = -1;
        this.redrawBoxes();
        this.options.onSelect(-1, null, '');
        this.options.onChange(this.boxes);
    }

    /** Aim the raycaster at a pointer event. */
    private aim(event: PointerEvent): void {
        const bounds = this.renderer.domElement.getBoundingClientRect();
        this.raycaster.setFromCamera({
            x: ((event.clientX - bounds.left) / bounds.width) * 2 - 1,
            y: -((event.clientY - bounds.top) / bounds.height) * 2 + 1,
        }, this.camera);
    }

    /**
     * The pointer, on a plane facing the camera through `through`.
     *
     * Dragging a box this way keeps it at the distance it was already at and
     * slides it across the view, which is what the hand expects: the box
     * follows the cursor rather than diving away from it.
     */
    private onViewPlane(through: Vector3): Vector3 | null {
        const normal = this.camera.getWorldDirection(new Vector3());
        this.dragPlane.setFromNormalAndCoplanarPoint(normal, through);
        return this.raycaster.ray.intersectPlane(this.dragPlane, new Vector3());
    }

    /**
     * The mouse belongs to the boxes; Ctrl gives it to the camera.
     *
     * The other way round -- orbit on a plain drag, boxes behind a modifier --
     * is what this was, and it meant the thing the view exists for was the
     * awkward one. Ctrl is held for as long as the drag lasts, so the two
     * never fight over the same gesture.
     */
    private readonly onModifier = (event: KeyboardEvent): void => {
        const held = event.ctrlKey || event.metaKey;
        // OrbitControls swaps rotate and pan whenever a modifier is down, and
        // Ctrl always is here: so PAN gives Ctrl+drag an orbit, ROTATE gives
        // Ctrl+Shift+drag a pan.
        this.controls.mouseButtons.LEFT = held ? (event.shiftKey ? MOUSE.ROTATE : MOUSE.PAN) : null;
    };

    /** Releasing Ctrl outside the window would otherwise leave it stuck on. */
    private readonly onBlur = (): void => {
        this.controls.mouseButtons.LEFT = null;
    };

    private readonly onPointerDown = (event: PointerEvent): void => {
        // Ctrl means the camera, and OrbitControls has already taken it.
        if (event.button !== 0 || event.ctrlKey || event.metaKey) return;
        this.aim(event);

        // Shift means "place a box here", even on top of an existing one --
        // now that a box's inside is a hit target it would otherwise always win.
        const onBox = event.shiftKey ? []
            : this.raycaster.intersectObjects(this.boxLayer.children, false);
        if (onBox.length > 0) {
            this.select(Number(onBox[0].object.userData.index));
            const box = this.boxes[this.selected].box3d as Box3D;
            const centre = new Vector3(box.cx, box.cy, box.cz);
            const grabbed = this.onViewPlane(centre);
            // Remember where in the box it was grabbed, so it does not jump
            // its own centre onto the cursor on the first pixel of movement.
            this.dragging = grabbed
                ? { offset: centre.clone().sub(grabbed), depth: centre.clone() }
                : null;
            this.renderer.domElement.setPointerCapture(event.pointerId);
            return;
        }

        this.dragging = null;
        const hit = this.pickCloud();
        if (!hit) return;
        // Creating is deliberate, so it keeps a modifier of its own; a plain
        // click on the cloud only clears the selection.
        if (event.shiftKey) this.place(hit);
        else this.select(-1);
    };

    /**
     * Where the pointer meets the cloud, widening the net until it catches.
     *
     * A point cloud is mostly empty space, and the gaps grow with distance:
     * at a fixed 5 cm the ray sailed between the points of anything more than
     * a few metres away and the click did nothing at all. Starting tight
     * keeps the pick accurate where the cloud is dense, and the wider passes
     * only matter where there was nothing better to hit.
     */
    private pickCloud(): Vector3 | null {
        if (!this.cloud) return null;
        for (const threshold of PICK_THRESHOLDS) {
            this.raycaster.params.Points.threshold = threshold;
            const hit = this.raycaster.intersectObject(this.cloud, false);
            if (hit.length > 0) {
                this.raycaster.params.Points.threshold = PICK_THRESHOLDS[0];
                return hit[0].point;
            }
        }
        this.raycaster.params.Points.threshold = PICK_THRESHOLDS[0];
        return null;
    }

    private readonly onPointerMove = (event: PointerEvent): void => {
        if (!this.dragging || this.selected < 0) return;
        this.aim(event);
        const at = this.onViewPlane(this.dragging.depth);
        if (!at) return;
        const moved = at.add(this.dragging.offset);
        this.update(box => ({ ...box, cx: moved.x, cy: moved.y, cz: Math.max(0.05, moved.z) }));
    };

    private readonly onPointerUp = (event: PointerEvent): void => {
        if (!this.dragging) return;
        this.renderer.domElement.releasePointerCapture(event.pointerId);
        this.dragging = null;
    };

    /** Turn the selected box about one of its axes, in degrees. */
    rotateSelected(axis: 'yaw' | 'pitch' | 'roll', degrees: number): void {
        const current = this.selected >= 0 ? this.boxes[this.selected]?.box3d : undefined;
        if (!current) return;
        this.update(box => withField(box, axis, fieldOf(box, axis) + (degrees * Math.PI) / 180));
    }

    /** Put a new box where the annotator shift-clicked the cloud. */
    private place(at: Vector3): void {
        const label = this.options.currentLabel();
        if (!label) return;
        this.boxes = [...this.boxes, {
            label,
            type: 'box3d',
            rotation: 0,
            isPreannotation: false,
            box3d: { cx: at.x, cy: at.y, cz: at.z, yaw: 0, pitch: 0, roll: 0, ...DEFAULT_EXTENT },
        }];
        // Reported before it is selected: selecting a different box is what
        // saves, and placing one is a finished piece of drawing.
        this.options.onChange(this.boxes);
        this.select(this.boxes.length - 1);
    }

    private redrawBoxes(): void {
        for (const child of [...this.boxLayer.children]) {
            (child as LineSegments).geometry.dispose();
            (child as LineSegments).material.dispose();
        }
        this.boxLayer.clear();
        this.boxes.forEach((annotation, index) => {
            const box = annotation.box3d as Box3D;
            const style = getResolvedClassStyle(annotation.label);
            if (style.renderMode !== 'outline') {
                // Predictions at half strength, as on the photograph.
                const opacity = style.fillOpacity * (annotation.isPreannotation ? 0.5 : 1);
                const fill = boxFill(box, style.fillColor, opacity);
                fill.userData.index = index;
                this.boxLayer.add(fill);
            }
            const mesh = boxWireframe(box, style.strokeColor, annotation.isPreannotation);
            mesh.userData.index = index;
            this.boxLayer.add(mesh);
            if (index === this.selected) {
                const outline = boxWireframe(box, SELECTED_OUTLINE, false, OUTLINE_GROWTH);
                outline.userData.index = index;
                this.boxLayer.add(outline);
            }
        });
    }

    fit(): void {
        const width = Math.max(1, this.container.clientWidth);
        const height = Math.max(1, this.container.clientHeight);
        this.camera.aspect = width / height;
        this.camera.updateProjectionMatrix();
        this.renderer.setSize(width, height);
    }

    start(): void {
        if (this.running) return;
        this.running = true;
        const frame = () => {
            if (!this.running) return;
            this.controls.update();
            this.renderer.render(this.scene, this.camera);
            requestAnimationFrame(frame);
        };
        requestAnimationFrame(frame);
    }

    stop(): void {
        this.running = false;
    }

    dispose(): void {
        this.stop();
        window.removeEventListener('resize', this.resize);
        window.removeEventListener('keydown', this.onModifier);
        window.removeEventListener('keyup', this.onModifier);
        window.removeEventListener('blur', this.onBlur);
        this.renderer.domElement.removeEventListener('pointerdown', this.onPointerDown);
        this.renderer.domElement.removeEventListener('pointermove', this.onPointerMove);
        this.renderer.domElement.removeEventListener('pointerup', this.onPointerUp);
        this.renderer.domElement.removeEventListener('pointercancel', this.onPointerUp);
        this.disposeCloud();
        this.controls.dispose();
        this.renderer.dispose();
        this.renderer.domElement.remove();
    }

    private disposeCloud(): void {
        if (!this.cloud) return;
        this.scene.remove(this.cloud);
        this.cloud.geometry.dispose();
        this.cloud.material.dispose();
        this.cloud = null;
    }
}
