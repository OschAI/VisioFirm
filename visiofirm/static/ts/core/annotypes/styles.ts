/**
 * How a shape is drawn: the project's annotation layout, then the person's
 * preferences on top.
 *
 * The project owns what each class looks like -- its colour, line width, fill
 * and render mode -- so everyone labelling it sees the same classes the same
 * way. Preferences only scale that: opacity fades the whole shape, thickness
 * multiplies the line width, and the outline style marks predictions. At the
 * default preferences the project's layout is drawn unchanged.
 */

import { hexToRgba, defaultClassColour, inkOn, normalizeHex } from '../colour.js';
import { isRecord } from '../json.js';
import { preferences, type Preferences } from '../preferences.js';
import type { Annotation } from '../types.js';

export const RENDER_MODES = ['outline', 'fill', 'outline_fill'] as const;
export type RenderMode = (typeof RENDER_MODES)[number];

/** A class's own settings: only what was changed, the rest comes from ``defaults``. */
export interface ClassStyle {
    stroke_color?: string;
    fill_color?: string;
    stroke_width?: number;
    fill_opacity?: number;
    render_mode?: RenderMode;
}

/** The project's annotation layout, as saved on the server (``AnnotationStyleConfig``). */
export interface StyleConfig {
    version: 1;
    defaults: { render_mode: RenderMode; stroke_width: number; fill_opacity: number };
    selected: { stroke_width: number };
    preannotation: { fill_opacity: number };
    classes: Record<string, ClassStyle>;
}

/** A class's style with every setting resolved. */
interface ResolvedStyle {
    renderMode: RenderMode;
    strokeWidth: number;
    fillOpacity: number;
    strokeColor: string;
    fillColor: string;
}

/** One shape as it is drawn now: its class style with the preferences applied. */
export interface DrawStyle {
    renderMode: RenderMode;
    strokeColor: string;
    strokeWidth: number;
    dash: number[];
    /** Where in the dashes the outline starts. */
    dashOffset: number;
    /** The fill colour with its opacity. */
    fillColor: string;
    /** The whole shape's opacity: the preference, lower still when dimmed. */
    alpha: number;
}

/** The length of each colour, in pixels, of an outline that shapes share. */
const STRIPE = 12;

const DEFAULT_STYLE_CONFIG: StyleConfig = {
    version: 1,
    defaults: { render_mode: 'outline_fill', stroke_width: 2, fill_opacity: 0.16 },
    selected: { stroke_width: 3 },
    preannotation: { fill_opacity: 0.08 },
    classes: {},
};

const PREDICTION_DASH: Record<Preferences['prediction_outline'], number[]> = {
    dashed: [10, 6],
    dotted: [2, 5],
    solid: [],
};

/** How much "dim unselected" fades the other shapes. */
const DIMMED = 0.3;

let currentStyleConfig = structuredClone(DEFAULT_STYLE_CONFIG);
let colours: Record<string, string> = {};

/** ``value`` if it is a plain object, else an empty one: saved settings are read defensively. */
function record(value: unknown): Record<string, unknown> {
    return isRecord(value) ? value : {};
}

function clampNumber(value: unknown, fallback: number, min: number, max: number): number {
    const num = Number(value);
    return value !== undefined && value !== null && Number.isFinite(num) ? Math.min(max, Math.max(min, num)) : fallback;
}

export function isRenderMode(value: unknown): value is RenderMode {
    return RENDER_MODES.some(mode => mode === value);
}

/** The settings a class actually overrides, each checked; unset ones (absent or null) stay unset. */
function normalizeClassStyle(raw: unknown): ClassStyle {
    const style = record(raw);
    const out: ClassStyle = {};
    if (typeof style.stroke_color === 'string') out.stroke_color = normalizeHex(style.stroke_color);
    if (typeof style.fill_color === 'string') out.fill_color = normalizeHex(style.fill_color);
    if (typeof style.stroke_width === 'number') out.stroke_width = clampNumber(style.stroke_width, 2, 1, 24);
    if (typeof style.fill_opacity === 'number') out.fill_opacity = clampNumber(style.fill_opacity, 0.16, 0, 1);
    if (isRenderMode(style.render_mode)) out.render_mode = style.render_mode;
    return out;
}

export function normalizeStyleConfig(rawConfig: unknown, classes: readonly string[]): StyleConfig {
    const config = record(rawConfig);
    const defaults = record(config.defaults);
    const selected = record(config.selected);
    const preannotation = record(config.preannotation);
    const overrides = record(config.classes);
    const fallback = DEFAULT_STYLE_CONFIG;
    return {
        version: 1,
        defaults: {
            render_mode: isRenderMode(defaults.render_mode) ? defaults.render_mode : fallback.defaults.render_mode,
            stroke_width: clampNumber(defaults.stroke_width, fallback.defaults.stroke_width, 1, 24),
            fill_opacity: clampNumber(defaults.fill_opacity, fallback.defaults.fill_opacity, 0, 1),
        },
        selected: {
            stroke_width: clampNumber(selected.stroke_width, fallback.selected.stroke_width, 1, 24),
        },
        preannotation: {
            fill_opacity: clampNumber(preannotation.fill_opacity, fallback.preannotation.fill_opacity, 0, 1),
        },
        classes: Object.fromEntries(classes.map(cls => [cls, normalizeClassStyle(overrides[cls])])),
    };
}

