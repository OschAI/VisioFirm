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
 * three.js is vendored under static/vendor rather than loaded from a CDN —
 * `pip install visiofirm` has to work offline.
 */

import { Color, DirectionalLight, GridHelper, HemisphereLight, Raycaster, Scene, Vector2, Vector3, WebGLRenderer } from 'three';
import { onNextFrame } from '../core/redraw.js';
import type { Box3D } from '../core/types.js';
import { AxesCorner } from './axesCorner.js';
import { centreOf } from './boxInSpace.js';
import { BoxViews } from './boxViews.js';
import { CarriedBox } from './carriedBox.js';
import type { CloudData } from './cloudFile.js';
import { release } from './gpu.js';
import { Level, type BoxAngles, type SceneFrame } from './level.js';
import { PointLayer, centroid, type ColourMode } from './pointLayer.js';
import { SceneBoxes } from './sceneBoxes.js';
import type { ScenePayload, Vec3 } from './sceneFile.js';
import { Standpoint, type Focus } from './standpoint.js';
import type { View3DOptions } from './viewOptions.js';

export { decodeCloud } from './cloudFile.js';

/** A press that moves further than this, in CSS pixels, is a drag of the camera and not a click. */
const CLICK_SLOP = 4;
/** A photograph's cloud is first seen from about this many times as far as its middle is from the lens. */
const CLOUD_FRAMING = 1.2;
/** How far from a box the camera stands when looking at it from one side, in box sizes. */
const LOOK_DISTANCE = 2.5;

/**
 * An interactive point cloud with editable 3D boxes.
 *
 * Boxes are placed by clicking the cloud and adjusted in the box views and
 * through numeric controls rather than a drag gizmo in the cloud: depth from a
 * single view is uncertain enough that typing 4.5 m is both faster and more
 * honest than dragging a handle through a cloud that may be a metre out.
 */
export class View3D {
    readonly boxes: SceneBoxes;
    private readonly scene = new Scene();
    private readonly renderer = new WebGLRenderer({ antialias: true });
    private readonly level = new Level();
    private readonly points = new PointLayer(this.level.down);
    private readonly axes = new AxesCorner();
    private readonly grid = new GridHelper(40, 40, 0x2a2f3a, 0x1b1f28);
    private readonly raycaster = new Raycaster();
    private readonly boxViews: BoxViews;
    private readonly standpoint: Standpoint;
    private focus: Focus = { centre: new Vector3(0, 0, 6), size: 8 };
    /** Where a button went down, to tell a click from a drag of the camera. */
    private pressed: { x: number; y: number } | null = null;
    /** The box "Add a shape" carries under the pointer until a click puts it down; null when not adding. */
    private carried: CarriedBox | null = null;
    /** Where the pointer last was over the view, for the carried box to follow once a frame. */
    private hover: { clientX: number; clientY: number } | null = null;
    /** On screen: only then is anything drawn. */
    private running = false;
    /** Something shown changed since the last frame was drawn. */
    private dirty = true;
    private readonly next = onNextFrame(() => this.frame());
    private readonly resizing = new ResizeObserver(() => this.changed());
    /** Everything listened to stops with the view. */
    private readonly listening = new AbortController();

    constructor(private readonly container: HTMLElement, private readonly options: View3DOptions) {
        this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
        this.renderer.setClearColor(0x11131a, 1);
        const canvas = this.renderer.domElement;
        container.append(canvas);
        this.standpoint = new Standpoint(canvas, () => this.changed());

        this.scene.background = new Color(0x11131a);
        // +y is down in the camera frame, so the grid is pushed below the
        // scene rather than above it, and the controls orbit the cloud.
        this.grid.position.set(0, 3, 10);
        this.grid.visible = options.grid;
        // Lights only shade a scene's meshes; points ignore them.
        const sun = new DirectionalLight(0xffffff, 1.2);
        sun.position.set(1, -3, -2);
        this.boxes = new SceneBoxes(options, () => this.changed(), () => this.boxViews.drop());
        this.scene.add(this.grid, this.points.object, this.boxes.layer.object, new HemisphereLight(0xffffff, 0x444444, 1.5), sun);
        this.boxViews = new BoxViews(options.boxViews, {
            selected: () => this.boxes.chosen()?.box3d ?? null,
            mayEdit: () => this.options.mayEdit(),
            begin: () => this.options.beforeEdit(),
            edit: (box) => this.boxes.reshape(box),
            // The drag's end makes the edit the annotator's, reports it and saves it.
            end: () => {
                this.boxes.update((box) => box);
                this.options.afterEdit();
            },
            redraw: () => this.changed(),
            look: (look, up) => this.lookAlong(look, up),
        });

        const { signal } = this.listening;
        canvas.addEventListener('pointerdown', this.onPointerDown, { signal });
        canvas.addEventListener('pointermove', this.onPointerMove, { signal });
        canvas.addEventListener('pointerleave', this.onPointerLeave, { signal });
        canvas.addEventListener('pointerup', this.onPointerUp, { signal });
        window.addEventListener('keydown', (event) => { if (event.key === 'Escape') this.stopAdding(); }, { signal });
        this.fit();
        // The stage folds and grows without the window: it takes its room as it is drawn, or it would be blank until then.
        this.resizing.observe(container);
    }

