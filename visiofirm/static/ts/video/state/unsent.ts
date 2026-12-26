/** The frames that were saved here and that the server does not have yet: on their way, waiting to be sent again, or refused. */
import type { Annotation } from '../../core/types.js';

/**
 * One save of a frame: each object, and a copy of it as it was then. The copy
 * is what is sent; the object takes the track the save gives it, and is what
 * the frame shows should its video be opened again before the save is through.
 */
export type FrameSave = Array<{ object: Annotation; copy: Annotation }>;

/** By video and frame number, the last save made of each: it stays until that very save is through. */
export const unsent = new Map<number, Map<number, FrameSave>>();

/** The server has this frame's last save. */
export const isStored = (videoId: number, frame: number): boolean => !unsent.get(videoId)?.has(frame);
export const hasUnsent = (videoId: number): boolean => unsent.has(videoId);

/** A save of a frame is through, or let go of. */
export function dropSave(videoId: number, frame: number): void {
    const frames = unsent.get(videoId);
    frames?.delete(frame);
    if (!frames?.size) unsent.delete(videoId);
}
