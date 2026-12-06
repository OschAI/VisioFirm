/** Orbit camera controls, vendored alongside three.js. */

import type { Object3D, PerspectiveCamera, Vector3 } from './three.module.js';
export class OrbitControls {
    constructor(camera: PerspectiveCamera, domElement: HTMLElement);
    target: Vector3;
    enableDamping: boolean;
    mouseButtons: { LEFT: number | null; MIDDLE: number | null; RIGHT: number | null };
    dampingFactor: number;
    enabled: boolean;
    object: Object3D;
    update(): boolean;
    dispose(): void;
}
