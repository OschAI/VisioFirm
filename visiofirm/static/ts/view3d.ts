/**
 * The 3D view: a point cloud lifted from a monocular depth map, or an
 * imported 3D scene, with its 3D boxes drawn in it.
 *
 * Depth comes back in metres, so the scene is metric and a box's numbers mean
 * something: a car really is about 4.5 m long. The camera sits at the origin
 * looking down +z, which is the frame the server stores boxes in, so nothing
 * here converts coordinates.
 *
 * A scene keeps its file's own coordinates too, whichever way up they are:
 * its points and boxes are drawn where the file says, and only the camera is
 * stood on the scene's up (`level`). Angles typed or turned by hand are read
 * on that level, so yaw always turns a box about the vertical. A photograph's
 * cloud is stood the same way on the floor it shows, its points and boxes
 * staying in the camera frame.
 *
 * The mouse is the camera's: drag to orbit, right-drag to pan, the wheel to
 * zoom. A click selects a box, or with a drawing tool makes one; boxes are
 * shaped in the top, side and front views, the panel and the keyboard.
 *
 * three.js is vendored under static/js/jslib rather than loaded from a CDN —
 * `pip install visiofirm` has to work offline.
 */

import {
    AxesHelper,
    CanvasTexture,
    DirectionalLight,
    HemisphereLight,
    MeshLambertMaterial,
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
    Matrix4,
    MOUSE,
    Object3D,
    PerspectiveCamera,
    Points,
    PointsMaterial,
    Quaternion,
    Raycaster,
    Scene,
    Sprite,
    SpriteMaterial,
    Vector3,
    WebGLRenderer,
} from './jslib/three/three.module.js';
import { getResolvedClassStyle } from './annotationStyles.js';
import { OrbitControls } from './jslib/three/OrbitControls.js';

import type { Annotation, Box3D, Camera } from './types.js';
import { BoxViews, orientation, type BoxViewName } from './boxViews.js';
import type { SceneLevel, ScenePayload, Vec3 } from './sceneData.js';

/** A press that moves further than this, in CSS pixels, is a drag of the camera and not a click. */
const CLICK_SLOP = 4;

/** A photograph's cloud is first seen from about this many times as far as its middle is from the lens. */
const CLOUD_FRAMING = 1.2;

/** How close the ray must pass to a point to count as hitting it, in metres. */
const PICK_THRESHOLDS = [0.05, 0.2, 0.6, 1.5] as const;

/**
 * A box is drawn in its class's colour, the same one the class list and the
 * photograph use, so a car is the same colour in every view. What a colour
 * cannot say is carried by the line instead: predictions are dashed, as on
 * the photograph, and the selected box gets a white outline just outside it.
 */
const SELECTED_OUTLINE = 0xffffff;
/** How much larger the selection outline is than the box, as a fraction. */
const OUTLINE_GROWTH = 0.04;

/** How a scene's points are coloured: as scanned, by height, or by return strength. */
export type ColourMode = 'rgb' | 'height' | 'intensity';

/** How far from a box the camera stands when looking at it from one side, in box sizes. */
const LOOK_DISTANCE = 2.5;

/** The corner showing which way the file's own X, Y and Z point, in CSS pixels across. */
const AXES_PIXELS = 84;

/** A box's turn, in radians, as the panel shows it. */
export interface BoxAngles {
    yaw: number;
    pitch: number;
    roll: number;
}

/** Where a scene's streamed points sit in its file, and how its view is levelled: `SceneInfo`'s. */
export interface SceneFrame {
    origin: Vec3;
    /** 3x3, row-major: levelled = rotation @ (file - origin), up being the levelled frame's -y. */
    rotation: number[];
}

/** An axis's letter, in its colour, drawn on a sprite so it always faces the camera. */
function axisLabel(text: string, colour: string, at: Vector3): Sprite {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 64;
    const context = canvas.getContext('2d');
    context.font = 'bold 44px sans-serif';
    context.fillStyle = colour;
    context.textAlign = 'center';
    context.textBaseline = 'middle';
    context.fillText(text, 32, 32);
    const sprite = new Sprite(new SpriteMaterial({ map: new CanvasTexture(canvas), depthTest: false }));
    sprite.position.copy(at);
    sprite.scale.setScalar(0.45);
    return sprite;
}

/** Blue for low through to red for high, as 256 RGB bytes: three.js's own HSL, looked up. */
const RAMP = (() => {
    const colour = new Color();
    const ramp = new Uint8Array(256 * 3);
    for (let i = 0; i < 256; i++) {
        colour.setHSL((1 - i / 255) * 0.7, 1, 0.5);
        ramp.set([colour.r * 255, colour.g * 255, colour.b * 255], i * 3);
    }
    return ramp;
})();

