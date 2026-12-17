/** Setting a field from the keyboard: what its hotkey does, and what a digit picks. */
import type { AttributeDef } from '../types.js';

export interface Choice {
    label: string;
    value: string | number;
}

const MAX_CHOICES = 9;

/** A field's hotkey as a key press is spelled: the bare digit of a class attribute is Alt with it. */
export function hotkeyOf(defn: AttributeDef): string | null {
    const key = defn.hotkey?.toLowerCase();
    if (!key) return null;
    return key.includes('+') ? key : `alt+${key}`;
}

function scale(defn: AttributeDef): [number, number] {
    return [Math.floor(defn.min ?? 1), Math.floor(defn.max ?? 5)];
}

/** One press of a field's hotkey: a yes or no turns, a choice or a rating moves on, a number goes up. */
export function nextValue(defn: AttributeDef, current: unknown): string | string[] | number | boolean | undefined {
    const options = defn.options ?? [];
    switch (defn.type) {
        case 'bool':
        case 'boolean':
            return (current ?? defn.default) !== true;
        case 'select':
        case 'choice':
            return options.length
                ? options[(typeof current === 'string' ? options.indexOf(current) + 1 : 0) % options.length] : undefined;
        case 'multi': {
            const chosen = Array.isArray(current) ? current as string[] : [];
            const next = options.find((option) => !chosen.includes(option));
            return next === undefined ? undefined : [...chosen, next];
        }
        case 'rating': {
            const [low, high] = scale(defn);
            return typeof current === 'number' && current < high ? current + 1 : low;
        }
        case 'count':
        case 'number':
            return (typeof current === 'number' ? current : 0) + 1;
        default:
            return undefined;
    }
}

/** What the digits 1 to 9 pick for a field: its first options, or a rating's steps. Empty when it is typed in. */
export function choicesOf(defn: AttributeDef): Choice[] {
    if (defn.type === 'select' || defn.type === 'choice' || defn.type === 'multi') {
        return (defn.options ?? []).slice(0, MAX_CHOICES).map((option) => ({ label: option, value: option }));
    }
    if (defn.type !== 'rating') return [];
    const [low, high] = scale(defn);
    return Array.from({ length: Math.max(0, Math.min(MAX_CHOICES, high - low + 1)) },
                      (_, index) => ({ label: String(low + index), value: low + index }));
}

/** A field's value with a choice made: a multi field gains or loses it, any other becomes it. */
export function withChoice(defn: AttributeDef, current: unknown, { value }: Choice): string | number | string[] {
    if (defn.type !== 'multi') return value;
    const chosen = Array.isArray(current) ? current as string[] : [];
    const option = String(value);
    return chosen.includes(option) ? chosen.filter((entry) => entry !== option) : [...chosen, option];
}
