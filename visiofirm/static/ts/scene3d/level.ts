/** Which way is up: how a cloud or scene is levelled on its floor, and a box's angles on that level. */
import { Euler, Matrix4, Quaternion, Vector3 } from 'three';
import type { Box3D } from '../core/types.js';
import { orientation } from './boxInSpace.js';
import type { Vec3 } from './sceneFile.js';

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

export class Level {
    /** Down, in the frame the points are drawn in: towards the floor the cloud or scene stands on. */
    readonly down = new Vector3(0, 1, 0);
    readonly forward = new Vector3(0, 0, 1);
    /** The turn from the frame the points are drawn in to the level one; null until something is shown. */
    private turn: Quaternion | null = null;

    set(rotation: SceneFrame['rotation']): void {
        const [a, b, c, d, e, f, g, h, i] = rotation;
        this.turn = new Quaternion().setFromRotationMatrix(new Matrix4().set(a, b, c, 0, d, e, f, 0, g, h, i, 0, 0, 0, 0, 1));
        // The levelled frame's +y and +z, in the file's.
        this.down.set(d, e, f);
        this.forward.set(g, h, i);
    }

    up(): Vector3 {
        return this.down.clone().multiplyScalar(-1);
    }

    /** A box's yaw, pitch and roll on the scene's level, yaw being about its up. */
    angles(box: Box3D): BoxAngles {
        if (!this.turn) return { yaw: box.yaw, pitch: box.pitch ?? 0, roll: box.roll ?? 0 };
        const turned = new Euler().setFromQuaternion(orientation(box).premultiply(this.turn), 'YXZ');
        return { yaw: turned.y, pitch: turned.x, roll: turned.z };
    }

    /** `box` turned to these angles on the scene's level, and stored back in its file's frame. */
    withAngles(box: Box3D, angles: BoxAngles): Box3D {
        if (!this.turn) return { ...box, ...angles };
        const levelled = new Quaternion().setFromEuler(new Euler(angles.pitch, angles.yaw, angles.roll, 'YXZ'));
        const turned = new Euler().setFromQuaternion(levelled.premultiply(this.turn.clone().invert()), 'YXZ');
        return { ...box, yaw: turned.y, pitch: turned.x, roll: turned.z };
    }
}
