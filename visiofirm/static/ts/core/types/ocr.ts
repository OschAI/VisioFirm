/** Text regions: transcriptions, engines and search. */

/** OCR text metadata carried by a text region. */
export type TextScript = 'printed' | 'handwritten';
export type Legibility = 'legible' | 'partly' | 'illegible';
export type Granularity = 'word' | 'line' | 'block';

export interface TextMeta {
    language: string;
    script: TextScript;
    legibility: Legibility;
    granularity: Granularity;
    /** The OCR model's confidence in the transcription; kept once accepted. */
    confidence?: number | null;
}

/** A local OCR engine listed by GET /models. */
export interface OcrEngineInfo {
    name: string;
    label: string;
    licence: string;
    runtime: string;
    description: string;
    available: boolean;
    missing: string[];
    default: boolean;
}

export interface OcrRegionIn {
    bbox?: [number, number, number, number];
    polygon?: number[];
    rotation?: number;
}

export interface OcrRegionOut {
    bbox: [number, number, number, number];
    polygon: number[];
    rotation: number;
    text: string;
    confidence: number | null;
    text_meta: TextMeta;
}

export interface OcrResult {
    image: string;
    engine: string;
    text: string;
    regions: OcrRegionOut[];
}
