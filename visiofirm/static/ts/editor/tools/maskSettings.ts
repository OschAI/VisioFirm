/** What the mask strip above the canvas sets: the brush of mask.ts, and how labelMapView.ts shows the map. */
import type { RenderMode } from '../../core/annotypes/styles.js';
import { requestDraw } from '../state/redraw.js';

interface Settings {
    /**
     * The brush size, 0 to 1. It grows exponentially, from 1 pixel to a tenth
     * of the image's longer side, so small sizes get fine steps and the
     * largest brush suits the image whatever its resolution.
     */
    size: number;
    onlyUnlabelled: boolean;
    opacity: number;
    renderMode: RenderMode;
}

const chosen: Settings = { size: 0.55, onlyUnlabelled: false, opacity: 0.35, renderMode: 'outline_fill' };
export const settings: Readonly<Settings> = chosen;

export function changeSettings(change: Partial<Settings>): void {
    Object.assign(chosen, change);
    requestDraw();
}

/** The brush's radius, in image pixels, on an image of this size. */
export function brushRadius({ width, height }: { width: number; height: number }): number {
    return Math.max(1, Math.round(Math.max(2, Math.max(width, height) / 10) ** settings.size));
}
