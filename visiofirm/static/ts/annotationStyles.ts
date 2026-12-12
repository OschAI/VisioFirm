import { classColors } from './globals.js';
import { hexToRgba, normalizeHex } from './color.js';
import type { Annotation } from './types.js';

export const RENDER_MODES = ['outline', 'fill', 'outline_fill'] as const;
export type RenderMode = (typeof RENDER_MODES)[number];

/** A class's own settings: only what was changed, the rest comes from ``defaults``. */
export interface ClassStyle {
    stroke_color?: string;
    fill_color?: string;
    stroke_width?: number;
    fill_opacity?: number;
    render_mode?: RenderMode;
    dash?: number[];
}

/** The project's display settings, as saved on the server (``AnnotationStyleConfig``). */
export interface StyleConfig {
    version: 1;
    defaults: { render_mode: RenderMode; stroke_width: number; fill_opacity: number; dash: number[] };
    selected: { stroke_color: string; stroke_width: number };
    preannotation: { fill_opacity: number; dash: number[] };
    classes: Record<string, ClassStyle>;
}

/** A class's style with every setting resolved, for drawing. */
export interface ResolvedStyle {
    renderMode: RenderMode;
    strokeWidth: number;
    fillOpacity: number;
    dash: number[];
    strokeColor: string;
    fillColor: string;
}

const DEFAULT_STYLE_CONFIG: StyleConfig = {
    version: 1,
    defaults: { render_mode: 'outline_fill', stroke_width: 2, fill_opacity: 0.16, dash: [] },
    selected: { stroke_color: '#2563eb', stroke_width: 3 },
    preannotation: { fill_opacity: 0.08, dash: [10, 10] },
    classes: {},
};

let currentStyleConfig = structuredClone(DEFAULT_STYLE_CONFIG);

/** ``value`` if it is a plain object, else an empty one: saved settings are read defensively. */
function record(value: unknown): Record<string, unknown> {
    return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function clampNumber(value: unknown, fallback: number, min: number, max: number): number {
    const num = Number(value);
    return Number.isFinite(num) ? Math.min(max, Math.max(min, num)) : fallback;
}

export function isRenderMode(value: unknown): value is RenderMode {
    return RENDER_MODES.some(mode => mode === value);
}

function normalizeDash(value: unknown): number[] {
    if (!Array.isArray(value)) return [];
    return value.map(Number).filter(part => Number.isFinite(part) && part >= 0);
}

/** The settings a class actually overrides, each checked; unset ones stay unset. */
function normalizeClassStyle(raw: unknown): ClassStyle {
    const style = record(raw);
    const out: ClassStyle = {};
    if (style.stroke_color !== undefined) out.stroke_color = normalizeHex(style.stroke_color);
    if (style.fill_color !== undefined) out.fill_color = normalizeHex(style.fill_color);
    if (style.stroke_width !== undefined) out.stroke_width = clampNumber(style.stroke_width, 2, 1, 24);
    if (style.fill_opacity !== undefined) out.fill_opacity = clampNumber(style.fill_opacity, 0.16, 0, 1);
    if (isRenderMode(style.render_mode)) out.render_mode = style.render_mode;
    if (style.dash !== undefined) out.dash = normalizeDash(style.dash);
    return out;
}

export function getDefaultStyleConfig(): StyleConfig {
    return structuredClone(DEFAULT_STYLE_CONFIG);
}

export function normalizeStyleConfig(rawConfig: unknown, classes: readonly string[] = []): StyleConfig {
    const config = record(rawConfig);
    const defaults = record(config.defaults);
    const selected = record(config.selected);
    const preannotation = record(config.preannotation);
    const overrides = record(config.classes);
    const fallback = DEFAULT_STYLE_CONFIG;
    const preannotationDash = normalizeDash(preannotation.dash);
    return {
        version: 1,
        defaults: {
            render_mode: isRenderMode(defaults.render_mode) ? defaults.render_mode : fallback.defaults.render_mode,
            stroke_width: clampNumber(defaults.stroke_width, fallback.defaults.stroke_width, 1, 24),
            fill_opacity: clampNumber(defaults.fill_opacity, fallback.defaults.fill_opacity, 0, 1),
            dash: normalizeDash(defaults.dash),
        },
        selected: {
            stroke_color: normalizeHex(selected.stroke_color, fallback.selected.stroke_color),
            stroke_width: clampNumber(selected.stroke_width, fallback.selected.stroke_width, 1, 24),
        },
        preannotation: {
            fill_opacity: clampNumber(preannotation.fill_opacity, fallback.preannotation.fill_opacity, 0, 1),
            dash: preannotationDash.length ? preannotationDash : [...fallback.preannotation.dash],
        },
        classes: Object.fromEntries(classes.map(cls => [cls, normalizeClassStyle(overrides[cls])])),
    };
}

export function setCurrentStyleConfig(styleConfig: unknown, classes: readonly string[] = []): void {
    currentStyleConfig = normalizeStyleConfig(styleConfig, classes);
}

export function getCurrentStyleConfig(): StyleConfig {
    return structuredClone(currentStyleConfig);
}

export function getResolvedClassStyle(className: string): ResolvedStyle {
    const classColor = normalizeHex(classColors[className]);
    const defaults = currentStyleConfig.defaults;
    const override = currentStyleConfig.classes[className] ?? {};
    return {
        renderMode: override.render_mode ?? defaults.render_mode,
        strokeWidth: override.stroke_width ?? defaults.stroke_width,
        fillOpacity: override.fill_opacity ?? defaults.fill_opacity,
        dash: override.dash ?? defaults.dash,
        strokeColor: override.stroke_color ?? classColor,
        fillColor: override.fill_color ?? classColor,
    };
}

export function getResolvedAnnotationStyle(
    annotation: Annotation, { selected = false }: { selected?: boolean } = {},
): Omit<ResolvedStyle, 'fillOpacity'> {
    const base = getResolvedClassStyle(annotation.label || '');
    const proposal = Boolean(annotation.isPreannotation);
    const fillOpacity = proposal ? currentStyleConfig.preannotation.fill_opacity : base.fillOpacity;
    return {
        renderMode: base.renderMode,
        strokeColor: base.strokeColor,
        strokeWidth: selected ? currentStyleConfig.selected.stroke_width : base.strokeWidth,
        dash: proposal ? currentStyleConfig.preannotation.dash : base.dash,
        fillColor: hexToRgba(base.fillColor, fillOpacity),
    };
}
