/** Where the main camera of the 3D view stands, what it looks at, and the drags and wheel that move it. */
import { MOUSE, PerspectiveCamera, Vector3 } from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { did } from '../core/tourHooks.js';
import type { Level } from './level.js';

/** What the camera is first framed on: its middle, and how far across it is. */
export interface Focus {
    centre: Vector3;
    size: number;
}

export class Standpoint {
    readonly camera = new PerspectiveCamera(60, 1, 0.05, 500);
    private controls: OrbitControls;
    /** Where the camera stood and looked when the cloud or scene was framed, for resetting it. */
    private home = { position: new Vector3(0, -1.5, -2.5), target: new Vector3(0, 0, 6) };

    /** `moved` is told whenever the camera does, by a drag or gliding on after it. */
    constructor(private readonly canvas: HTMLElement, private readonly moved: () => void) {
        // The scene is in the camera frame the server stores boxes in, which is
        // OpenCV's: +y points DOWN. three.js assumes +y is up, so without this
        // the whole cloud rendered upside down -- and OrbitControls orbited
        // about the wrong pole with it.
        this.camera.up.set(0, -1, 0);
        this.camera.position.copy(this.home.position);
        this.controls = this.orbit(this.home.target);
    }

    get target(): Vector3 {
        return this.controls.target;
    }

    /**
     * Controls orbiting `target` about the camera's up. OrbitControls reads
     * that up once, when it is made, so a scene levelled on another one gets
     * new controls.
     */
    private orbit(target: Vector3): OrbitControls {
        const controls = new OrbitControls(this.camera, this.canvas);
        controls.addEventListener('change', this.moved);
        controls.addEventListener('end', () => did('turned'));
        controls.enableDamping = true;
        // Every drag is the camera's, whatever it starts on: a box under the
        // pointer is no reason for the view to stop turning.
        controls.mouseButtons = { LEFT: MOUSE.ROTATE, MIDDLE: MOUSE.DOLLY, RIGHT: MOUSE.PAN };
        controls.target.copy(target);
        controls.update();
        return controls;
    }

    /** Glide on after a drag: while it does, `moved` is called, and this is to be called again on the next frame. */
    glide(): void {
        this.controls.update();
    }

    /** Stand in front of `focus` and above it, on `level`, and remember that as the place to come back to. */
    frame({ centre, size }: Focus, level: Level): void {
        const up = level.up();
        this.camera.up.copy(up);
        const position = centre.clone().addScaledVector(up, size * 0.45).addScaledVector(level.forward, -size * 0.75);
        this.home = { position, target: centre.clone() };
        // Stood there with new controls: OrbitControls reads the camera's up once, when made.
        this.reset();
    }

    /** See from close by to far beyond a scene `size` across. */
    reach(size: number): void {
        this.camera.near = size / 2000;
        this.camera.far = size * 20;
        this.camera.updateProjectionMatrix();
    }

    reset(): void {
        this.stand(this.home.position, this.home.target);
    }

    /**
     * Put the camera at `position` looking at `target`, and still. New controls,
     * because damping keeps a drag turning the camera for frames after it ends,
     * from wherever the camera is put: a slow machine was still turning it when
     * the next click came, and that click landed beside what it was aimed at.
     */
    stand(position: Vector3, target: Vector3): void {
        this.camera.position.copy(position);
        this.controls.dispose();
        this.controls = this.orbit(target);
        this.moved();
    }

    /** Move the camera towards what it looks at, `factor` times nearer. */
    zoom(factor: number): void {
        this.camera.position.sub(this.target).multiplyScalar(1 / factor).add(this.target);
        this.controls.update();
        this.moved();
    }

    fit(width: number, height: number): void {
        this.camera.aspect = width / height;
        this.camera.updateProjectionMatrix();
    }

    dispose(): void {
        this.controls.dispose();
    }
}
