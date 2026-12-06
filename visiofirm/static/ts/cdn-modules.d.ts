/**
 * transformers.js is fetched straight from a CDN by the SAM worker, so there
 * is no local package to resolve types from. Declaring the module keeps the
 * rest of the file type-checked instead of silencing it with a blanket
 * @ts-expect-error.
 */
declare module 'https://cdn.jsdelivr.net/npm/@huggingface/transformers/dist/transformers.min.js' {
    /** Only the knobs the worker actually sets are declared. */
    export const env: {
        backends: {
            onnx: {
                wasm: { numThreads: number; simd: boolean; proxy: boolean };
            };
        };
        [key: string]: unknown;
    };
    export const SamModel: { from_pretrained(id: string, options?: unknown): Promise<any> };
    export const AutoProcessor: { from_pretrained(id: string): Promise<any> };
    export class RawImage {
        constructor(data: Uint8ClampedArray, width: number, height: number, channels: number);
        static read(input: unknown): Promise<RawImage>;
    }
    export class Tensor {
        constructor(type: string, data: unknown, dims: number[]);
    }
}

/**
 * WebGPU is still behind `@webgpu/types`, which VisioFirm does not install for
 * one optional feature detection. The worker only asks whether an adapter can
 * be had, so that much is declared here.
 */
interface GPUAdapter { readonly __brand: 'GPUAdapter' }

interface GPU {
    requestAdapter(options?: { powerPreference?: 'low-power' | 'high-performance' }): Promise<GPUAdapter | null>;
}

interface Navigator {
    readonly gpu?: GPU;
}

interface WorkerNavigator {
    readonly gpu?: GPU;
}
