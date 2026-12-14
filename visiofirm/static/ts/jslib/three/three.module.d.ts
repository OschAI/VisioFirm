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
    setScalar(s: number): this;
    length(): number;
    normalize(): this;
    applyQuaternion(q: Quaternion): this;
    crossVectors(a: Vector3, b: Vector3): this;
    dot(v: Vector3): number;
    addScaledVector(v: Vector3, s: number): this;
}
export class Euler {
    constructor(x?: number, y?: number, z?: number, order?: string);
    x: number; y: number; z: number;
    set(x: number, y: number, z: number): this;
    setFromQuaternion(q: Quaternion, order?: string): this;
}
export class Quaternion {
    setFromEuler(e: Euler): this;
    setFromAxisAngle(axis: Vector3, angle: number): this;
    setFromUnitVectors(from: Vector3, to: Vector3): this;
    setFromRotationMatrix(m: Matrix4): this;
    premultiply(q: Quaternion): this;
    multiply(q: Quaternion): this;
    invert(): this;
    clone(): Quaternion;
    copy(q: Quaternion): this;
}
export class Matrix4 {
    /** Row-major, as written on paper. */
    set(
        n11: number, n12: number, n13: number, n14: number,
        n21: number, n22: number, n23: number, n24: number,
        n31: number, n32: number, n33: number, n34: number,
        n41: number, n42: number, n43: number, n44: number,
    ): this;
}
export class Color {
    constructor(value?: number | string);
    set(value: number | string): this;
    setHSL(h: number, s: number, l: number): this;
    r: number; g: number; b: number;
}
export class Object3D {
    children: Object3D[];
    position: Vector3;
    /** Which way is up for this object. OrbitControls reads it too. */
    up: Vector3;
    quaternion: Quaternion;
    scale: Vector3;
    visible: boolean;
    /** Drawn after lower orders, whatever the distance. */
    renderOrder: number;
    userData: Record<string, unknown>;
    name: string;
    add(...objects: Object3D[]): this;
    remove(...objects: Object3D[]): this;
    clear(): this;
    traverse(callback: (object: Object3D) => void): void;
    lookAt(x: number | Vector3, y?: number, z?: number): void;
    getWorldDirection(target: Vector3): Vector3;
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
}
export class OrthographicCamera extends Object3D {
    constructor(left?: number, right?: number, top?: number, bottom?: number, near?: number, far?: number);
    left: number; right: number; top: number; bottom: number;
    near: number;
    far: number;
    updateProjectionMatrix(): void;
}
export class BufferAttribute {
    constructor(array: ArrayLike<number>, itemSize: number, normalized?: boolean);
    array: ArrayLike<number>;
    needsUpdate: boolean;
}
export class BufferGeometry {
    setAttribute(name: string, attribute: BufferAttribute): this;
    getAttribute(name: string): BufferAttribute;
    setIndex(index: BufferAttribute): this;
    computeBoundingSphere(): void;
    computeVertexNormals(): void;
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
    sizeAttenuation: boolean;
}
export class LineBasicMaterial extends Material {
    constructor(parameters?: { color?: number | string; linewidth?: number; depthTest?: boolean });
    color: Color;
}
export class LineDashedMaterial extends Material {
    constructor(parameters?: { color?: number | string; dashSize?: number; gapSize?: number; depthTest?: boolean });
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
export class MeshLambertMaterial extends Material {
    constructor(parameters?: { color?: number | string; vertexColors?: boolean; side?: number });
}
export class HemisphereLight extends Object3D {
    constructor(skyColor?: number, groundColor?: number, intensity?: number);
}
export class DirectionalLight extends Object3D {
    constructor(color?: number, intensity?: number);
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
export class Texture { dispose(): void; }
export class CanvasTexture extends Texture {
    constructor(canvas: HTMLCanvasElement);
}
export class SpriteMaterial extends Material {
    constructor(parameters?: { map?: Texture; depthTest?: boolean });
    map: Texture | null;
}
export class Sprite extends Object3D {
    constructor(material?: SpriteMaterial);
    material: SpriteMaterial;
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
    setFromCamera(coords: { x: number; y: number }, camera: PerspectiveCamera | OrthographicCamera): void;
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
    /** In CSS pixels from the bottom left, as WebGL counts. */
    setViewport(x: number, y: number, width: number, height: number): void;
    setScissor(x: number, y: number, width: number, height: number): void;
    setScissorTest(enable: boolean): void;
    render(scene: Scene, camera: PerspectiveCamera | OrthographicCamera): void;
    /** What the GPU holds: one geometry per uploaded BufferGeometry. */
    info: { memory: { geometries: number; textures: number } };
    dispose(): void;
}