    /** Replace the rendered cloud, stand the view on its floor and frame the camera on it. */
    setCloud(data: CloudData): void {
        this.points.show({ count: data.count, positions: data.points, colours: data.colours, intensity: null }, [0, 0, 0]);
        const centre = centroid(data);
        this.focus = { centre, size: CLOUD_FRAMING * Math.max(2, centre.length()) };
        this.stand(data.rotation);
    }

    /**
     * Show a scene's preview level, in place of whatever was shown before,
     * and frame the camera on the whole scene. Its points are a fixed number
     * of pixels across, as other point-cloud tools draw them, since a scene
     * may be a desk or a street.
     */
    setScene(payload: ScenePayload, frame: SceneFrame): void {
        const low = new Vector3(...payload.header.boundsMin);
        const high = new Vector3(...payload.header.boundsMax);
        const size = Math.max(0.1, high.clone().sub(low).length());
        this.focus = { centre: low.add(high).multiplyScalar(0.5), size };
        this.points.sizeInPixels();
        this.points.show(payload.preview, frame.origin);
        this.points.pickScale = size / 20;
        this.grid.scale.setScalar(Math.max(1, size) / 20);
        this.standpoint.reach(size);
        this.stand(frame.rotation);
    }

    /**
     * Stand the view on a scene's up: the camera orbits about it and starts
     * in front of the scene and above it, the grid lies under it, and "by
     * height" runs along it. The points themselves do not move.
     */
    stand(rotation: SceneFrame['rotation']): void {
        if (this.points.empty) return;
        this.level.set(rotation);
        const lowest = this.points.relevel();
        const { centre } = this.focus;
        // The grid is the floor: under the centre, as far down as the lowest point.
        const below = lowest - this.level.down.dot(centre.clone().sub(this.points.object.position));
        this.grid.quaternion.setFromUnitVectors(new Vector3(0, 1, 0), this.level.up());
        this.grid.position.copy(centre).addScaledVector(this.level.down, below);
        this.standpoint.frame(this.focus, this.level);
        this.changed();
    }

    /** The camera's up, for checking which way the view was stood. */
    cameraUp(): Vec3 {
        return this.standpoint.camera.up.toArray();
    }

    /** A box's yaw, pitch and roll on the scene's level, yaw being about its up. */
    levelledAngles(box: Box3D): BoxAngles {
        return this.level.angles(box);
    }

    /** `box` turned to these angles on the scene's level, and stored back in its file's frame. */
    withLevelledAngles(box: Box3D, angles: BoxAngles): Box3D {
        return this.level.withAngles(box, angles);
    }

    /** Add the rest of a scene to its preview: more points, or the mesh they are the corners of. */
    addDetail(payload: ScenePayload): void {
        this.points.addDetail(payload);
        this.changed();
    }

    setColourMode(mode: ColourMode): void {
        this.points.colourBy(mode);
        this.changed();
    }

    /** A scene's points, in pixels across. */
    setPointSize(pixels: number): void {
        this.points.sizePoints(pixels);
        this.changed();
    }

    /** What the GPU holds, for checking that leaving a scene let go of it. */
    gpuGeometries(): number {
        return this.renderer.info.memory.geometries;
    }

    /** Empty the view: until the next image's or scene's are here, nothing of the last can be seen, selected or edited. */
    clear(): void {
        this.stopAdding();
        this.boxViews.drop();
        this.pressed = null;
        this.boxes.clear();
        this.points.clear();
        this.changed();
    }

    /** Another image is about to be in hand: what a drag did so far stays with this one. */
    letGo(): void {
        this.boxViews.finish();
    }

    /** Aim the raycaster at a point on the screen. */
    private aim(at: { clientX: number; clientY: number }): void {
        const bounds = this.renderer.domElement.getBoundingClientRect();
        this.raycaster.setFromCamera(new Vector2(
            ((at.clientX - bounds.left) / bounds.width) * 2 - 1,
            -((at.clientY - bounds.top) / bounds.height) * 2 + 1,
        ), this.standpoint.camera);
    }

    private readonly onPointerDown = (event: PointerEvent): void => {
        // OrbitControls takes the drag; a click, left or right, is a press
        // that stays put. The right button has no menu here to open.
        this.pressed = event.button === 0 || event.button === 2 ? { x: event.clientX, y: event.clientY } : null;
    };

    private readonly onPointerUp = (event: PointerEvent): void => {
        const { pressed } = this;
        this.pressed = null;
        if (!pressed || Math.hypot(event.clientX - pressed.x, event.clientY - pressed.y) > CLICK_SLOP) return;
        this.aim(event);
        if (event.button === 2) this.boxes.select(this.boxes.layer.under(this.raycaster));
        else this.click();
    };

