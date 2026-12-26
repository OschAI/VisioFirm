/** The project.json document, its columns, versions and templates. */
import type { JsonValue, Media } from './base.js';
import type { Skeleton } from './classes.js';
import type { AttributeDef } from './fields.js';

export type ColumnFormat =
    | 'text' | 'number' | 'percent' | 'ratio' | 'date' | 'datetime' | 'choice' | 'boolean' | 'badge';

export type AggregateOp = 'count' | 'mean' | 'sum' | 'min' | 'max' | 'ratio' | 'text_ratio' | 'text_count';
export type PredictionStat = 'max_confidence' | 'mean_confidence' | 'min_confidence' | 'count';
export interface FieldColumnSource { type: 'field'; field: string }
export interface MetaColumnSource { type: 'meta'; meta: string }
export interface CountColumnSource { type: 'count'; task: string; cls?: string | null }
export interface AgreementColumnSource { type: 'agreement'; task?: string | null; field?: string | null }

export interface AggregateColumnSource {
    type: 'aggregate';
    task: string;
    cls?: string | null;
    field?: string | null;
    op: AggregateOp;
}

export interface PredictionColumnSource { type: 'prediction'; task: string; stat: PredictionStat; run_id?: string | null }

export type ColumnSource =
    | FieldColumnSource | MetaColumnSource | CountColumnSource
    | AgreementColumnSource | AggregateColumnSource | PredictionColumnSource;

export interface ColumnDoc {
    key: string;
    name: string;
    source: ColumnSource;
    format?: ColumnFormat | null;
    position?: number | null;
    sortable?: boolean;
    filterable?: boolean;
    show_in_grid?: boolean;
    show_in_editor?: boolean;
}

export interface ColumnValueOut {
    num: number | null;
    text: string | null;
}

export interface ClassDoc {
    name: string;
    attributes: AttributeDef[];
    skeleton?: Skeleton | null;
    /** The key that picks the class in the editor. */
    hotkey?: string | null;
}

export interface TaskDoc {
    key: string;
    name?: string | null;
    type: string;
    config?: Record<string, JsonValue>;
    classes: ClassDoc[];
    archived?: boolean;
    position?: number | null;
    agreement_weight?: number;
}

export interface ProjectSchemaDocument {
    version?: number;
    media?: Media | null;
    setup_type?: string | null;
    tasks: TaskDoc[];
    fields: AttributeDef[];
    columns: ColumnDoc[];
    field_weights?: Record<string, number>;
}

export interface SchemaImpact {
    kind: string;
    name: string;
    task?: string | null;
    field?: string | null;
    option?: string | null;
    affected: number;
    message: string;
}

export interface SchemaApplyResult {
    applied: boolean;
    dry_run: boolean;
    requires_confirmation: boolean;
    schema_version: number;
    document: ProjectSchemaDocument;
    impact: SchemaImpact[];
    recompute_job_id: string | null;
}

export interface SchemaUpdate {
    document: ProjectSchemaDocument;
    dry_run?: boolean;
    confirm?: boolean;
    strategy?: 'archive' | 'map';
    note?: string | null;
}

export interface SchemaVersionOut {
    version: number;
    created_at: string | null;
    created_by: number | null;
    note: string | null;
    current: boolean;
    tasks: number;
    fields: number;
    columns: number;
}

export interface TemplateInfo {
    key: string;
    name: string;
    description: string;
    media: Media;
    builtin: boolean;
    document: ProjectSchemaDocument;
    created_at: string | null;
}

export interface TemplateCreate {
    name: string;
    description?: string;
    key?: string;
    project?: string;
    document?: ProjectSchemaDocument;
}
