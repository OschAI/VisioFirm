/** An item's field values, and a video's events and segments. */
import type { JsonValue } from './base.js';

export interface TimestampedEvent {
    id: number;
    task: string;
    kind: 'event' | 'segment';
    label: string;
    frame: number;
    end_frame?: number | null;
    seconds?: number;
    end_seconds?: number | null;
    values: Record<string, JsonValue>;
    schema_version?: number;
    origin?: string | null;
    confidence?: number | null;
    run_id?: string | null;
}

export interface TimelineItemIn {
    task?: string | null;
    label: string;
    frame: number;
    end_frame?: number | null;
    values?: Record<string, JsonValue>;
    confidence?: number | null;
    origin?: string | null;
    run_id?: string | null;
}

export interface ValidationIssue {
    severity: 'blocking' | 'warning';
    code: string;
    message: string;
    field?: string | null;
    task?: string | null;
    label?: string | null;
}

export interface ItemResponseOut {
    item_id: number;
    kind: 'image' | 'video';
    set_id: number;
    values: Record<string, JsonValue>;
    fields: Record<string, JsonValue>;
    events: TimestampedEvent[];
    segments: TimestampedEvent[];
    schema_version: number;
    current_schema_version: number;
    etag: string | null;
    origin: string | null;
    confidence: number | null;
    run_id: string | null;
    updated_at: string | null;
    meta: Record<string, JsonValue>;
    validation: ValidationIssue[];
}

export interface ItemResponseSave {
    values?: Record<string, JsonValue>;
    events?: TimelineItemIn[];
    segments?: TimelineItemIn[];
    schema_version?: number | null;
    origin?: string | null;
    confidence?: number | null;
    run_id?: string | null;
}

export interface ResponseValidation {
    valid: boolean;
    schema_version: number;
    issues: ValidationIssue[];
}
