/** What the server can run, and on which device. */
import type { OcrEngineInfo } from './ocr.js';

/** The kind of GPU a server has: NVIDIA's or Apple's. */
export type Gpu = 'cuda' | 'mps';

export interface DeviceInfo {
    device: string;
    cuda_available: boolean;
    gpu: Gpu | null;
    inference_installed: boolean;
    workers: number | null;
}

export interface BackendInfo {
    name: string;
    available: boolean;
    description: string;
    missing: string[];
}

export interface ModelCatalog {
    segmenters: BackendInfo[];
    detectors: Record<string, string[]>;
    open_vocabulary: string[];
    ocr?: OcrEngineInfo[];
    device: string;
    /** How many workers run the jobs; 0: nobody does now; null: the server itself. */
    workers: number | null;
}
