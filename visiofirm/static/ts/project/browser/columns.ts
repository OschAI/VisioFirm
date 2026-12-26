import { relativeTime } from '../../core/relativeTime.js';
import { readConfig } from '../../core/dom.js';
import { displayColumnValue, resolveFormat } from '../../ui/fields/schema.js';
import type { AppConfig, AttributeDef, ColumnDoc, ImageStatus, ImageSummary, Stage, TaskHolder } from '../../core/types.js';
import { setTip } from '../../ui/tooltip.js';

/**
 * The image browser's columns.
 *
 * One list drives both layouts: the list shows each shown column as a column,
 * in order; a card shows the same fields, in the same order, under its
 * thumbnail. A person picks and orders them once per project.
 */

export interface GridColumn {
    key: string;
    label: string;
    /** The column's track in the list's CSS grid. */
    width: string;
    /** On a card, a field that takes a line of its own rather than sharing one. */
    wide: boolean;
    /** On a card, which has no header, what a bare number counts: "objects". */
    unit?: string;
    /** Shown until a person chooses otherwise. */
    shown: boolean;
    /** Always shown; the menu lists it but cannot hide it. */
    locked: boolean;
    /** Write the value into a cell; return false when there is nothing to show. */
    fill(cell: HTMLElement, image: ImageSummary, index: number): boolean;
    /** A project-defined custom column (not a built-in). */
    custom?: boolean;
    /** The custom column's definition, for sorting, filtering and editing. */
    defn?: ColumnDoc;
    /** Its display format (custom columns). */
    format?: string;
}

export const STATUS_LABEL: Record<ImageStatus, string> = {
    done: 'Annotated',
    pre_annotated: 'With suggestions',
    unannotated: 'Not annotated',
};

export const STAGE_LABEL: Record<Stage, string> = {
    new: 'New',
    in_progress: 'In progress',
    submitted: 'Submitted',
    in_review: 'In review',
    rework: 'Rework',
    done: 'Done',
};

/** The editor's config; other pages that reuse the built-in column keys have no #app-config. */
function appConfig(): AppConfig {
    try {
        return readConfig<AppConfig>();
    } catch {
        return { media: 'image', tasks: [], projectName: '', projectTitle: '' };
    }
}

const CONFIG = appConfig();
/** The project whose images are shown. */
export const PROJECT = CONFIG.projectName;
/** A shared project: its stage, assignees and claims are shown until a person chooses otherwise. */
const TEAM = CONFIG.workflow === true;
/** A project with an OCR task shows the image's transcription column by default. */
const OCR = (CONFIG.tasks ?? []).some((task) => task.type === 'text_region');

export function statusOf(image: ImageSummary): ImageStatus {
    if (image.annotated || image.reviewed) return 'done';
    return image.predicted ? 'pre_annotated' : 'unannotated';
}

function text(cell: HTMLElement, value: string | null): boolean {
    cell.textContent = value ?? '';
    return Boolean(value);
}

/** A number, with its unit on a card: `noun` for one, and with an s for others. */
function count(cell: HTMLElement, value: number, noun?: string): boolean {
    if (noun && cell.dataset.unit) cell.dataset.unit = value === 1 ? noun : `${noun}s`;
    cell.textContent = value ? value.toLocaleString() : '';
    return value > 0;
}

/** "model:yolo11n" reads as "yolo11n", an agent session as "agent". */
export function preAnnotatorName(origin: string): string {
    const [kind, name] = origin.split(':', 2);
    if (kind === 'agent') return 'agent';
    return name || kind;
}

/** Labels as chips; ``modifiers`` gives each its own extra classes. */
function chips(cell: HTMLElement, labels: string[], modifiers: (index: number) => string[] = () => []): boolean {
    cell.replaceChildren(...labels.map((label, index) => {
        const chip = document.createElement('span');
        chip.classList.add('vb-chip', ...modifiers(index));
        chip.textContent = label;
        return chip;
    }));
    return labels.length > 0;
}

/** "You", or someone's first name. */
export function holderName(holder: TaskHolder): string {
    return holder.user_id === CONFIG.userId ? 'You' : holder.name.split(' ')[0];
}

