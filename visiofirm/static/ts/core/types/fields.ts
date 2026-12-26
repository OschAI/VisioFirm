/** The definition of a field: a class's attribute or an item's own. */
import type { JsonValue } from './base.js';

export type AttributeType =
    | 'select' | 'choice' | 'multi' | 'bool' | 'boolean'
    | 'number' | 'count' | 'rating' | 'text' | 'date' | 'datetime';

/** Show a field only when another field has one of the values given (one level). */
export interface ShowIf {
    field: string;
    equals?: JsonValue;
    in?: JsonValue[];
}

/** A count field derived from a video's event task. */
export interface DeriveEvents {
    task: string;
    mode: 'must_match' | 'suggest';
}

/** One attribute a class asks for, or an item field (project.json `fields`). */
export interface AttributeDef {
    key: string;
    type: AttributeType;
    options?: string[];
    default?: unknown;
    required?: boolean;
    scope?: 'track' | 'frame';
    hotkey?: string | null;
    description?: string | null;
    min?: number | null;
    max?: number | null;
    pattern?: string | null;
    tolerance?: number | null;
    show_if?: ShowIf | null;
    group?: string | null;
    default_from?: string | null;
    derive?: DeriveEvents | null;
}
