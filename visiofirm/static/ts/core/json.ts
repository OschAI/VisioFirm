/** What a value that came from elsewhere is: a setting, an answer of the server, a widget's value. */
import type { JsonValue } from './types.js';

export function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/** Whether a value can be sent and stored as it is. */
export function isJson(value: unknown): value is JsonValue {
    if (Array.isArray(value)) return value.every(isJson);
    if (isRecord(value)) return Object.values(value).every(isJson);
    return value === null || ['string', 'number', 'boolean'].includes(typeof value);
}

/** A list of strings, or an empty one. */
export function strings(value: unknown): string[] {
    return Array.isArray(value) ? value.filter((entry): entry is string => typeof entry === 'string') : [];
}

/** Object keys in one order, and nothing for what is not set: the server drops such values, and answers with an order of its own. */
const plain = (_key: string, value: unknown): unknown => {
    if (!isRecord(value)) return value;
    const entries = Object.entries(value).filter(([, each]) => each !== null && each !== undefined).sort(([a], [b]) => (a < b ? -1 : 1));
    return entries.length ? Object.fromEntries(entries) : undefined;
};

/** The same text for the same value, sent or answered. */
export const plainText = (value: unknown): string => JSON.stringify(value, plain) ?? '';

/** The entries of `values` that hold something. */
export function jsonValues(values: Record<string, unknown> | undefined): Record<string, JsonValue> {
    const out: Record<string, JsonValue> = {};
    for (const [key, value] of Object.entries(values ?? {})) if (isJson(value)) out[key] = value;
    return out;
}
