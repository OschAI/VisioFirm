import { h, requireQuery } from '../core/dom.js';
import { oneStop } from '../ui/oneStop.js';

/** The classes field and its COCO picker, on the new-project page and the dashboard's "Add classes". */

const COCO_CLASSES = [
    'person', 'bicycle', 'car', 'motorcycle', 'airplane', 'bus', 'train', 'truck', 'boat',
    'traffic light', 'fire hydrant', 'stop sign', 'parking meter', 'bench', 'bird', 'cat', 'dog', 'horse',
    'sheep', 'cow', 'elephant', 'bear', 'zebra', 'giraffe', 'backpack', 'umbrella', 'handbag', 'tie',
    'suitcase', 'frisbee', 'skis', 'snowboard', 'sports ball', 'kite', 'baseball bat', 'baseball glove',
    'skateboard', 'surfboard', 'tennis racket', 'bottle', 'wine glass', 'cup', 'fork', 'knife', 'spoon',
    'bowl', 'banana', 'apple', 'sandwich', 'orange', 'broccoli', 'carrot', 'hot dog', 'pizza', 'donut',
    'cake', 'chair', 'couch', 'potted plant', 'bed', 'dining table', 'toilet', 'tv', 'laptop', 'mouse',
    'remote', 'keyboard', 'cell phone', 'microwave', 'oven', 'toaster', 'sink', 'refrigerator', 'book',
    'clock', 'vase', 'scissors', 'teddy bear', 'hair drier', 'toothbrush',
];

/** Classes typed into a field: commas, semicolons or dots separate them, but not in "quotes". */
export function parseClasses(text: string): string[] {
    const parts = text.matchAll(/\s*"((?:[^"]|"")+)"\s*(?=[,;.]|$)|[^,;.]+/g);
    return Array.from(parts, ([all, quoted]) => (quoted?.replaceAll('""', '"') ?? all).trim()).filter(Boolean);
}

/** The text of the field for these classes. */
export function joinClasses(names: readonly string[]): string {
    return names.map((name) => (/[,;.]|^"/.test(name) ? `"${name.replaceAll('"', '""')}"` : name)).join(', ');
}

/**
 * The COCO class picker under a classes field: click to toggle, filter,
 * select every class shown, or clear. The field stays the source of truth.
 */
export function classPicker(input: HTMLInputElement, picker: HTMLElement, excluded: () => string[] = () => []) {
    const search = requireQuery<HTMLInputElement>('.class-search', picker);
    const tags = requireQuery('.class-tags', picker);
    const selected = () => new Set(parseClasses(input.value).map((name) => name.toLowerCase()));
    const shown = () => {
        const filter = search.value.trim().toLowerCase();
        const skip = new Set(excluded());
        return COCO_CLASSES.filter((name) => name.includes(filter) && !skip.has(name));
    };
    const write = (names: string[]) => {
        input.value = joinClasses(names);
        input.dispatchEvent(new Event('input', { bubbles: true }));
    };

    const made = new Map<string, HTMLButtonElement>();
    function tagOf(name: string): HTMLButtonElement {
        const tag = made.get(name) ?? h('button', { type: 'button', class: 'class-suggestion', onclick: () => {
            const current = parseClasses(input.value);
            const kept = current.filter((c) => c.toLowerCase() !== name);
            write(kept.length === current.length ? [...current, name] : kept);
        } }, name);
        made.set(name, tag);
        return tag;
    }

    /** The buttons stay the same ones, so that the one with the focus keeps it. */
    function render(): void {
        const chosen = selected();
        const now = shown().map(tagOf);
        for (const [name, tag] of made) {
            tag.classList.toggle('selected', chosen.has(name));
            tag.setAttribute('aria-pressed', String(chosen.has(name)));
        }
        if (now.length !== tags.childElementCount || now.some((tag, i) => tags.children[i] !== tag)) tags.replaceChildren(...now);
    }

    tags.setAttribute('role', 'group');
    tags.setAttribute('aria-label', 'COCO classes');
    oneStop(tags);
    search.addEventListener('input', render);
    input.addEventListener('input', render);
    requireQuery('[data-select-all]', picker).addEventListener('click', () => {
        const chosen = selected();
        write([...parseClasses(input.value), ...shown().filter((name) => !chosen.has(name))]);
    });
    requireQuery('[data-clear]', picker).addEventListener('click', () => write([]));
    return {
        render,
        reset(): void {
            search.value = '';
            input.value = '';
            render();
        },
    };
}
