/**
 * Where the 3D box panel stands over the scene: dragged by its head, or moved
 * with the arrow keys while the head is focused, and folded down to it. It
 * comes back as it was left, on this browser; until then it is folded where
 * the scene is so narrow that it would stand over its middle.
 */
import { requireId } from '../../core/dom.js';
import { setTip } from '../../ui/tooltip.js';

const KEY = 'visiofirm.box-panel';
/** An arrow key moves it this far, in CSS pixels. */
const STEP = 16;

interface Place {
    /** From the right and the top of the scene: null until it is moved. */
    right: number | null;
    top: number | null;
    /** Null until it is folded or unfolded. */
    folded: boolean | null;
}

function stored(): Place {
    try {
        const { right, top, folded } = JSON.parse(localStorage.getItem(KEY) ?? '{}') as Partial<Place>;
        return { right: typeof right === 'number' ? right : null, top: typeof top === 'number' ? top : null, folded: typeof folded === 'boolean' ? folded : null };
    } catch {
        return { right: null, top: null, folded: null };
    }
}

export function initPanelPlace(): void {
    const panel = requireId('view3d-panel');
    const head = requireId('view3d-panel-head');
    const fold = requireId<HTMLButtonElement>('view3d-panel-fold');
    const room = panel.offsetParent ?? panel.parentElement ?? document.body;
    const place = stored();

    const keep = (): void => localStorage.setItem(KEY, JSON.stringify(place));

    const isInTheWay = (): boolean => place.right === null && panel.offsetWidth > 0 && panel.offsetLeft < room.clientWidth / 2;
    const isFolded = (): boolean => place.folded ?? isInTheWay();

    /** Put it where it was left, or as near as the scene has room for its head. */
    function settle(): void {
        showFolded();
        if (place.right === null || place.top === null || !panel.offsetWidth) return;
        const right = Math.max(0, Math.min(place.right, room.clientWidth - panel.offsetWidth));
        const top = Math.max(0, Math.min(place.top, room.clientHeight - head.offsetHeight));
        panel.style.right = `${right}px`;
        panel.style.top = `${top}px`;
        panel.style.maxHeight = `${room.clientHeight - top}px`;
    }

    function moveBy(x: number, y: number): void {
        const [outer, own] = [room.getBoundingClientRect(), panel.getBoundingClientRect()];
        place.right = Math.max(0, Math.min(outer.right - own.right - x, outer.width - own.width));
        place.top = Math.max(0, Math.min(own.top - outer.top + y, outer.height - head.offsetHeight));
        settle();
    }

    function showFolded(): void {
        const folded = isFolded();
        panel.classList.toggle('is-folded', folded);
        fold.setAttribute('aria-expanded', String(!folded));
        setTip(fold, folded ? 'Unfold' : 'Fold');
    }

    head.addEventListener('pointerdown', (event) => {
        if (event.button !== 0 || (event.target instanceof Element && event.target.closest('button'))) return;
        head.setPointerCapture(event.pointerId);
        let [x, y] = [event.clientX, event.clientY];
        const drag = (to: PointerEvent): void => {
            moveBy(to.clientX - x, to.clientY - y);
            [x, y] = [to.clientX, to.clientY];
        };
        const drop = (): void => {
            head.removeEventListener('pointermove', drag);
            keep();
        };
        head.addEventListener('pointermove', drag);
        head.addEventListener('lostpointercapture', drop, { once: true });
    });
    head.addEventListener('keydown', (event) => {
        const by = { ArrowLeft: [-STEP, 0], ArrowRight: [STEP, 0], ArrowUp: [0, -STEP], ArrowDown: [0, STEP] }[event.key];
        if (!by || event.target !== head) return;
        // The arrows nudge the box otherwise.
        event.preventDefault();
        event.stopPropagation();
        moveBy(by[0], by[1]);
        keep();
    });
    fold.addEventListener('click', () => {
        place.folded = !isFolded();
        settle();
        keep();
    });
    settle();
    // The scene was resized, or the panel came into view.
    const sized = new ResizeObserver(settle);
    sized.observe(room);
    sized.observe(panel);
}
