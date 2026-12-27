/** How a shape is drawn now: its colours, faded or not, and the outline that moves when it is selected. */
import { getResolvedAnnotationStyle, type DrawStyle } from '../../core/annotypes/styles.js';
import { hexToRgb, hexToRgba } from '../../core/colour.js';
import { preferences } from '../../core/preferences.js';
import type { Annotation } from '../../core/types.js';
import { selection } from '../state/selection.js';
import { ownTask, work } from '../state/task.js';
import { ctx } from '../state/view.js';
import { goesOn, outline } from './motion.js';

/**
 * The shape's style now: dimmed when another shape is selected and the person
 * wants that, or when it answers a task not being worked on and those are faded.
 */
export function styleOf(anno: Annotation): DrawStyle {
    const otherTask = !ownTask(anno) && work.others === 'dimmed';
    return getResolvedAnnotationStyle(anno, {
        selected: anno === selection.annotation,
        dimmed: otherTask
            || (preferences.dim_unselected && selection.annotation !== null && anno !== selection.annotation),
    });
}

/** ``hex`` blended ``ratio`` of the way to white. */
function mixWithWhite(hex: string, ratio: number, alpha = 1): string {
    const { r, g, b } = hexToRgb(hex);
    const blend = (value: number) => Math.round(value + (255 - value) * ratio);
    return `rgba(${blend(r)}, ${blend(g)}, ${blend(b)}, ${alpha})`;
}

function clamp(value: number, min: number, max: number): number {
    return Math.min(max, Math.max(min, value));
}

/** The dashes that run round a selected outline, widest and faintest first; each a share of the segment. */
function runningDashes(style: DrawStyle, glow: number, neonRatio: number): Array<{
    length: number; behind: number; shadow: string; blur: number; width: number; colour: string;
}> {
    const base = style.strokeWidth;
    const core = mixWithWhite(style.strokeColor, 0.82);
    return [
        { length: 1, behind: 0, shadow: mixWithWhite(style.strokeColor, neonRatio), blur: 24 + glow * 22,
          width: base + 4 + glow * 2, colour: mixWithWhite(style.strokeColor, neonRatio, 0.98) },
        { length: 0.72, behind: 0.08, shadow: core, blur: 14 + glow * 14, width: base + 2 + glow, colour: core },
        { length: 0.34, behind: 0.12, shadow: 'rgba(255, 255, 255, 1)', blur: 10 + glow * 10,
          width: Math.max(1.5, base * 0.8 + 0.8), colour: 'rgba(255, 255, 255, 0.98)' },
    ];
}

/** Take up the style's dashes. */
export function dashAs({ dash, dashOffset }: DrawStyle): void {
    ctx.setLineDash(dash);
    ctx.lineDashOffset = dashOffset;
}

/** Stroke the path on the canvas; of a selected shape, glowing and with light running round its `perimeter`. */
export function strokeCurrentPath(style: DrawStyle, { selected = false, perimeter = 0 } = {}): void {
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    ctx.lineWidth = style.strokeWidth;
    ctx.strokeStyle = style.strokeColor;
    ctx.shadowBlur = 0;
    ctx.stroke();
    if (!selected) return;

    goesOn();
    const glow = 0.55 + 0.45 * Math.sin(outline.phase);
    ctx.save();
    ctx.shadowColor = hexToRgba(style.strokeColor, 0.3 + glow * 0.2);
    ctx.shadowBlur = 10 + glow * 18;
    ctx.lineWidth = style.strokeWidth + 1.5 + glow * 2;
    ctx.strokeStyle = hexToRgba(style.strokeColor, 0.75);
    ctx.stroke();
    ctx.restore();
    if (perimeter <= 0) return;

    const segment = clamp(perimeter * 0.18, 26, 150);
    const start = -(outline.neon % perimeter);
    const dashes = runningDashes(style, glow, 0.58 + glow * 0.12);
    for (const offset of [start, start - perimeter / 2]) {
        for (const { length, behind, shadow, blur, width, colour } of dashes) {
            ctx.save();
            ctx.globalCompositeOperation = 'lighter';
            ctx.setLineDash([segment * length, Math.max(1, perimeter - segment * length)]);
            ctx.lineDashOffset = offset - segment * behind;
            ctx.shadowColor = shadow;
            ctx.shadowBlur = blur;
            ctx.lineWidth = width;
            ctx.strokeStyle = colour;
            ctx.stroke();
            ctx.restore();
        }
    }
}