/** Use a project's layout from now on; ``classes`` in their project order. */
export function setCurrentStyleConfig(styleConfig: unknown, classes: readonly string[]): void {
    currentStyleConfig = normalizeStyleConfig(styleConfig, classes);
    colours = Object.fromEntries(classes.map((cls, index) => [
        cls, currentStyleConfig.classes[cls].stroke_color ?? defaultClassColour(index),
    ]));
}

export function classColour(className: string): string {
    return colours[className] ?? '#94a3b8';
}

export function getResolvedClassStyle(className: string): ResolvedStyle {
    const colour = classColour(className);
    const defaults = currentStyleConfig.defaults;
    const override = currentStyleConfig.classes[className] ?? {};
    return {
        renderMode: override.render_mode ?? defaults.render_mode,
        strokeWidth: override.stroke_width ?? defaults.stroke_width,
        fillOpacity: override.fill_opacity ?? defaults.fill_opacity,
        strokeColor: colour,
        fillColor: override.fill_color ?? colour,
    };
}

export function getResolvedAnnotationStyle(
    annotation: Annotation, { selected = false, dimmed = false }: { selected?: boolean; dimmed?: boolean } = {},
): DrawStyle {
    const base = getResolvedClassStyle(annotation.label || '');
    const proposal = Boolean(annotation.isPreannotation);
    const fillOpacity = proposal ? currentStyleConfig.preannotation.fill_opacity : base.fillOpacity;
    const width = selected ? currentStyleConfig.selected.stroke_width : base.strokeWidth;
    const thickness = proposal ? preferences.prediction_thickness : preferences.annotation_thickness;
    const opacity = proposal ? preferences.prediction_opacity : preferences.annotation_opacity;
    const { tint, stripe } = annotation;
    return {
        // Passes over one another leave the picture in sight.
        renderMode: tint ? 'outline' : base.renderMode,
        strokeColor: tint ?? base.strokeColor,
        strokeWidth: width * thickness,
        dash: stripe ? [STRIPE, STRIPE * (stripe.of - 1)] : proposal ? PREDICTION_DASH[preferences.prediction_outline] : [],
        dashOffset: stripe ? -STRIPE * stripe.at : 0,
        fillColor: hexToRgba(base.fillColor, fillOpacity),
        alpha: opacity * (dimmed ? DIMMED : 1),
    };
}

/** The text beside a shape: its class, and a prediction's confidence when that is wanted. */
function labelText(annotation: Annotation): string {
    const { confidence, origin } = annotation;
    // A tracker's confidence is always 1; which tracker made the box says more.
    if (annotation.isPreannotation && origin?.startsWith('tracker:')) {
        return `${annotation.label} \u00b7 ${origin.slice('tracker:'.length)}`;
    }
    return annotation.isPreannotation && preferences.show_confidence && confidence !== undefined
        ? `${annotation.label} ${Math.round(confidence * 100)}%`
        : annotation.label;
}

/** The height of the tag with a shape's label. */
export const labelHeight = (): number => preferences.label_font_size + 2 * Math.round(preferences.label_font_size * 0.35);

/** No label is wider than this: what is out of sight is left out without measuring it. */
export const widestLabel = (annotation: Annotation): number => (labelText(annotation).length + 1) * preferences.label_font_size * 2;

/**
 * A tag in the class colour whose bottom-left corner is at (x, y): above a
 * shape's top-left corner, or just inside it when there is no room above.
 */
export function drawLabelTag(ctx: CanvasRenderingContext2D, annotation: Annotation, x: number, y: number): void {
    const text = labelText(annotation);
    const size = preferences.label_font_size;
    const padding = Math.round(size * 0.35);
    const colour = classColour(annotation.label);
    ctx.save();
    ctx.setLineDash([]);
    ctx.font = `600 ${size}px Inter, system-ui, sans-serif`;
    const width = ctx.measureText(text).width + padding * 2;
    const height = labelHeight();
    const top = y - height < 0 ? y : y - height;
    ctx.fillStyle = colour;
    ctx.fillRect(x, top, width, height);
    ctx.fillStyle = inkOn(colour);
    ctx.textBaseline = 'middle';
    ctx.fillText(text, x + padding, top + height / 2);
    ctx.restore();
}
