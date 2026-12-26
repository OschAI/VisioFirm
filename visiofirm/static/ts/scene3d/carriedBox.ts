/** "Add a shape": a box carried under the pointer, standing on whatever surface it is over, until a click puts it down. */
import { Object3D, type Scene, type Vector3 } from 'three';
import { getResolvedClassStyle } from '../core/annotypes/styles.js';
import type { Box3D } from '../core/types.js';
import { boxFill, boxWireframe } from './boxLayer.js';
import { release } from './gpu.js';

export class CarriedBox {
    private readonly drawn = new Object3D();

    /** Carry `shape` in `scene`, in the colours of `label`; unseen until it stands on something. */
    constructor(private readonly scene: Scene, private shape: Box3D, label: string) {
        const style = getResolvedClassStyle(label);
        // Drawn about its own middle, and moved as a whole.
        const centred = { ...shape, cx: 0, cy: 0, cz: 0 };
        this.drawn.add(boxFill(centred, style.fillColor, style.fillOpacity), boxWireframe(centred, style.strokeColor, true));
        this.drawn.visible = false;
        scene.add(this.drawn);
    }

    /** The box where it stands, or null while it stands on nothing. */
    get box(): Box3D | null {
        return this.drawn.visible ? this.shape : null;
    }

    /** Stand on a point of a surface, `down` being the way it falls; null for on none. */
    standOn(at: Vector3 | null, down: Vector3): void {
        this.drawn.visible = at !== null;
        if (!at) return;
        // Its bottom on the surface: its middle half its height up from it.
        this.drawn.position.copy(at).addScaledVector(down, -this.shape.height / 2);
        const { x: cx, y: cy, z: cz } = this.drawn.position;
        this.shape = { ...this.shape, cx, cy, cz };
    }

    remove(): void {
        this.scene.remove(this.drawn);
        release(this.drawn);
    }
}
