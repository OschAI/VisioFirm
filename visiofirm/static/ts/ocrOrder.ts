import type { Annotation, TextMeta } from './types.js';

/** OCR text region helpers shared by the canvas, the text panel and compare. */

export const DEFAULT_TEXT_META: TextMeta = {
    language: 'en', script: 'printed', legibility: 'legible', granularity: 'line',
};

export function textMetaOf(annotation: Annotation): TextMeta {
    return { ...DEFAULT_TEXT_META, ...(annotation.textMeta ?? {}) };
}

/** The recognition confidence: the proposal's, or the text's kept after acceptance. */
export function confidenceOf(annotation: Annotation): number | null {
    if (annotation.textMeta?.confidence !== undefined && annotation.textMeta.confidence !== null) {
        return annotation.textMeta.confidence;
    }
    return annotation.confidence ?? null;
}

/** Regions in reading order: numbered first, then unnumbered in the order they were drawn. */
export function sortedLines<T extends Annotation>(items: readonly T[]): T[] {
    return [...items].sort((a, b) => {
        const ar = a.readingOrder, br = b.readingOrder;
        if (ar !== undefined && ar !== null && br !== undefined && br !== null) return ar - br;
        if (ar !== undefined && ar !== null) return -1;
        if (br !== undefined && br !== null) return 1;
        return (a.id ?? 0) - (b.id ?? 0);
    });
}

/** The 1..n badge of a region, matching its row number in the panel, or null when not listed. */
export function lineNumber(annotation: Annotation, lines: readonly Annotation[]): number | null {
    const index = sortedLines(lines).indexOf(annotation);
    return index >= 0 ? index + 1 : null;
}
