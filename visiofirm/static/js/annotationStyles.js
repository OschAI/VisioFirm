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
import { hexToRgba, hslToHex, inkOn, normalizeHex } from './color.js';
import { preferences } from './preferences.js';
export const RENDER_MODES = ['outline', 'fill', 'outline_fill'];
const DEFAULT_STYLE_CONFIG = {
    version: 1,
    defaults: { render_mode: 'outline_fill', stroke_width: 2, fill_opacity: 0.16 },
    selected: { stroke_width: 3 },
    preannotation: { fill_opacity: 0.08 },
    classes: {},
};
const PREDICTION_DASH = {
    dashed: [10, 6],
    dotted: [2, 5],
    solid: [],
};
/** How much "dim unselected" fades the other shapes. */
const DIMMED = 0.3;
let currentStyleConfig = structuredClone(DEFAULT_STYLE_CONFIG);
let colours = {};
/** ``value`` if it is a plain object, else an empty one: saved settings are read defensively. */
function record(value) {
    return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
}
function clampNumber(value, fallback, min, max) {
    const num = Number(value);
    return value !== undefined && value !== null && Number.isFinite(num) ? Math.min(max, Math.max(min, num)) : fallback;
}
export function isRenderMode(value) {
    return RENDER_MODES.some(mode => mode === value);
}
/** The settings a class actually overrides, each checked; unset ones (absent or null) stay unset. */
function normalizeClassStyle(raw) {
    const style = record(raw);
    const out = {};
    if (typeof style.stroke_color === 'string')
        out.stroke_color = normalizeHex(style.stroke_color);
    if (typeof style.fill_color === 'string')
        out.fill_color = normalizeHex(style.fill_color);
    if (typeof style.stroke_width === 'number')
        out.stroke_width = clampNumber(style.stroke_width, 2, 1, 24);
    if (typeof style.fill_opacity === 'number')
        out.fill_opacity = clampNumber(style.fill_opacity, 0.16, 0, 1);
    if (isRenderMode(style.render_mode))
        out.render_mode = style.render_mode;
    return out;
}
export function normalizeStyleConfig(rawConfig, classes) {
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
/** The colour a class gets until the project picks one: hues a golden angle apart. */
export function defaultClassColour(index) {
    return hslToHex(((index + 1) * 137.508) % 360, 72, 48);
}
/** Use a project's layout from now on; ``classes`` in their project order. */
export function setCurrentStyleConfig(styleConfig, classes) {
    currentStyleConfig = normalizeStyleConfig(styleConfig, classes);
    colours = Object.fromEntries(classes.map((cls, index) => [
        cls, currentStyleConfig.classes[cls].stroke_color ?? defaultClassColour(index),
    ]));
}
export function classColour(className) {
    return colours[className] ?? '#94a3b8';
}
export function getResolvedClassStyle(className) {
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
export function getResolvedAnnotationStyle(annotation, { selected = false, dimmed = false } = {}) {
    const base = getResolvedClassStyle(annotation.label || '');
    const proposal = Boolean(annotation.isPreannotation);
    const fillOpacity = proposal ? currentStyleConfig.preannotation.fill_opacity : base.fillOpacity;
    const width = selected ? currentStyleConfig.selected.stroke_width : base.strokeWidth;
    const thickness = proposal ? preferences.prediction_thickness : preferences.annotation_thickness;
    const opacity = proposal ? preferences.prediction_opacity : preferences.annotation_opacity;
    return {
        renderMode: base.renderMode,
        strokeColor: annotation.tint ?? base.strokeColor,
        strokeWidth: width * thickness,
        dash: proposal ? PREDICTION_DASH[preferences.prediction_outline] : [],
        fillColor: hexToRgba(annotation.tint ?? base.fillColor, fillOpacity),
        alpha: opacity * (dimmed ? DIMMED : 1),
    };
}
/** The text beside a shape: its class, and a prediction's confidence when that is wanted. */
function labelText(annotation) {
    const { confidence, origin } = annotation;
    // A tracker's confidence is always 1; which tracker made the box says more.
    if (annotation.isPreannotation && origin?.startsWith('tracker:')) {
        return `${annotation.label} \u00b7 ${origin.slice('tracker:'.length)}`;
    }
    return annotation.isPreannotation && preferences.show_confidence && confidence !== undefined
        ? `${annotation.label} ${Math.round(confidence * 100)}%`
        : annotation.label;
}
/**
 * A tag in the class colour whose bottom-left corner is at (x, y): above a
 * shape's top-left corner, or just inside it when there is no room above.
 */
export function drawLabelTag(ctx, annotation, x, y) {
    const text = labelText(annotation);
    const size = preferences.label_font_size;
    const padding = Math.round(size * 0.35);
    const colour = classColour(annotation.label);
    ctx.save();
    ctx.setLineDash([]);
    ctx.font = `600 ${size}px Inter, system-ui, sans-serif`;
    const width = ctx.measureText(text).width + padding * 2;
    const height = size + padding * 2;
    const top = y - height < 0 ? y : y - height;
    ctx.fillStyle = colour;
    ctx.fillRect(x, top, width, height);
    ctx.fillStyle = inkOn(colour);
    ctx.textBaseline = 'middle';
    ctx.fillText(text, x + padding, top + height / 2);
    ctx.restore();
}
//# sourceMappingURL=annotationStyles.js.map