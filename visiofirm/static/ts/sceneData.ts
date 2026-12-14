/**
 * A converted 3D scene, streamed from the server and read in place.
 *
 * The layout is `visiofirm/services/scenes.py`'s: a 112-byte header, the
 * preview level, the rest of the points, then a mesh's triangles. Every
 * section starts on a 4-byte boundary, so each is a typed-array view of the
 * one buffer the bytes arrive in: nothing is parsed or copied, and the
 * preview is drawn as soon as its last byte is in.
 */

import { api } from './api.js';

const MAGIC = 'VFSC';
const VERSION = 2;
const HEADER_BYTES = 112;
const FLAG_COLOUR = 1;
const FLAG_INTENSITY = 2;

export type Vec3 = [number, number, number];

export interface SceneHeader {
    points: number;
    previewPoints: number;
    faces: number;
    colour: boolean;
    intensity: boolean;
    boundsMin: Vec3;
    boundsMax: Vec3;
}

/** One level of points: positions, and colour and intensity when the file had them. */
export interface SceneLevel {
    count: number;
    positions: Float32Array;
    colours: Uint8Array | null;
    intensity: Uint8Array | null;
}

export interface ScenePayload {
    header: SceneHeader;
    preview: SceneLevel;
    /** Null until the whole file has arrived. */
    rest: SceneLevel | null;
    /** A mesh's triangles, as indices into the preview's points then the rest's. */
    faces: Uint32Array | null;
}

function readHeader(bytes: Uint8Array): SceneHeader {
    const view = new DataView(bytes.buffer, bytes.byteOffset, HEADER_BYTES);
    const magic = String.fromCharCode(...bytes.subarray(0, 4));
    if (magic !== MAGIC) throw new Error(`Not a VisioFirm scene: ${magic}`);
    const version = view.getUint32(4, true);
    if (version !== VERSION) throw new Error(`Unsupported scene version ${version}`);
    const flags = view.getUint32(20, true);
    const vector = (offset: number): Vec3 => [
        view.getFloat32(offset, true), view.getFloat32(offset + 4, true), view.getFloat32(offset + 8, true),
    ];
    return {
        points: view.getUint32(8, true),
        previewPoints: view.getUint32(12, true),
        faces: view.getUint32(16, true),
        colour: (flags & FLAG_COLOUR) !== 0,
        intensity: (flags & FLAG_INTENSITY) !== 0,
        boundsMin: vector(84),
        boundsMax: vector(96),
    };
}

function levelBytes(header: SceneHeader, count: number): number {
    const bytes = count * (12 + (header.colour ? 3 : 0) + (header.intensity ? 1 : 0));
    return bytes + (-bytes & 3);
}

function previewEnd(header: SceneHeader): number {
    return HEADER_BYTES + levelBytes(header, header.previewPoints);
}

function totalBytes(header: SceneHeader): number {
    return previewEnd(header) + levelBytes(header, header.points - header.previewPoints) + header.faces * 12;
}

function level(buffer: ArrayBufferLike, header: SceneHeader, offset: number, count: number): SceneLevel {
    const positions = new Float32Array(buffer, offset, count * 3);
    let at = offset + count * 12;
    const colours = header.colour ? new Uint8Array(buffer, at, count * 3) : null;
    if (header.colour) at += count * 3;
    const intensity = header.intensity ? new Uint8Array(buffer, at, count) : null;
    return { count, positions, colours, intensity };
}

/**
 * One scene's download, which a viewer can pick up while it is under way.
 *
 * A prefetch is just a stream nobody is watching yet: when its scene is
 * opened, the viewer attaches its callbacks and is told where it has got to.
 */
export class SceneStream {
    /** Bytes in so far, out of the scene's whole size. */
    onProgress: (loaded: number, total: number) => void = () => {};
    /** Called once, when the preview level is complete. */
    onPreview: (scene: ScenePayload) => void = () => {};
    /** The preview, once it has arrived. */
    previewed: ScenePayload | null = null;
    loaded = 0;
    total = 0;
    readonly done: Promise<ScenePayload>;
    private readonly controller = new AbortController();

    constructor(readonly url: string) {
        this.done = this.read();
        // A prefetch nobody opens is not an error worth a console line.
        this.done.catch(() => {});
    }

    abort(): void {
        this.controller.abort();
    }

    private async read(): Promise<ScenePayload> {
        const response = await api.scenes.stream(this.url, this.controller.signal);
        if (!response.body) throw new Error('The scene came back empty');
        const reader = response.body.getReader();
        // The header says how large the whole scene is, so the buffer is
        // allocated once, when its first 112 bytes are in.
        const head: Uint8Array[] = [];
        let header: SceneHeader | null = null;
        let bytes: Uint8Array | null = null;
        for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            if (!bytes) {
                head.push(value);
                const arrived = head.reduce((sum, part) => sum + part.length, 0);
                if (arrived < HEADER_BYTES) continue;
                const first = new Uint8Array(arrived);
                head.reduce((at, part) => { first.set(part, at); return at + part.length; }, 0);
                header = readHeader(first);
                this.total = totalBytes(header);
                if (arrived > this.total) throw new Error('The scene is longer than its header says');
                bytes = new Uint8Array(this.total);
                bytes.set(first);
                this.loaded = arrived;
            } else {
                if (this.loaded + value.length > this.total) throw new Error('The scene is longer than its header says');
                bytes.set(value, this.loaded);
                this.loaded += value.length;
            }
            this.onProgress(this.loaded, this.total);
            if (!this.previewed && this.loaded >= previewEnd(header)) {
                this.previewed = {
                    header, preview: level(bytes.buffer, header, HEADER_BYTES, header.previewPoints),
                    rest: null, faces: null,
                };
                this.onPreview(this.previewed);
            }
        }
        if (!bytes || this.loaded !== this.total) throw new Error('The scene ended early');
        const restStart = previewEnd(header);
        const restCount = header.points - header.previewPoints;
        const facesStart = restStart + levelBytes(header, restCount);
        return {
            header,
            preview: this.previewed.preview,
            rest: level(bytes.buffer, header, restStart, restCount),
            faces: header.faces ? new Uint32Array(bytes.buffer, facesStart, header.faces * 3) : null,
        };
    }
}

/**
 * The scene on screen and the one after it, and nothing else.
 *
 * A scene is tens of megabytes; holding every one visited would grow the
 * tab without limit, so opening one lets go of all but it and the prefetch.
 */
export class SceneCache {
    private streams = new Map<string, SceneStream>();

    /** The stream for `url`, already under way if it was prefetched. */
    open(url: string, keep: string | null = null): SceneStream {
        const stream = this.streams.get(url) ?? new SceneStream(url);
        for (const [other, old] of this.streams) {
            if (other !== url && other !== keep) {
                old.abort();
                this.streams.delete(other);
            }
        }
        this.streams.set(url, stream);
        return stream;
    }

    /** Start on `url` in the background, keeping `current`. */
    prefetch(url: string, current: string | null): void {
        this.open(url, current);
    }
}
