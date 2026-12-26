/** A 3D box as three.js holds it. */
import { Euler, Quaternion, Vector3 } from 'three';
import type { Box3D } from '../core/types.js';

/** A box's turn. */
export function orientation(box: Box3D): Quaternion {
    // 'YXZ' is Ry(yaw) Rx(pitch) Rz(roll), the order the server stores.
    return new Quaternion().setFromEuler(new Euler(box.pitch ?? 0, box.yaw, box.roll ?? 0, 'YXZ'));
}

export const centreOf = (box: Box3D): Vector3 => new Vector3(box.cx, box.cy, box.cz);
