/** The points of a cloud or scene, or the mesh a scene is, on the GPU: shown, coloured, picked and let go of. */
import {
    BufferAttribute, BufferGeometry, Color, DoubleSide, Mesh, MeshLambertMaterial, Object3D, Points, PointsMaterial, Vector3,
    type Raycaster,
} from 'three';
import type { CloudData } from './cloudFile.js';
import { release } from './gpu.js';
import type { SceneLevel, ScenePayload } from './sceneFile.js';

/** How close the ray must pass to a point to count as hitting it, in metres. */
const PICK_THRESHOLDS = [0.05, 0.2, 0.6, 1.5] as const;

/** How a scene's points are coloured: as scanned, by height, or by return strength. */
export type ColourMode = 'rgb' | 'height' | 'intensity';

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

/** Something drawn, the levels of points it holds, and the colours it is drawn in. */
interface Part {
    object: Points | Mesh;
    levels: SceneLevel[];
    colours: Uint8Array;
}

/** The middle of a cloud. */
export function centroid({ count, points }: CloudData): Vector3 {
    if (count === 0) return new Vector3(0, 0, 5);
    // Every 64th point: a centroid does not need the whole cloud, and
    // this runs on the main thread while the view is being opened.
    let x = 0, y = 0, z = 0, taken = 0;
    for (let i = 0; i < count; i += 64) {
        x += points[i * 3];
        y += points[i * 3 + 1];
        z += points[i * 3 + 2];
        taken++;
    }
    return new Vector3(x / taken, y / taken, z / taken);
}

export class PointLayer {
    readonly object = new Object3D();
    /** Pick distances are scaled to the scene: a lorry park is not a desk. */
    pickScale = 1;
    private parts: Part[] = [];
    private readonly material = new PointsMaterial({ size: 0.012, vertexColors: true, sizeAttenuation: true });
    private mode: ColourMode = 'rgb';
    /** The scene's height range along `down`, top then bottom, for colouring by height. */
    private heights: [number, number] = [0, 1];

    /** `down` is the way heights run: the level's, which is changed in place. */
    constructor(private readonly down: Vector3) {}

    get empty(): boolean {
        return this.parts.length === 0;
    }

    /** Show the first level of points, in place of whatever was shown, offsets from `origin`. */
    show(level: SceneLevel, origin: readonly [number, number, number]): void {
        this.clear();
        this.object.position.set(...origin);
        this.addPoints(level);
    }

    addPoints(level: SceneLevel): void {
        const geometry = new BufferGeometry();
        geometry.setAttribute('position', new BufferAttribute(level.positions, 3));
        const colours = this.colour([level]);
        // Bytes, normalised by the GPU: a quarter of the memory floats take.
        geometry.setAttribute('color', new BufferAttribute(colours, 3, true));
        geometry.computeBoundingSphere();
        this.add({ object: new Points(geometry, this.material), levels: [level], colours });
    }

    /** Add the rest of a scene to its preview: more points, or the mesh they are the corners of. */
    addDetail({ header, preview, rest, faces }: ScenePayload): void {
        if (!rest) return;
        if (!faces) {
            this.addPoints(rest);
            return;
        }
        this.clear();
        const levels = [preview, rest];
        const positions = new Float32Array(header.points * 3);
        positions.set(preview.positions);
        positions.set(rest.positions, preview.positions.length);
        const colours = this.colour(levels);
        const geometry = new BufferGeometry();
        geometry.setAttribute('position', new BufferAttribute(positions, 3));
        geometry.setAttribute('color', new BufferAttribute(colours, 3, true));
        geometry.setIndex(new BufferAttribute(faces, 1));
        geometry.computeVertexNormals();
        geometry.computeBoundingSphere();
        this.add({ object: new Mesh(geometry, new MeshLambertMaterial({ vertexColors: true, side: DoubleSide })), levels, colours });
    }

    private add(part: Part): void {
        this.parts.push(part);
        this.object.add(part.object);
    }

    /** How far down point `i` of `positions` is, along the scene's down. */
    private heightOf(positions: Float32Array, i: number): number {
        return this.down.x * positions[i * 3] + this.down.y * positions[i * 3 + 1] + this.down.z * positions[i * 3 + 2];
    }

    /** The heights and their colours, on a level that changed; how far down the lowest point of the preview is. */
    relevel(): number {
        const [{ count, positions }] = this.parts[0].levels;
        let top = Infinity, bottom = -Infinity;
        for (let i = 0; i < count; i++) {
            const height = this.heightOf(positions, i);
            top = Math.min(top, height);
            bottom = Math.max(bottom, height);
        }
        this.heights = [top, bottom];
        this.colourBy(this.mode);
        return bottom;
    }

    /** The levels' colours in the current mode, into `into` or a new array. */
    private colour(levels: SceneLevel[], into?: Uint8Array): Uint8Array {
        const count = levels.reduce((sum, level) => sum + level.count, 0);
        const colours = into ?? new Uint8Array(count * 3);
        const [top, bottom] = this.heights;
        const span = Math.max(1e-6, bottom - top);
        let at = 0;
        for (const { count: points, positions, colours: scanned, intensity: strengths } of levels) {
            if (this.mode === 'rgb' && scanned) {
                colours.set(scanned, at * 3);
            } else {
                const strength = this.mode === 'intensity' ? strengths : null;
                for (let i = 0; i < points; i++) {
                    const value = strength ? strength[i] : Math.round(255 * (bottom - this.heightOf(positions, i)) / span);
                    const ramp = Math.min(255, Math.max(0, value)) * 3;
                    colours[(at + i) * 3] = RAMP[ramp];
                    colours[(at + i) * 3 + 1] = RAMP[ramp + 1];
                    colours[(at + i) * 3 + 2] = RAMP[ramp + 2];
                }
            }
            at += points;
        }
        return colours;
    }

    /** Recolour in place: the GPU buffers are rewritten, not replaced. */
    colourBy(mode: ColourMode): void {
        this.mode = mode;
        for (const { object, levels, colours } of this.parts) {
            this.colour(levels, colours);
            object.geometry.getAttribute('color').needsUpdate = true;
        }
    }

    /** How large a point is: in metres, or in pixels across after `sizeInPixels`. */
    sizePoints(size: number): void {
        this.material.size = size;
    }

    /** Points that are a number of pixels across, as other point-cloud tools draw them: a scene may be a desk or a street. */
    sizeInPixels(): void {
        this.material.sizeAttenuation = false;
    }

    /**
     * Where the ray meets the cloud, widening the net until it catches.
     *
     * A point cloud is mostly empty space, and the gaps grow with distance:
     * at a fixed 5 cm the ray sailed between the points of anything more than
     * a few metres away and the click did nothing at all. Starting tight
     * keeps the pick accurate where the cloud is dense, and the wider passes
     * only matter where there was nothing better to hit. With `preview`, the
     * first level alone is tried.
     */
    pick(ray: Raycaster, preview = false): Vector3 | null {
        const drawn = this.parts.slice(0, preview ? 1 : undefined).map(({ object }) => object);
        for (const threshold of PICK_THRESHOLDS) {
            ray.params.Points.threshold = threshold * this.pickScale;
            const hit = ray.intersectObjects(drawn, false)[0];
            if (hit) return hit.point;
        }
        return null;
    }

    /** Take what is drawn off the GPU. */
    clear(): void {
        release(this.object, this.material);
        this.object.clear();
        this.parts = [];
    }

    dispose(): void {
        this.clear();
        this.material.dispose();
    }
}