/** The people on an image, as chips: who it is assigned to (to review, in purple), or who has it open. */
function people(cell: HTMLElement, holders: TaskHolder[], editing: boolean): boolean {
    return chips(cell, holders.map(holderName), (index) => [
        'wf-person',
        ...(editing ? ['wf-person--editing'] : []),
        ...(holders[index].kind === 'review' ? ['wf-person--review'] : []),
    ]);
}

/** A share as a figure and a bar, red to green; empty until two passes are in. */
function agreement(cell: HTMLElement, value: number | null): boolean {
    if (value === null) return text(cell, null);
    const bar = document.createElement('b');
    bar.style.width = `${Math.round(value * 100)}%`;
    bar.style.background = `hsl(${Math.round(value * 120)} 65% 45%)`;
    const track = document.createElement('i');
    track.append(bar);
    const figure = document.createElement('span');
    figure.className = 'vb-agree';
    figure.append(track, `${Math.round(value * 100)}%`);
    cell.replaceChildren(figure);
    return true;
}

export const COLUMNS: GridColumn[] = [
    {
        key: 'index', label: '#', width: '56px', wide: false, shown: true, locked: false,
        fill: (cell, _image, index) => text(cell, String(index + 1)),
    },
    {
        key: 'thumbnail', label: 'Image', width: '68px', wide: false, shown: true, locked: true,
        fill: () => true,
    },
    {
        key: 'filename', label: 'Filename', width: 'minmax(160px, 1.4fr)', wide: true, shown: true, locked: true,
        fill: (cell, image) => text(cell, image.filename),
    },
    {
        key: 'status', label: 'Status', width: '120px', wide: false, shown: true, locked: false,
        fill: (cell, image) => {
            const status = statusOf(image);
            cell.dataset.status = status;
            return text(cell, STATUS_LABEL[status]);
        },
    },
    {
        key: 'stage', label: 'Stage', width: '110px', wide: false, shown: TEAM, locked: false,
        fill: (cell, image) => {
            cell.dataset.stage = image.stage;
            return text(cell, STAGE_LABEL[image.stage]);
        },
    },
    {
        key: 'assignees', label: 'Assignee', width: '120px', wide: true, shown: TEAM, locked: false,
        fill: (cell, image) => people(cell, image.assignees, false),
    },
    {
        key: 'claims', label: 'Editing', width: '110px', wide: true, shown: TEAM, locked: false,
        fill: (cell, image) => people(cell, image.claims, true),
    },
    {
        key: 'annotators', label: 'Annotators', width: '130px', wide: true, shown: true, locked: false,
        fill: (cell, image) => {
            cell.replaceChildren(...image.annotators.map((person) => {
                const badge = document.createElement('span');
                badge.className = `vb-annotator vb-annotator--${person.status}`;
                badge.textContent = person.initials ?? '?';
                setTip(badge, person.status === 'submitted' ? 'Submitted' : 'In progress');
                return badge;
            }));
            return image.annotators.length > 0;
        },
    },
    {
        key: 'pre_annotator', label: 'Pre-annotator', width: '150px', wide: true, shown: true, locked: false,
        fill: (cell, image) => {
            // Cells are reused as the grid scrolls: the tip follows the image shown.
            setTip(cell, image.pre_annotator ?? '');
            if (!image.pre_annotator) return text(cell, null);
            const pending = image.predictions ? ` · ${image.predictions}` : '';
            return text(cell, `${preAnnotatorName(image.pre_annotator)}${pending}`);
        },
    },
    {
        key: 'agreement', label: 'Agreement', width: '120px', wide: false, shown: true, locked: false,
        fill: (cell, image) => agreement(cell, image.agreement),
    },
    {
        key: 'agreement_ai', label: 'Agreement incl. AI', width: '150px', wide: false, unit: 'incl. AI',
        shown: false, locked: false,
        fill: (cell, image) => agreement(cell, image.agreement_ai),
    },
    {
        key: 'objects', label: 'Objects', width: '80px', wide: false, unit: 'objects', shown: true, locked: false,
        fill: (cell, image) => count(cell, image.objects, 'object'),
    },
    {
        key: 'classes', label: 'Classes', width: 'minmax(140px, 1fr)', wide: true, shown: true, locked: false,
        fill: (cell, image) => chips(cell, image.classes),
    },
    {
        key: 'text', label: 'Text', width: 'minmax(200px, 1.6fr)', wide: true, shown: OCR, locked: false,
        fill: (cell, image) => text(cell, image.transcription ?? null),
    },
    {
        key: 'predictions', label: 'Suggestions', width: '96px', wide: false, unit: 'suggestions', shown: false, locked: false,
        fill: (cell, image) => count(cell, image.predictions, 'suggestion'),
    },
    {
        key: 'max_confidence', label: 'Max confidence', width: '116px', wide: false, unit: 'max conf.', shown: false, locked: false,
        fill: (cell, image) => text(cell, image.max_confidence === null ? null : image.max_confidence.toFixed(2)),
    },
    {
        key: 'issues', label: 'Issues', width: '72px', wide: false, unit: 'issues', shown: TEAM, locked: false,
        fill: (cell, image) => count(cell, image.open_issues, 'issue'),
    },
    {
        key: 'comments', label: 'Comments', width: '96px', wide: false, unit: 'open', shown: true, locked: false,
        fill: (cell, image) => count(cell, image.open_comments),
    },
    {
        key: 'reviewer', label: 'Reviewer', width: '90px', wide: false, shown: true, locked: false,
        fill: (cell, image) => text(cell, image.annotator),
    },
    {
        key: 'updated', label: 'Updated', width: '110px', wide: false, shown: false, locked: false,
        fill: (cell, image) => text(cell, image.updated_at ? relativeTime(image.updated_at) : null),
    },
    {
        key: 'size', label: 'Size', width: '96px', wide: false, shown: false, locked: false,
        fill: (cell, image) => text(cell, `${image.width}×${image.height}`),
    },
];