/** Something drawn from a scene, the levels of points it holds, and the colours it is drawn in. */
interface SceneLayer {
    object: Points | Mesh;
    levels: SceneLevel[];
    colours: Uint8Array;
}

export interface CloudData {
    points: Float32Array;
    colours: Uint8Array;
    camera: Pick<Camera, 'fx' | 'fy' | 'cx' | 'cy'>;
    count: number;
    /** 3x3, row-major: the turn that stands the view on the floor the photograph shows. */
    rotation: number[];
}

/** Bytes before a packed cloud's points. */
const CLOUD_HEADER = 64;

/**
 * Decode the server's packed cloud: a 64-byte header -- the camera, then the
 * turn that levels the view -- then `count` XYZ triples as float32, then
 * `count` RGB triples as bytes.
 */
export function decodeCloud(buffer: ArrayBuffer): CloudData {
    const header = new DataView(buffer, 0, CLOUD_HEADER);
    const magic = String.fromCharCode(
        header.getUint8(0), header.getUint8(1), header.getUint8(2), header.getUint8(3),
    );
    if (magic !== 'VFPC') throw new Error(`Not a point cloud payload: ${magic}`);
    const version = header.getUint32(4, true);
    if (version !== 2) throw new Error(`Unsupported point cloud version ${version}`);

    const count = header.getUint32(8, true);
    const positionBytes = count * 3 * 4;
    return {
        count,
        points: new Float32Array(buffer, CLOUD_HEADER, count * 3),
        colours: new Uint8Array(buffer, CLOUD_HEADER + positionBytes, count * 3),
        rotation: Array.from(new Float32Array(buffer, 28, 9)),
        camera: {
            fx: header.getFloat32(12, true),
            fy: header.getFloat32(16, true),
            cx: header.getFloat32(20, true),
            cy: header.getFloat32(24, true),
        },
    };
}

function boxWireframe(box: Box3D, colour: string | number, dashed = false, grow = 0): LineSegments {
    const scale = 1 + grow;
    const geometry = new EdgesGeometry(
        new BoxGeometry(box.width * scale, box.height * scale, box.length * scale),
    );
    // A dash's length is in metres; a tenth of the box's smallest side keeps
    // a few dashes on every edge however large or small the box is.
    const dash = Math.max(0.03, Math.min(box.width, box.height, box.length) / 10);
    // Drawn over the points rather than among them: a box's edges lie on its
    // object's surface, and a dense scan would otherwise hide all of them.
    const material = dashed
        ? new LineDashedMaterial({ color: colour, dashSize: dash, gapSize: dash * 0.7, depthTest: false })
        : new LineBasicMaterial({ color: colour, depthTest: false });
    const mesh = new LineSegments(geometry, material);
    mesh.renderOrder = 1;
    if (dashed) mesh.computeLineDistances();
    mesh.position.set(box.cx, box.cy, box.cz);
    mesh.quaternion.copy(orientation(box));
    return mesh;
}

/**
 * The box's faces, tinted in its class colour.
 *
 * Seen from either side, and not written to the depth buffer: the cloud
 * behind it stays visible through it, and two boxes overlapping do not cut
 * holes in each other. It is also the box's hit target, drawn or not, so a
 * click anywhere on a box selects it rather than only a click near an edge.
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
    mesh.quaternion.copy(orientation(box));
    return mesh;
}

export interface View3DOptions {
    /** Called whenever a box is added, moved, resized or removed. */
    onChange: (boxes: Annotation[]) => void;
    /** Called when the selection changes, and on every edit of the selected box, so a panel can follow it. */
    onSelect: (index: number, annotation: Annotation | null) => void;
    /** Called once before each edit, so it can be undone; false when the boxes may not be changed. */
    beforeEdit: () => boolean;
    /** Called when a drag in the box views that changed the box is let go: a finished edit. */
    afterEdit: () => void;
    /** The class a newly placed box is labelled with. */
    currentLabel: () => string | null;
    /**
     * What a click on the cloud makes with the tool in hand: a plain box, one
     * fitted to the object there, or nothing, the click then selecting.
     */
    adds: () => 'plain' | 'fitted' | null;
    /** The box a click at a point makes, fitted to the object there. Null for none. */
    newBox: (at: Vec3, fitted: boolean) => Promise<Box3D | null>;
    /** Panels to show the selected box from above, the side and the front in. */
    boxViews: Record<BoxViewName, HTMLElement>;
}

/**
 * An interactive point cloud with editable 3D boxes.
 *
 * Boxes are placed by clicking the cloud and adjusted in the box views and
 * through numeric controls rather than a drag gizmo in the cloud: depth from a
 * single view is uncertain enough that typing 4.5 m is both faster and more
 * honest than dragging a handle through a cloud that may be a metre out.
 */
