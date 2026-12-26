/** What the server refused of the videos opened here, and why: it stays in the page, marked, until a save of its frame is through. */
import { shapeOf } from '../../core/annotypes/identity.js';
import type { Annotation } from '../../core/types.js';
import { clip, frameNumber } from './clip.js';
import { inView } from './frames.js';
import { requestDraw, requestTimeline } from './redraw.js';

interface Refusal {
    reason: string;
    /** The shapes it is about, through their copies. */
    shapes: ReadonlySet<symbol>;
    /** Those that were not stored because of them. */
    waiting: ReadonlySet<symbol>;
}

/** By video, then by frame number. */
const refused = new Map<number, Map<number, Refusal>>();
const NONE: ReadonlyMap<number, Refusal> = new Map();
const listeners: Array<() => void> = [];

/** Hear of a frame being refused, or taken after all. */
export function onRefused(listener: () => void): void {
    listeners.push(listener);
}

function changed(): void {
    requestDraw();
    requestTimeline();
    for (const listener of listeners) listener();
}

/** `objects` of a frame were refused, and `waiting` were not stored with them. */
export function markRefused(videoId: number, frame: number, reason: string, objects: readonly Annotation[], waiting: readonly Annotation[] = []): void {
    const frames = refused.get(videoId) ?? new Map<number, Refusal>();
    refused.set(videoId, frames.set(frame, { reason, shapes: new Set(objects.map(shapeOf)), waiting: new Set(waiting.map(shapeOf)) }));
    changed();
}

/** The server has all of a frame. */
export function clearRefused(videoId: number, frame: number): void {
    if (refused.get(videoId)?.delete(frame)) changed();
}

export const refusedFrames = (videoId = clip.id): ReadonlyMap<number, Refusal> =>
    (videoId === null ? undefined : refused.get(videoId)) ?? NONE;

/** Why a shape of the shown frame is not saved; null for one the server has, or was not sent yet. */
export function refusalOf(annotation: Annotation): string | null {
    const refusal = refusedFrames().get(frameNumber(inView.index));
    return refusal?.shapes.has(shapeOf(annotation)) ? refusal.reason : null;
}

/** Whether a shape of the shown frame is not stored because of others, those the server refused. */
export const isWaiting = (annotation: Annotation): boolean =>
    refusedFrames().get(frameNumber(inView.index))?.waiting.has(shapeOf(annotation)) ?? false;