/** Keys reserved by the built-in columns; custom columns may not take them. */
export const BUILTIN_KEYS: ReadonlySet<string> = new Set(COLUMNS.map((column) => column.key));

/** The project's custom columns, rebuilt when the schema loads. */
let CUSTOM: GridColumn[] = [];

function customColumn(defn: ColumnDoc, fields: readonly AttributeDef[]): GridColumn {
    const format = defn.format ?? resolveFormat(defn, fields);
    return {
        key: defn.key,
        label: defn.name || defn.key,
        width: 'minmax(96px, 1fr)',
        wide: false,
        shown: defn.show_in_grid !== false,
        locked: false,
        custom: true,
        defn,
        format,
        fill(cell: HTMLElement, image) {
            const value = image.columns?.[defn.key];
            return text(cell, displayColumnValue(value, format) || null);
        },
    };
}

/** Replace the custom columns (after GET /schema) and return every column in order. */
export function setCustomColumns(defs: readonly ColumnDoc[], fields: readonly AttributeDef[] = []): GridColumn[] {
    CUSTOM = defs.map((defn) => customColumn(defn, fields));
    return allColumns();
}

/** Every column: the built-ins, then the project's custom columns. */
export function allColumns(): GridColumn[] {
    return [...COLUMNS, ...CUSTOM];
}

export function customColumns(): GridColumn[] {
    return CUSTOM;
}

/** Every column, the shown ones first in their order, then the rest as listed. */
export function menuOrder(shown: GridColumn[]): GridColumn[] {
    return [...shown, ...allColumns().filter((column) => !shown.includes(column))];
}

/**
 * The columns to show, in order, from a saved choice: unknown keys (a column
 * a later release removed) are dropped and locked ones always come back.
 */
export function shownColumns(saved: string[]): GridColumn[] {
    const every = allColumns();
    const byKey = new Map(every.map((column) => [column.key, column]));
    const chosen = saved.length ? saved : every.filter((c) => c.shown).map((c) => c.key);
    const out = chosen.map((key) => byKey.get(key)).filter((c): c is GridColumn => c !== undefined);
    for (const column of every) {
        if (column.locked && !out.includes(column)) out.splice(every.indexOf(column), 0, column);
    }
    return out;
}
