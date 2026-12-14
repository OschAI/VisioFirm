import { query } from './dom.js';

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

/** Classes typed into a field: commas, semicolons or dots separate them. */
export function parseClasses(text: string): string[] {
    return text.split(/[,;.]/).map((name) => name.trim()).filter(Boolean);
}

/**
 * The COCO class picker under a classes field: click to toggle, filter,
 * select every class shown, or clear. The field stays the source of truth.
 */
export function classPicker(input: HTMLInputElement, picker: HTMLElement, excluded: () => string[] = () => []) {
    const search = query<HTMLInputElement>('.class-search', picker);
    const tags = query('.class-tags', picker);
    const selected = () => new Set(parseClasses(input.value).map((name) => name.toLowerCase()));
    const shown = () => {
        const filter = search.value.trim().toLowerCase();
        const skip = new Set(excluded());
        return COCO_CLASSES.filter((name) => name.includes(filter) && !skip.has(name));
    };
    const write = (names: string[]) => {
        input.value = names.join(', ');
        input.dispatchEvent(new Event('input', { bubbles: true }));
    };

    function render(): void {
        const chosen = selected();
        tags.replaceChildren(...shown().map((name) => {
            const tag = document.createElement('button');
            tag.type = 'button';
            tag.className = 'class-suggestion';
            tag.classList.toggle('selected', chosen.has(name));
            tag.setAttribute('aria-pressed', String(chosen.has(name)));
            tag.textContent = name;
            tag.addEventListener('click', () => {
                const current = parseClasses(input.value);
                const kept = current.filter((c) => c.toLowerCase() !== name);
                write(kept.length === current.length ? [...current, name] : kept);
            });
            return tag;
        }));
    }

    search.addEventListener('input', render);
    input.addEventListener('input', render);
    query('[data-select-all]', picker).addEventListener('click', () => {
        const chosen = selected();
        write([...parseClasses(input.value), ...shown().filter((name) => !chosen.has(name))]);
    });
    query('[data-clear]', picker).addEventListener('click', () => write([]));
    return {
        render,
        reset(): void {
            search.value = '';
            input.value = '';
            render();
        },
    };
}
