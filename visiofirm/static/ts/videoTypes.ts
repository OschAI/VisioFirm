/**
 * Types shared by the video annotation modules.
 *
 * The shapes the server speaks live in `types.ts`; these are the editor's own
 * contracts between `main_video.ts`, the timeline and the canvas interaction.
 */

/** The canvas transform: image coordinates times `zoom`, offset by `x`/`y`. */
export interface ViewTransform {
    x: number;
    y: number;
    zoom: number;
}

/** Seek the editor to a frame, by its `frame_number`. */
export type PlayFrame = (frameNumber: number) => Promise<void>;