/** Let go of the GPU buffers of a box's drawn parts. */
function disposeParts(drawn: Object3D): void {
    for (const part of drawn.children as Array<Mesh | LineSegments>) {
        part.geometry.dispose();
        part.material.dispose();
    }
}

export class View3D {
    private readonly scene = new Scene();
    private readonly camera: PerspectiveCamera;
    private readonly renderer: WebGLRenderer;
    private controls: OrbitControls;
    private readonly raycaster = new Raycaster();
    private readonly boxLayer = new Object3D();

    private readonly grid: GridHelper;
    private layers: SceneLayer[] = [];
    private readonly pointMaterial = new PointsMaterial({ size: 0.012, vertexColors: true, sizeAttenuation: true });
    private colourMode: ColourMode = 'rgb';
    /** The scene's height range along `down`, top then bottom, for colouring by height. */
    private heights: [number, number] = [0, 1];
    /** Down, in the frame the points are drawn in: towards the floor the cloud or scene stands on. */
    private readonly down = new Vector3(0, 1, 0);
    /** The turn from the frame the points are drawn in to the level one; null until something is shown. */
    private levelling: Quaternion | null = null;
    /** What a scene's points are offsets from, in its file's frame. */
    private readonly origin = new Vector3();
    /** What the camera is first framed on: the scene's middle, and how far across it is. */
    private focus = { centre: new Vector3(0, 0, 6), size: 8 };
    /** The file's own axes, drawn in a corner from the camera's direction. */
    private readonly axes = new Scene();
    private readonly axesCamera = new PerspectiveCamera(35, 1, 0.1, 20);
    /** Pick distances are scaled to the scene: a lorry park is not a desk. */
    private pickScale = 1;
    private readonly boxViews: BoxViews;
    /** Where the camera stood and looked when the cloud or scene was framed, for resetting it. */
    private home = { position: new Vector3(0, -1.5, -2.5), target: new Vector3(0, 0, 6) };
    private boxes: Annotation[] = [];
    private selected = -1;
    /** Each box's drawing, by box. */
    private drawn: Object3D[] = [];
    /** What the boxes looked like when they were drawn. */
    private looks = '';
    /** The boxes' faces, by box: what a click is tested against. */
    private targets: Mesh[] = [];
    /** Where a button went down, to tell a click from a drag of the camera. */
    private pressed: { x: number; y: number } | null = null;
    /** The box "Add a shape" carries under the pointer until a click puts it down; null when not adding. */
    private ghost: { box: Box3D; drawn: Object3D } | null = null;
    /** Where the pointer last was over the view, for the ghost to follow once a frame. */
    private hover: { clientX: number; clientY: number } | null = null;
    private running = false;
    /** Something shown changed since the last frame was drawn; the camera's own moves are told by its controls. */
    private dirty = true;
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
        this.grid = new GridHelper(40, 40, 0x2a2f3a, 0x1b1f28);
        this.grid.position.set(0, 3, 10);
        // Lights only shade a scene's meshes; points ignore them.
        const sun = new DirectionalLight(0xffffff, 1.2);
        sun.position.set(1, -3, -2);
        this.scene.add(this.grid, this.boxLayer, new HemisphereLight(0xffffff, 0x444444, 1.5), sun);
        this.axes.add(
            new AxesHelper(1),
            axisLabel('X', '#ff6b6b', new Vector3(1.35, 0, 0)),
            axisLabel('Y', '#6bff8a', new Vector3(0, 1.35, 0)),
            axisLabel('Z', '#6ba6ff', new Vector3(0, 0, 1.35)),
        );
        this.boxViews = new BoxViews(options.boxViews, {
            selected: () => (this.selected >= 0 ? this.boxes[this.selected]?.box3d ?? null : null),
            begin: () => this.options.beforeEdit(),
            edit: (edit) => this.reshape(edit),
            // The drag's end makes the edit the annotator's, reports it and saves it.
            end: () => {
                this.update((box) => box);
                this.options.afterEdit();
            },
            redraw: () => this.changed(),
            look: (look, up) => this.lookAlong(look, up),
        });

        this.controls = this.orbit(new Vector3(0, 0, 6));

        this.raycaster.params.Points.threshold = 0.05;
        this.renderer.domElement.addEventListener('pointerdown', this.onPointerDown);
        this.renderer.domElement.addEventListener('pointermove', this.onPointerMove);
        this.renderer.domElement.addEventListener('pointerleave', this.onPointerLeave);
        this.renderer.domElement.addEventListener('pointerup', this.onPointerUp);
        window.addEventListener('keydown', this.onKey);

