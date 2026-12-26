/** The corner of the 3D view that shows which way the file's own X, Y and Z point. */
import {
    AxesHelper, CanvasTexture, PerspectiveCamera, Scene, Sprite, SpriteMaterial, Vector3, type WebGLRenderer,
} from 'three';
import { contextOf } from '../core/canvas.js';
import { release } from './gpu.js';
import type { Standpoint } from './standpoint.js';

/** How large the corner is, in CSS pixels across. */
const AXES_PIXELS = 84;

/** An axis's letter, in its colour, drawn on a sprite so it always faces the camera. */
function axisLabel(text: string, colour: string, at: Vector3): Sprite {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 64;
    const context = contextOf(canvas);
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

export class AxesCorner {
    private readonly scene = new Scene();
    private readonly camera = new PerspectiveCamera(35, 1, 0.1, 20);

    constructor() {
        this.scene.add(
            new AxesHelper(1),
            axisLabel('X', '#ff6b6b', new Vector3(1.35, 0, 0)),
            axisLabel('Y', '#6bff8a', new Vector3(0, 1.35, 0)),
            axisLabel('Z', '#6ba6ff', new Vector3(0, 0, 1.35)),
        );
    }

    /** Draw the axes in the top-left corner, turned as the main camera sees them. */
    render(renderer: WebGLRenderer, { camera, target }: Standpoint): void {
        this.camera.position.copy(camera.position).sub(target).normalize().multiplyScalar(5);
        this.camera.up.copy(camera.up);
        this.camera.lookAt(0, 0, 0);
        const canvas = renderer.domElement;
        // WebGL counts from the bottom.
        const bottom = canvas.clientHeight - AXES_PIXELS;
        renderer.setScissorTest(true);
        renderer.setViewport(0, bottom, AXES_PIXELS, AXES_PIXELS);
        renderer.setScissor(0, bottom, AXES_PIXELS, AXES_PIXELS);
        renderer.render(this.scene, this.camera);
        renderer.setScissorTest(false);
        renderer.setViewport(0, 0, canvas.clientWidth, canvas.clientHeight);
    }

    dispose(): void {
        release(this.scene);
    }
}
