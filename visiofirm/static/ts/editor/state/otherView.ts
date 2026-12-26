/**
 * A view that shows the annotations in place of the canvas while it is open:
 * the 3D viewer. The editor's tools, buttons and keys change the annotations
 * as they always do, and ask it to show them instead of redrawing the canvas.
 */
export interface OtherView {
    /** Whether it is the one showing now. */
    open(): boolean;
    /** Show the annotations and the selection as they now are. */
    draw(): void;
    /** Put the camera back where it started. */
    reset(): void;
    /** Move the camera `factor` times nearer. */
    zoom(factor: number): void;
    /** Show or hide its grid, and say which it now is. */
    toggleGrid(): boolean;
    /** Another image is about to be in hand: end the drag under way, what it did so far staying with this one. */
    letGo(): void;
}

let otherView: OtherView | null = null;

export function setOtherView(view: OtherView): void {
    otherView = view;
}

/** The other view, when it is the one showing. */
export function shownOtherView(): OtherView | null {
    return otherView?.open() ? otherView : null;
}