        this.resize = () => this.fit();
        window.addEventListener('resize', this.resize);
    }

    /**
     * Controls orbiting `target` about the camera's up. OrbitControls reads
     * that up once, when it is made, so a scene levelled on another one gets
     * new controls.
     */
    private orbit(target: Vector3): OrbitControls {
        const controls = new OrbitControls(this.camera, this.renderer.domElement);
        controls.enableDamping = true;
        // Every drag is the camera's, whatever it starts on: a box under the
        // pointer is no reason for the view to stop turning.
        controls.mouseButtons = { LEFT: MOUSE.ROTATE, MIDDLE: MOUSE.DOLLY, RIGHT: MOUSE.PAN };
        controls.target.copy(target);
        controls.update();
        return controls;
    }

    /** Replace the rendered cloud, stand the view on its floor and frame the camera on it. */
    setCloud(data: CloudData): void {
        this.disposeLayers();
        this.origin.set(0, 0, 0);
        this.addLayer(this.pointsOf([{ count: data.count, positions: data.points, colours: data.colours, intensity: null }]));
        const centre = this.centroid(data);
        this.focus = { centre, size: CLOUD_FRAMING * Math.max(2, centre.length()) };
        this.level({ origin: [0, 0, 0], rotation: data.rotation });
        this.fit();
    }

    /**
     * Show a scene's preview level, in place of whatever was shown before,
     * and frame the camera on the whole scene. Its points are a fixed number
     * of pixels across, as other point-cloud tools draw them, since a scene
     * may be a desk or a street.
     */
    setScene(payload: ScenePayload, frame: SceneFrame): void {
        this.disposeLayers();
        this.origin.set(...frame.origin);
        const low = new Vector3(...payload.header.boundsMin);
        const high = new Vector3(...payload.header.boundsMax);
        const size = Math.max(0.1, high.clone().sub(low).length());
        this.focus = { centre: low.add(high).multiplyScalar(0.5), size };
        this.pickScale = size / 20;
        this.pointMaterial.sizeAttenuation = false;
        this.addLayer(this.pointsOf([payload.preview]));
        this.grid.scale.setScalar(Math.max(1, size) / 20);
        this.camera.near = size / 2000;
        this.camera.far = size * 20;
        this.camera.updateProjectionMatrix();
        this.level(frame);
        this.fit();
    }

    /**
     * Stand the view on a scene's up: the camera orbits about it and starts
     * in front of the scene and above it, the grid lies under it, and "by
     * height" runs along it. The points themselves do not move.
     */
    level(frame: SceneFrame): void {
        const r = frame.rotation;
        this.levelling = new Quaternion().setFromRotationMatrix(new Matrix4().set(
            r[0], r[1], r[2], 0, r[3], r[4], r[5], 0, r[6], r[7], r[8], 0, 0, 0, 0, 1,
        ));
        // The levelled frame's +y and +z, in the file's: down, and forward.
        this.down.set(r[3], r[4], r[5]);
        const up = this.down.clone().multiplyScalar(-1);
        const forward = new Vector3(r[6], r[7], r[8]);
        const preview = this.layers[0].levels[0];
        let top = Infinity, bottom = -Infinity;
        for (let i = 0; i < preview.count; i++) {
            const height = this.heightOf(preview.positions, i);
            top = Math.min(top, height);
            bottom = Math.max(bottom, height);
        }
        this.heights = [top, bottom];
        this.setColourMode(this.colourMode);
        this.changed();

        const { centre, size } = this.focus;
        // The grid is the floor: under the centre, as far down as the lowest point.
        const below = bottom - this.down.dot(centre.clone().sub(this.origin));
        this.grid.quaternion.setFromUnitVectors(new Vector3(0, 1, 0), up);
        this.grid.position.copy(centre).addScaledVector(this.down, below);
        this.camera.up.copy(up);
        const position = centre.clone().addScaledVector(up, size * 0.45).addScaledVector(forward, -size * 0.75);
        this.home = { position, target: centre.clone() };
        // Stood there with new controls: OrbitControls reads the camera's up once, when made.
        this.resetCamera();
    }

    /** How far down point `i` of `positions` is, along the scene's down. */
    private heightOf(positions: Float32Array, i: number): number {
        return this.down.x * positions[i * 3] + this.down.y * positions[i * 3 + 1] + this.down.z * positions[i * 3 + 2];
    }

    /** The camera's up, for checking which way the view was stood. */
    cameraUp(): Vec3 {
        return [this.camera.up.x, this.camera.up.y, this.camera.up.z];
    }

    /** A box's yaw, pitch and roll on the scene's level, yaw being about its up. */
    levelledAngles(box: Box3D): BoxAngles {
        if (!this.levelling) return { yaw: box.yaw, pitch: box.pitch ?? 0, roll: box.roll ?? 0 };
        const turn = new Euler().setFromQuaternion(orientation(box).premultiply(this.levelling), 'YXZ');
        return { yaw: turn.y, pitch: turn.x, roll: turn.z };
    }

    /** `box` turned to these angles on the scene's level, and stored back in its file's frame. */
    withLevelledAngles(box: Box3D, angles: BoxAngles): Box3D {
        if (!this.levelling) return { ...box, ...angles };
        const levelled = new Quaternion().setFromEuler(new Euler(angles.pitch, angles.yaw, angles.roll, 'YXZ'));
        const turn = new Euler().setFromQuaternion(levelled.premultiply(this.levelling.clone().invert()), 'YXZ');
        return { ...box, yaw: turn.y, pitch: turn.x, roll: turn.z };
    }

    /** Add the rest of a scene to its preview: more points, or the mesh they are the corners of. */
    addDetail(payload: ScenePayload): void {
        if (!payload.rest) return;
        if (!payload.faces) {
            this.addLayer(this.pointsOf([payload.rest]));
            return;
        }
        this.disposeLayers();
        const levels = [payload.preview, payload.rest];
        const positions = new Float32Array(payload.header.points * 3);
        positions.set(payload.preview.positions);
        positions.set(payload.rest.positions, payload.preview.positions.length);
        const colours = this.colour(levels);
        const geometry = new BufferGeometry();
        geometry.setAttribute('position', new BufferAttribute(positions, 3));
        geometry.setAttribute('color', new BufferAttribute(colours, 3, true));
        geometry.setIndex(new BufferAttribute(payload.faces, 1));
        geometry.computeVertexNormals();
        geometry.computeBoundingSphere();
        const mesh = new Mesh(geometry, new MeshLambertMaterial({ vertexColors: true, side: DoubleSide }));
        mesh.position.copy(this.origin);
        this.layers = [{ object: mesh, levels, colours }];
        this.scene.add(mesh);
        this.changed();
    }

    private pointsOf(levels: SceneLevel[]): SceneLayer {
        const geometry = new BufferGeometry();
        geometry.setAttribute('position', new BufferAttribute(levels[0].positions, 3));
        const colours = this.colour(levels);
        // Bytes, normalised by the GPU: a quarter of the memory floats take.
        geometry.setAttribute('color', new BufferAttribute(colours, 3, true));
        geometry.computeBoundingSphere();
        const points = new Points(geometry, this.pointMaterial);
        points.position.copy(this.origin);
        return { object: points, levels, colours };
    }

    private addLayer(layer: SceneLayer): void {
        this.layers.push(layer);
        this.scene.add(layer.object);
        this.changed();
    }

    /** The levels' colours in the current mode, into `into` or a new array. */
    private colour(levels: SceneLevel[], into?: Uint8Array): Uint8Array {
        const count = levels.reduce((sum, level) => sum + level.count, 0);
        const colours = into ?? new Uint8Array(count * 3);
        const [top, bottom] = this.heights;
        const span = Math.max(1e-6, bottom - top);
        let at = 0;
        for (const level of levels) {
            const mode = this.colourMode === 'rgb' && level.colours ? 'rgb'
                : this.colourMode === 'intensity' && level.intensity ? 'intensity' : 'height';
            if (mode === 'rgb') {
                colours.set(level.colours, at * 3);
            } else {
                for (let i = 0; i < level.count; i++) {
                    const value = mode === 'intensity' ? level.intensity[i]
                        : Math.round(255 * (bottom - this.heightOf(level.positions, i)) / span);
                    const ramp = Math.min(255, Math.max(0, value)) * 3;
                    colours[(at + i) * 3] = RAMP[ramp];
                    colours[(at + i) * 3 + 1] = RAMP[ramp + 1];
                    colours[(at + i) * 3 + 2] = RAMP[ramp + 2];
                }
            }
            at += level.count;
        }
        return colours;
    }

    /** Recolour the scene in place: the GPU buffers are rewritten, not replaced. */
    setColourMode(mode: ColourMode): void {
        this.colourMode = mode;
        for (const layer of this.layers) {
            if (!layer.levels.length) continue;
            this.colour(layer.levels, layer.colours);
            layer.object.geometry.getAttribute('color').needsUpdate = true;
        }
        this.changed();
    }

    /** A scene's points, in pixels across. */
    setPointSize(pixels: number): void {
        this.pointMaterial.size = pixels;
        this.changed();
    }

    /** What the GPU holds, for checking that leaving a scene let go of it. */
    gpuGeometries(): number {
        return this.renderer.info.memory.geometries;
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

    /**
     * Show these boxes, with `chosen` selected among them.
     *
     * The selection is followed by identity, not by its index: hiding a class
     * or deleting a box shifts every index after it.
     */
    setBoxes(annotations: Annotation[], chosen: Annotation | null): void {
        const previous = this.selected >= 0 ? this.boxes[this.selected] : null;
        this.boxes = annotations.filter(a => a.type === 'box3d' && a.box3d);
        const index = chosen ? this.boxes.indexOf(chosen) : -1;
        // Reported again when the selected box itself was replaced, by an
        // undo say, so the panel shows its numbers and not the old ones.
        if (index !== this.selected || chosen !== previous) {
            this.select(index);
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
        this.options.onSelect(this.selected, this.selected >= 0 ? this.boxes[this.selected] : null);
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
        this.options.onSelect(this.selected, this.boxes[this.selected]);
        this.options.onChange(this.boxes);
    }

    /**
     * A drag in the top, side or front view: the selected box changes in
     * place and is drawn again alone at each move; the drag's end reports it.
     */
    private reshape(edit: (box: Box3D) => Box3D): void {
        const index = this.selected;
        const current = index >= 0 ? this.boxes[index] : undefined;
        if (!current?.box3d) return;
        current.box3d = edit(current.box3d);
        disposeParts(this.drawn[index]);
        this.boxLayer.remove(this.drawn[index]);
        this.drawn[index] = this.drawBox(index);
        this.looks = '';
        // The panel follows the drag.
        this.options.onSelect(index, current);
        this.changed();
    }

    removeSelected(): void {
        if (this.selected < 0 || !this.options.beforeEdit()) return;
        this.boxes.splice(this.selected, 1);
        this.selected = -1;
        this.redrawBoxes();
        this.options.onSelect(-1, null);
        this.options.onChange(this.boxes);
    }

    /** Aim the raycaster at a point on the screen. */
    private aim(at: { clientX: number; clientY: number }): void {
        const bounds = this.renderer.domElement.getBoundingClientRect();
        this.raycaster.setFromCamera({
            x: ((at.clientX - bounds.left) / bounds.width) * 2 - 1,
            y: -((at.clientY - bounds.top) / bounds.height) * 2 + 1,
        }, this.camera);
    }

    private readonly onPointerDown = (event: PointerEvent): void => {
        // OrbitControls takes the drag; a click, left or right, is a press
        // that stays put. The right button has no menu here to open.
        this.pressed = event.button === 0 || event.button === 2 ? { x: event.clientX, y: event.clientY } : null;
    };

    private readonly onPointerUp = (event: PointerEvent): void => {
        const pressed = this.pressed;
        this.pressed = null;
        if (!pressed || Math.hypot(event.clientX - pressed.x, event.clientY - pressed.y) > CLICK_SLOP) return;
        if (event.button === 2) {
            this.aim(event);
            this.select(this.boxUnderPointer());
            return;
        }
        this.click(event);
    };

    private readonly onPointerMove = (event: PointerEvent): void => {
        this.hover = { clientX: event.clientX, clientY: event.clientY };
    };

    private readonly onPointerLeave = (): void => {
        this.hover = null;
        if (!this.ghost) return;
        this.ghost.drawn.visible = false;
        this.changed();
    };

    private readonly onKey = (event: KeyboardEvent): void => {
        if (event.key === 'Escape' && this.ghost) this.stopAdding();
    };

    /**
     * A click: with "Add a shape" it puts the carried box down; with a drawing
     * tool it makes a new box on the cloud, whatever box is already there;
     * otherwise it selects the box under it, or none.
     */
    private click(at: PointerEvent): void {
        this.aim(at);
        if (this.ghost) {
            const { box, drawn } = this.ghost;
            if (!drawn.visible) return;
            this.stopAdding();
            this.add(box);
            return;
        }
        const adds = this.options.adds();
        if (adds) {
            const hit = this.pickCloud();
            if (hit) void this.place(hit, adds === 'fitted');
            return;
        }
        this.select(this.boxUnderPointer());
    }

    /**
     * The box the aimed ray first enters, or -1. Its faces, not its outline:
     * three.js tests lines within a fixed world distance, a metre by default,
     * so the edge of a box beside the one clicked could win.
     */
    private boxUnderPointer(): number {
        const hit = this.raycaster.intersectObjects(this.targets, false)[0];
        return hit ? this.targets.indexOf(hit.object as Mesh) : -1;
    }

    /**
     * Where the pointer meets the cloud, widening the net until it catches.
     *
     * A point cloud is mostly empty space, and the gaps grow with distance:
     * at a fixed 5 cm the ray sailed between the points of anything more than
     * a few metres away and the click did nothing at all. Starting tight
     * keeps the pick accurate where the cloud is dense, and the wider passes
     * only matter where there was nothing better to hit.
     */
    private pickCloud(drawn: Object3D[] = this.layers.map((layer) => layer.object)): Vector3 | null {
        for (const threshold of PICK_THRESHOLDS) {
            this.raycaster.params.Points.threshold = threshold * this.pickScale;
            const hit = this.raycaster.intersectObjects(drawn, false);
            if (hit.length > 0) return hit[0].point;
        }
        return null;
    }

    /** Put a new box where the annotator clicked the cloud, fitted to the object there if asked. */
    private async place(at: Vector3, fitted: boolean): Promise<void> {
        if (!this.options.currentLabel()) return;
        const box = await this.options.newBox([at.x, at.y, at.z], fitted);
        if (box) this.add(box);
    }

    /** Add a box in the current class, selected. */
    private add(box: Box3D): void {
        const label = this.options.currentLabel();
        if (!label || !this.options.beforeEdit()) return;
        this.boxes = [...this.boxes, { label, type: 'box3d', rotation: 0, isPreannotation: false, box3d: box }];
        // Reported before it is selected: selecting a different box is what
        // saves, and placing one is a finished piece of drawing.
        this.options.onChange(this.boxes);
        this.select(this.boxes.length - 1);
    }

    /**
     * Carry `shape` under the pointer, standing on whatever surface it is
     * over, until a click puts it down as a new box or Escape drops it.
     */
    startAdding(shape: Box3D, label: string): void {
        this.stopAdding();
        const style = getResolvedClassStyle(label);
        const drawn = new Object3D();
        // Drawn about its own middle, and moved as a whole.
        const centred = { ...shape, cx: 0, cy: 0, cz: 0 };
        drawn.add(boxFill(centred, style.fillColor, style.fillOpacity), boxWireframe(centred, style.strokeColor, true));
        drawn.visible = false;
        this.ghost = { box: shape, drawn };
        this.scene.add(drawn);
        this.container.classList.add('is-adding');
        this.changed();
    }

    /** Stop carrying a box, if one is carried. */
    stopAdding(): void {
        if (!this.ghost) return;
        this.scene.remove(this.ghost.drawn);
        disposeParts(this.ghost.drawn);
        this.ghost = null;
        this.container.classList.remove('is-adding');
        this.changed();
    }

    /** Stand the carried box on the surface under the pointer, once a frame. */
    private followPointer(): void {
        if (!this.ghost || !this.hover || !this.layers.length) return;
        this.aim(this.hover);
        this.hover = null;
        // The preview alone: the whole scene once a frame is millions of points.
        const hit = this.pickCloud([this.layers[0].object]);
        const { box, drawn } = this.ghost;
        drawn.visible = hit !== null;
        this.changed();
        if (!hit) return;
        // Its bottom on the surface: its middle half its height up from it.
        const centre = hit.addScaledVector(this.down, -box.height / 2);
        this.ghost.box = { ...box, cx: centre.x, cy: centre.y, cz: centre.z };
        drawn.position.copy(centre);
    }

    /** Stand where the camera was when the scene was first framed. */
    resetCamera(): void {
        this.stand(this.home.position, this.home.target);
    }

    /**
     * Put the camera at `position` looking at `target`, and still. New controls,
     * because damping keeps a drag turning the camera for frames after it ends,
     * from wherever the camera is put: a slow machine was still turning it when
     * the next click came, and that click landed beside what it was aimed at.
     */
    private stand(position: Vector3, target: Vector3): void {
        this.camera.position.copy(position);
        this.controls.dispose();
        this.controls = this.orbit(target);
        this.changed();
    }

    /** Move the camera towards what it looks at, `factor` times nearer. */
    zoom(factor: number): void {
        const target = this.controls.target;
        this.camera.position.sub(target).multiplyScalar(1 / factor).add(target);
        this.controls.update();
        this.changed();
    }

    gridShown(): boolean {
        return this.grid.visible;
    }

    /** Show or hide the floor grid, and say which it now is. */
    toggleGrid(): boolean {
        this.grid.visible = !this.grid.visible;
        this.changed();
        return this.grid.visible;
    }

    /**
     * Look at the selected box along `look`, with `up` up on screen: what one
     * of the top, side and front views shows, from the main camera.
     */
    private lookAlong(look: Vector3, up: Vector3): void {
        const box = this.selected >= 0 ? this.boxes[this.selected]?.box3d : undefined;
        if (!box) return;
        const centre = new Vector3(box.cx, box.cy, box.cz);
        const distance = LOOK_DISTANCE * Math.max(box.width, box.height, box.length);
        // A hair behind the straight line, towards the screen's bottom: the
        // orbit cannot sit exactly on its pole, and this way it settles with
        // `up` at the top of the screen rather than at a random turn.
        this.stand(centre.clone().addScaledVector(look, -distance).addScaledVector(up, -distance * 0.01), centre);
    }

    /** Draw the boxes again if one looks different: the editor shows them with every frame of its canvas. */
    private redrawBoxes(): void {
        const looks = JSON.stringify([this.selected, this.boxes.map(({ box3d, label, isPreannotation }) =>
            [box3d, isPreannotation, getResolvedClassStyle(label)])]);
        if (looks === this.looks) return;
        this.looks = looks;
        for (const drawn of this.drawn) disposeParts(drawn);
        this.boxLayer.clear();
        this.targets = [];
        this.drawn = this.boxes.map((_, index) => this.drawBox(index));
        this.changed();
    }

    /** Draw box `index` into the box layer, its faces kept for picking. */
    private drawBox(index: number): Object3D {
        const annotation = this.boxes[index];
        const box = annotation.box3d as Box3D;
        const style = getResolvedClassStyle(annotation.label);
        // Predictions at half strength, as on the photograph.
        const opacity = style.fillOpacity * (annotation.isPreannotation ? 0.5 : 1);
        const fill = boxFill(box, style.fillColor, opacity);
        // Hidden in outline mode, and still hit: rays ignore visibility.
        fill.visible = style.renderMode !== 'outline';
        const drawn = new Object3D();
        drawn.add(fill, boxWireframe(box, style.strokeColor, annotation.isPreannotation));
        if (index === this.selected) drawn.add(boxWireframe(box, SELECTED_OUTLINE, false, OUTLINE_GROWTH));
        this.targets[index] = fill;
        this.boxLayer.add(drawn);
        return drawn;
    }

    fit(): void {
        const width = Math.max(1, this.container.clientWidth);
        const height = Math.max(1, this.container.clientHeight);
        this.camera.aspect = width / height;
        this.camera.updateProjectionMatrix();
        this.renderer.setSize(width, height);
        this.changed();
    }

    /** Draw the next frame: something shown has changed. */
    private changed(): void {
        this.dirty = true;
    }

    start(): void {
        if (this.running) return;
        this.running = true;
        this.dirty = true;
        const frame = () => {
            if (!this.running) return;
            this.followPointer();
            // True while the camera moves, damping included.
            if (this.controls.update() || this.dirty) {
                this.dirty = false;
                this.renderer.render(this.scene, this.camera);
                this.boxViews?.render(this.renderer, this.scene);
                this.renderAxes();
            }
            requestAnimationFrame(frame);
        };
        requestAnimationFrame(frame);
    }

    /** The file's X, Y and Z in the top-left corner, turned as the camera sees them. */
    private renderAxes(): void {
        this.axesCamera.position.copy(this.camera.position).sub(this.controls.target).normalize().multiplyScalar(5);
        this.axesCamera.up.copy(this.camera.up);
        this.axesCamera.lookAt(0, 0, 0);
        const canvas = this.renderer.domElement;
        // WebGL counts from the bottom.
        const bottom = canvas.clientHeight - AXES_PIXELS;
        this.renderer.setScissorTest(true);
        this.renderer.setViewport(0, bottom, AXES_PIXELS, AXES_PIXELS);
        this.renderer.setScissor(0, bottom, AXES_PIXELS, AXES_PIXELS);
        this.renderer.render(this.axes, this.axesCamera);
        this.renderer.setScissorTest(false);
        this.renderer.setViewport(0, 0, canvas.clientWidth, canvas.clientHeight);
    }

    stop(): void {
        this.running = false;
    }

    dispose(): void {
        this.stop();
        this.stopAdding();
        window.removeEventListener('resize', this.resize);
        window.removeEventListener('keydown', this.onKey);
        this.renderer.domElement.removeEventListener('pointerdown', this.onPointerDown);
        this.renderer.domElement.removeEventListener('pointermove', this.onPointerMove);
        this.renderer.domElement.removeEventListener('pointerleave', this.onPointerLeave);
        this.renderer.domElement.removeEventListener('pointerup', this.onPointerUp);
        this.disposeLayers();
        this.pointMaterial.dispose();
        this.controls.dispose();
        this.renderer.dispose();
        this.renderer.domElement.remove();
    }

    /** Take what is drawn off the GPU: its geometry, and a mesh's own material. */
    private disposeLayers(): void {
        for (const { object } of this.layers) {
            this.scene.remove(object);
            object.geometry.dispose();
            if (object.material !== this.pointMaterial) object.material.dispose();
        }
        this.layers = [];
    }
}
