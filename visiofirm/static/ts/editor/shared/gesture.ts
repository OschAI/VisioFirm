/** What a tool does with the pointer: a press may begin a gesture, which has the pointer until its release. */
import type { Point } from '../../core/types.js';

export interface PointerAt {
    /** In canvas pixels. */
    canvas: Point;
    /** In image pixels; it may be outside the image. */
    image: Point;
    alt: boolean;
    /** Ctrl, or Cmd: on a Mac a click with Ctrl is one of the right button. */
    ctrl: boolean;
}

export interface Gesture {
    /** The pointer went on. */
    move(at: PointerAt): void;
    /** The button was let go, or another image, frame or task is about to be in hand. */
    end?(): void;
}

/** What a press with a tool in hand does, the gesture it begins, or null when the click was all. */
export type Press = (at: PointerAt) => Gesture | null;
