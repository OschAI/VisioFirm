/**
 * A fixed-size virtualised grid.
 *
 * Only the cells on screen (plus a row or two either side) exist in the DOM;
 * they are recycled as the user scrolls, so a list of a million items costs
 * what one of fifty does. Every cell has the same size, which is what makes
 * this a few lines of arithmetic rather than a measuring layout engine: the
 * row under any scroll offset is `scrollTop / rowHeight`.
 */
const OVERSCAN_ROWS = 2;
export class VirtualGrid {
    scroller;
    layout;
    count;
    create;
    fill;
    sizer = document.createElement('div');
    cells = [];
    columns = 1;
    cellWidth = 0;
    frame = 0;
    constructor(scroller, layout, count, 
    /** Build one empty, reusable cell. */
    create, 
    /** Fill a cell for an index; called whenever a cell shows a new index or on refresh. */
    fill) {
        this.scroller = scroller;
        this.layout = layout;
        this.count = count;
        this.create = create;
        this.fill = fill;
        this.sizer.className = 'vg-sizer';
        scroller.append(this.sizer);
        scroller.addEventListener('scroll', () => this.schedule(), { passive: true });
        new ResizeObserver(() => this.schedule()).observe(scroller);
    }
    /** How many cells a row holds at the current width. */
    get columnCount() {
        return this.columns;
    }
    /** Lay out anew with cells built afresh, for when their markup or size changed. */
    rebuild(layout) {
        this.layout = layout;
        for (const cell of this.cells)
            cell.remove();
        this.cells.length = 0;
        this.refresh();
    }
    /** The index of the cell an event happened in, or -1. */
    indexOf(target) {
        const cell = target instanceof Element ? target.closest('.vg-cell') : null;
        return cell && this.sizer.contains(cell) ? Number(cell.dataset.index) : -1;
    }
    /** Bring an index into view, scrolling as little as possible. */
    scrollToIndex(index) {
        const rowHeight = this.layout.rowHeight(this.cellWidth);
        const top = Math.floor(index / this.columns) * (rowHeight + this.layout.gap) + this.sizer.offsetTop;
        const view = this.scroller.clientHeight;
        if (top < this.scroller.scrollTop)
            this.scroller.scrollTop = top;
        else if (top + rowHeight > this.scroller.scrollTop + view)
            this.scroller.scrollTop = top + rowHeight - view;
    }
    /** Re-fill every visible cell, for when the data behind them changed. */
    refresh() {
        cancelAnimationFrame(this.frame);
        this.frame = 0;
        this.render(true);
    }
    schedule() {
        if (!this.frame)
            this.frame = requestAnimationFrame(() => {
                this.frame = 0;
                this.render(false);
            });
    }
    render(force) {
        const { minWidth, gap } = this.layout;
        // The sizer's width is the scroller's less any margin set in CSS.
        const width = this.sizer.clientWidth;
        if (!width)
            return;
        const columns = this.layout.columns ?? Math.max(1, Math.floor((width + gap) / (minWidth + gap)));
        const cellWidth = (width - gap * (columns - 1)) / columns;
        const rowHeight = this.layout.rowHeight(cellWidth);
        const resized = columns !== this.columns || cellWidth !== this.cellWidth;
        this.columns = columns;
        this.cellWidth = cellWidth;
        const total = this.count();
        const rows = Math.ceil(total / columns);
        const pitch = rowHeight + gap;
        this.sizer.style.height = `${Math.max(0, rows * pitch - gap)}px`;
        const scrolled = this.scroller.scrollTop - this.sizer.offsetTop;
        const first = Math.max(0, Math.floor(scrolled / pitch) - OVERSCAN_ROWS);
        const last = Math.min(rows, Math.ceil((scrolled + this.scroller.clientHeight) / pitch) + OVERSCAN_ROWS);
        const needed = Math.max(0, (last - first) * columns);
        while (this.cells.length < needed) {
            const cell = this.create();
            cell.classList.add('vg-cell');
            this.sizer.append(cell);
            this.cells.push(cell);
        }
        this.cells.forEach((cell, slot) => {
            const index = first * columns + slot;
            if (slot >= needed || index >= total) {
                cell.hidden = true;
                return;
            }
            cell.hidden = false;
            const moved = cell.dataset.index !== String(index);
            if (moved || resized || force) {
                const row = Math.floor(index / columns);
                const column = index % columns;
                cell.style.transform = `translate(${column * (cellWidth + gap)}px, ${row * pitch}px)`;
                cell.style.width = `${cellWidth}px`;
                cell.style.height = `${rowHeight}px`;
            }
            if (moved || force) {
                cell.dataset.index = String(index);
                this.fill(cell, index);
            }
        });
    }
}
//# sourceMappingURL=virtualGrid.js.map