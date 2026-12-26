/** A photograph's point cloud, as the server packs it (`visiofirm/services/depth/clouds.py`). */
import type { Camera } from '../core/types.js';

export interface CloudData {
    points: Float32Array;
    colours: Uint8Array;
    camera: Pick<Camera, 'fx' | 'fy' | 'cx' | 'cy'>;
    count: number;
    /** 3x3, row-major: the turn that stands the view on the floor the photograph shows. */
    rotation: number[];
}

/** Bytes before a packed cloud's points. */
const CLOUD_HEADER = 64;

/**
 * Decode the server's packed cloud: a 64-byte header -- the camera, then the
 * turn that levels the view -- then `count` XYZ triples as float32, then
 * `count` RGB triples as bytes.
 */
export function decodeCloud(buffer: ArrayBuffer): CloudData {
    const header = new DataView(buffer, 0, CLOUD_HEADER);
    const magic = String.fromCharCode(
        header.getUint8(0), header.getUint8(1), header.getUint8(2), header.getUint8(3),
    );
    if (magic !== 'VFPC') throw new Error(`Not a point cloud payload: ${magic}`);
    const version = header.getUint32(4, true);
    if (version !== 2) throw new Error(`Unsupported point cloud version ${version}`);

    const count = header.getUint32(8, true);
    const positionBytes = count * 3 * 4;
    return {
        count,
        points: new Float32Array(buffer, CLOUD_HEADER, count * 3),
        colours: new Uint8Array(buffer, CLOUD_HEADER + positionBytes, count * 3),
        rotation: Array.from(new Float32Array(buffer, 28, 9)),
        camera: {
            fx: header.getFloat32(12, true),
            fy: header.getFloat32(16, true),
            cx: header.getFloat32(20, true),
            cy: header.getFloat32(24, true),
        },
    };
}