    private readonly onPointerMove = (event: PointerEvent): void => {
        this.hover = { clientX: event.clientX, clientY: event.clientY };
        if (this.carried) this.next.ask();
    };

    private readonly onPointerLeave = (): void => {
        this.hover = null;
        if (!this.carried) return;
        this.carried.standOn(null, this.level.down);
        this.changed();
    };

    /**
     * A click where the ray is aimed: with "Add a shape" it puts the carried
     * box down; with a drawing tool it makes a new box on the cloud, whatever
     * box is already there; otherwise it selects the box under it, or none.
     */
    private click(): void {
        if (this.carried) {
            const { box } = this.carried;
            const as = this.options.placedAs();
            if (!box || !as) return;
            this.stopAdding();
            this.boxes.add(box, as);
            return;
        }
        const adds = this.options.adds();
        if (!adds) {
            this.boxes.select(this.boxes.layer.under(this.raycaster));
            return;
        }
        const hit = this.points.pick(this.raycaster);
        if (hit) void this.place(hit, adds === 'fitted');
    }

    /** Put a new box where the annotator clicked the cloud, fitted to the object there if asked. */
    private async place(at: Vector3, fitted: boolean): Promise<void> {
        // As it is at the click: fitting takes a while, and another class may be picked meanwhile.
        const as = this.options.placedAs();
        if (!as) return;
        const box = await this.options.newBox(at.toArray(), fitted);
        if (box) this.boxes.add(box, as);
    }

    /**
     * Carry `shape` under the pointer, standing on whatever surface it is
     * over, until a click puts it down as a new box or Escape drops it.
     */
    startAdding(shape: Box3D, label: string): void {
        this.stopAdding();
        this.carried = new CarriedBox(this.scene, shape, label);
        this.container.classList.add('is-adding');
        this.changed();
    }

    /** Stop carrying a box, if one is carried. */
    stopAdding(): void {
        if (!this.carried) return;
        this.carried.remove();
        this.carried = null;
        this.container.classList.remove('is-adding');
        this.changed();
    }

    /** Stand the carried box on the surface under the pointer, once a frame. */
    private followPointer(): void {
        if (!this.carried || !this.hover || this.points.empty) return;
        this.aim(this.hover);
        this.hover = null;
        // The preview alone: the whole scene once a frame is millions of points.
        this.carried.standOn(this.points.pick(this.raycaster, true), this.level.down);
        this.dirty = true;
    }

    /** Stand where the camera was when the scene was first framed. */
    resetCamera(): void {
        this.standpoint.reset();
    }

    /** Move the camera towards what it looks at, `factor` times nearer. */
    zoom(factor: number): void {
        this.standpoint.zoom(factor);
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
        const box = this.boxes.chosen()?.box3d;
        if (!box) return;
        const centre = centreOf(box);
        const distance = LOOK_DISTANCE * Math.max(box.width, box.height, box.length);
        // A hair behind the straight line, towards the screen's bottom: the
        // orbit cannot sit exactly on its pole, and this way it settles with
        // `up` at the top of the screen rather than at a random turn.
        this.standpoint.stand(centre.clone().addScaledVector(look, -distance).addScaledVector(up, -distance * 0.01), centre);
    }

    /** Take the size of the stage, if it has another now. */
    private fit(): void {
        const width = Math.max(1, this.container.clientWidth);
        const height = Math.max(1, this.container.clientHeight);
        const { x, y } = this.renderer.getSize(new Vector2());
        if (x === width && y === height) return;
        this.standpoint.fit(width, height);
        this.renderer.setSize(width, height);
    }

    /** Something shown has changed: draw the next frame. */
    private changed(): void {
        this.dirty = true;
        if (this.running) this.next.ask();
    }

    /** One frame. The camera gliding on after a drag says that it changed, and so asks for the one after. */
    private frame(): void {
        this.followPointer();
        this.standpoint.glide();
        if (!this.dirty) return;
        this.dirty = false;
        this.fit();
        this.renderer.render(this.scene, this.standpoint.camera);
        this.boxViews.render(this.renderer, this.scene);
        this.axes.render(this.renderer, this.standpoint);
    }

    start(): void {
        this.running = true;
        this.changed();
    }

    stop(): void {
        this.running = false;
        this.next.drop();
    }

    /** Leave the page as it was, and the GPU's memory with it: a view that is disposed of is not started again. */
    dispose(): void {
        this.clear();
        this.stop();
        this.listening.abort();
        this.resizing.disconnect();
        this.boxViews.dispose();
        this.points.dispose();
        this.axes.dispose();
        release(this.grid);
        this.standpoint.dispose();
        this.renderer.dispose();
        // The browser keeps a context, and what it drew on, until it collects it: not before there are many.
        this.renderer.forceContextLoss();
        this.renderer.domElement.remove();
    }
}
