/** The 3D boxes in the view: which there are, which is selected, and every way they are changed there. */
import { succeed } from '../core/annotypes/identity.js';
import { isBox3D, type Box3DShape } from '../core/annotypes/shapes.js';
import { did } from '../core/tourHooks.js';
import type { Annotation, Box3D } from '../core/types.js';
import { BoxLayer } from './boxLayer.js';
import type { PlacedAs, View3DOptions } from './viewOptions.js';

export class SceneBoxes {
    readonly layer = new BoxLayer();
    private all: Box3DShape[] = [];
    private selected = -1;

    /** `changed` is told when they look different, `removed` when the selected one is no longer there. */
    constructor(
        private readonly options: View3DOptions, private readonly changed: () => void, private readonly removed: () => void,
    ) {}

    /** The selected box, or null. */
    chosen(): Box3DShape | null {
        return this.all[this.selected] ?? null;
    }

    /**
     * Show these boxes, with `chosen` selected among them.
     *
     * The selection is followed by identity, not by its index: hiding a class
     * or deleting a box shifts every index after it.
     */
    show(annotations: Annotation[], chosen: Annotation | null): void {
        const previous = this.chosen();
        this.all = annotations.filter(isBox3D);
        const index = this.all.findIndex((box) => box === chosen);
        // An undo, say, took the box being dragged away: the drag has nothing left to change.
        if (previous && !this.all.includes(previous)) this.removed();
        // Reported again when the selected box itself was replaced, by an
        // undo say, so the panel shows its numbers and not the old ones.
        if (index !== this.selected || chosen !== previous) this.select(index);
        else this.redraw();
    }

    clear(): void {
        this.all = [];
        this.selected = -1;
        this.redraw();
    }

    select(index: number): void {
        this.selected = index >= 0 && index < this.all.length ? index : -1;
        this.redraw();
        this.options.onSelect(this.selected, this.chosen());
    }

    /** Apply a change to the selected box: from the panel, a button or a drag. */
    update(edit: (box: Box3D) => Box3D): void {
        const current = this.chosen();
        if (!current) return;
        // Edited, it is no longer the model's proposal but the annotator's.
        const { confidence: _dropped, ...owned } = current;
        const edited = { ...owned, isPreannotation: false, box3d: edit(current.box3d) };
        succeed(current, edited);
        this.all[this.selected] = edited;
        this.redraw();
        // The panel shows the box's numbers; a button or a drag changed them.
        this.options.onSelect(this.selected, edited);
        this.options.onChange(this.all);
    }

    /**
     * A drag in the top, side or front view: the selected box changes in
     * place and is drawn again alone at each move; the drag's end reports it.
     */
    reshape(box: Box3D): void {
        const current = this.chosen();
        if (!current) return;
        current.box3d = box;
        this.layer.reshape(current, this.selected);
        // The panel follows the drag.
        this.options.onSelect(this.selected, current);
        this.changed();
    }

    removeSelected(): void {
        if (this.selected < 0 || !this.options.beforeEdit()) return;
        this.all.splice(this.selected, 1);
        this.selected = -1;
        this.redraw();
        this.options.onSelect(-1, null);
        this.options.onChange(this.all);
    }

    /** Add a box of this class and task, selected. */
    add(box: Box3D, as: PlacedAs): void {
        if (!this.options.beforeEdit()) return;
        this.all = [...this.all, { ...as, type: 'box3d', rotation: 0, isPreannotation: false, box3d: box }];
        // Reported before it is selected: selecting a different box is what
        // saves, and placing one is a finished piece of drawing.
        this.options.onChange(this.all);
        this.select(this.all.length - 1);
        did('drawn');
    }

    private redraw(): void {
        if (this.layer.show(this.all, this.selected)) this.changed();
    }
}
