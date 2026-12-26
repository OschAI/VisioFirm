/**
 * A converted 3D scene, streamed from the server and read in place.
 *
 * The layout is `visiofirm/services/scenes/stored.py`'s: a 112-byte header, the
 * preview level, the rest of the points, then a mesh's triangles. Every
 * section starts on a 4-byte boundary, so each is a typed-array view of the
 * one buffer the bytes arrive in: nothing is parsed or copied, and the
 * preview is drawn as soon as its last byte is in.
 */

import { api } from '../core/api.js';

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

/** A scene's bytes as they come in: the header says how many, so the buffer is allocated once, when that is in. */
class Arrival {
    readonly total: number;
    loaded = 0;
    private readonly header: SceneHeader;
    private readonly bytes: Uint8Array;

    /** `first` holds the header at least. */
    constructor(first: Uint8Array) {
        this.header = readHeader(first);
        this.total = totalBytes(this.header);
        this.bytes = new Uint8Array(this.total);
        this.add(first);
    }

    add(part: Uint8Array): void {
        if (this.loaded + part.length > this.total) throw new Error('The scene is longer than its header says');
        this.bytes.set(part, this.loaded);
        this.loaded += part.length;
    }

    get previewIsIn(): boolean {
        return this.loaded >= previewEnd(this.header);
    }

    preview(): ScenePayload {
        const { header, bytes } = this;
        return { header, preview: level(bytes.buffer, header, HEADER_BYTES, header.previewPoints), rest: null, faces: null };
    }

    whole(): ScenePayload {
        const { header, bytes } = this;
        const restStart = previewEnd(header);
        const restCount = header.points - header.previewPoints;
        const facesStart = restStart + levelBytes(header, restCount);
        return {
            ...this.preview(),
            rest: level(bytes.buffer, header, restStart, restCount),
            faces: header.faces ? new Uint32Array(bytes.buffer, facesStart, header.faces * 3) : null,
        };
    }
}

function joined(a: Uint8Array, b: Uint8Array): Uint8Array<ArrayBuffer> {
    const both = new Uint8Array(a.length + b.length);
    both.set(a);
    both.set(b, a.length);
    return both;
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
        let head = new Uint8Array(0);
        let scene: Arrival | null = null;
        for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            if (scene) {
                scene.add(value);
            } else {
                head = joined(head, value);
                if (head.length < HEADER_BYTES) continue;
                scene = new Arrival(head);
                this.total = scene.total;
            }
            this.loaded = scene.loaded;
            this.onProgress(this.loaded, this.total);
            if (!this.previewed && scene.previewIsIn) {
                this.previewed = scene.preview();
                this.onPreview(this.previewed);
            }
        }
        if (!scene || scene.loaded !== scene.total) throw new Error('The scene ended early');
        return scene.whole();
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
