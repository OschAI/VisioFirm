/**
 * three.js is vendored into static/js/jslib/three rather than pulled from a
 * CDN, matching how Plotly is already shipped: a `pip install visiofirm` has
 * to work on a machine with no internet access.
 *
 * This file sits beside no JavaScript -- it mirrors the path the *compiled*
 * module will use, so one specifier satisfies both the compiler and the
 * browser. Only the surface the 3D view uses is declared.
 */

export class Vector3 {
    constructor(x?: number, y?: number, z?: number);
    x: number; y: number; z: number;
    set(x: number, y: number, z: number): this;
    copy(v: Vector3): this;
    clone(): Vector3;
    add(v: Vector3): this;
    sub(v: Vector3): this;
    multiplyScalar(s: number): this;
    length(): number;
    normalize(): this;
    applyQuaternion(q: Quaternion): this;
}
export class Euler {
    constructor(x?: number, y?: number, z?: number, order?: string);
    set(x: number, y: number, z: number): this;
}
export class Quaternion {
    setFromEuler(e: Euler): this;
}
export class Color {
    constructor(value?: number | string);
    set(value: number | string): this;
}
export class Object3D {
    children: Object3D[];
    position: Vector3;
    /** Which way is up for this object. OrbitControls reads it too. */
    up: Vector3;
    quaternion: Quaternion;
    scale: Vector3;
    visible: boolean;
    userData: Record<string, unknown>;
    name: string;
    add(...objects: Object3D[]): this;
    remove(...objects: Object3D[]): this;
    clear(): this;
    traverse(callback: (object: Object3D) => void): void;
}
export class Scene extends Object3D {
    background: Color | null;
}
export class PerspectiveCamera extends Object3D {
    constructor(fov?: number, aspect?: number, near?: number, far?: number);
    fov: number;
    aspect: number;
    near: number;
    far: number;
    updateProjectionMatrix(): void;
    lookAt(x: number | Vector3, y?: number, z?: number): void;
    getWorldDirection(target: Vector3): Vector3;
}
export class BufferAttribute {
    constructor(array: ArrayLike<number>, itemSize: number, normalized?: boolean);
    needsUpdate: boolean;
}
export class BufferGeometry {
    setAttribute(name: string, attribute: BufferAttribute): this;
    computeBoundingSphere(): void;
    dispose(): void;
}
export class BoxGeometry extends BufferGeometry {
    constructor(width?: number, height?: number, depth?: number);
}
export class EdgesGeometry extends BufferGeometry {
    constructor(geometry: BufferGeometry, thresholdAngle?: number);
}
export class Material { dispose(): void; }
export class PointsMaterial extends Material {
    constructor(parameters?: {
        size?: number; vertexColors?: boolean; sizeAttenuation?: boolean;
    });
    size: number;
}
export class LineBasicMaterial extends Material {
    constructor(parameters?: { color?: number | string; linewidth?: number });
    color: Color;
}
export class LineDashedMaterial extends Material {
    constructor(parameters?: { color?: number | string; dashSize?: number; gapSize?: number });
    color: Color;
}
export const DoubleSide: number;
export class MeshBasicMaterial extends Material {
    constructor(parameters?: {
        color?: number | string; transparent?: boolean; opacity?: number;
        depthWrite?: boolean; side?: number;
    });
    color: Color;
}
export class Mesh extends Object3D {
    constructor(geometry: BufferGeometry, material: Material);
    geometry: BufferGeometry;
    material: Material;
}
export class Points extends Object3D {
    constructor(geometry: BufferGeometry, material: Material);
    geometry: BufferGeometry;
    material: Material;
}
export class LineSegments extends Object3D {
    constructor(geometry: BufferGeometry, material: Material);
    geometry: BufferGeometry;
    material: Material;
    /** Required before a dashed material can draw its dashes. */
    computeLineDistances(): this;
}
export class GridHelper extends Object3D {
    constructor(size?: number, divisions?: number, color1?: number, color2?: number);
}
export class AxesHelper extends Object3D {
    constructor(size?: number);
}
export const MOUSE: { LEFT: number; MIDDLE: number; RIGHT: number; ROTATE: number; DOLLY: number; PAN: number };

export class Ray {
    origin: Vector3;
    direction: Vector3;
    intersectPlane(plane: Plane, target: Vector3): Vector3 | null;
}

export class Plane {
    constructor(normal?: Vector3, constant?: number);
    setFromNormalAndCoplanarPoint(normal: Vector3, point: Vector3): this;
}

export class Raycaster {
    params: { Points: { threshold: number } };
    ray: Ray;
    setFromCamera(coords: { x: number; y: number }, camera: PerspectiveCamera): void;
    intersectObject(object: Object3D, recursive?: boolean): {
        distance: number; point: Vector3; index?: number; object: Object3D;
    }[];
    intersectObjects(objects: Object3D[], recursive?: boolean): {
        distance: number; point: Vector3; index?: number; object: Object3D;
    }[];
}
export class WebGLRenderer {
    constructor(parameters?: { antialias?: boolean; alpha?: boolean; canvas?: HTMLCanvasElement });
    domElement: HTMLCanvasElement;
    setSize(width: number, height: number, updateStyle?: boolean): void;
    setPixelRatio(value: number): void;
    setClearColor(color: number | string, alpha?: number): void;
    render(scene: Scene, camera: PerspectiveCamera): void;
    dispose(): void;
}
