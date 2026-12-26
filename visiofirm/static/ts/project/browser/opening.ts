/** The images opened one after another in the editor. */
import { latest } from '../../core/latest.js';
import { startVisit } from '../../core/timeTracking.js';
import type { ImageSummary } from '../../core/types.js';
import { fetchImage, matching } from './source.js';

/** The images before and after another. */
export interface Beside {
    next?: ImageSummary;
    previous?: ImageSummary;
}

/** What the page does with the images opened here. */
export interface ImageEditor {
    /** Bring the editor up on the image at an index, as a click on a card does. */
    open(index: number): void;
    /** Show an image; false when it was not. `retry` asks for it again. */
    show(url: string, retry: () => void): Promise<boolean>;
    /** Get the images beside this one ready while it is looked at. */
    prepare(image: ImageSummary, beside: Beside): Promise<void> | void;
    /** Let go of what was got ready for others than this one, just asked for, and those beside it. */
    keep(image: ImageSummary, beside: Beside): void;
}

/** The page's editor, and what the browser does once it shows the image at an index. */
let page: { editor: ImageEditor; opened: (index: number) => void } | null = null;
/** The images asked for: one whose page of the list comes after a later one's is not opened. */
const imagesAsked = latest();
/** The image last asked for, from the press on; the one in view once it is there. -1 for none. */
let openIndex = -1;
let shownIndex = -1;
/** The one still on its way. */
let asked: { url: string; index: number } | null = null;

export function openIn(editor: ImageEditor, opened: (index: number) => void): void {
    page = { editor, opened };
}

/** The image last open; -1 for none. */
export const lastOpen = (): number => openIndex;

/** Open the image at an index in the editor. */
export async function showImage(index: number): Promise<void> {
    if (index < 0 || index >= matching()) return;
    const isLatest = imagesAsked.begin();
    const image = await fetchImage(index);
    if (image && isLatest()) await openImage(image, index);
}

async function openImage(image: ImageSummary, index: number): Promise<void> {
    if (!page) throw new Error('The image browser is not started');
    const { editor, opened } = page;
    // Set now rather than when the photo has loaded, so a quick run of
    // arrow presses walks on from here.
    openIndex = index;
    asked = { url: image.url, index };
    const shown = editor.show(image.url, () => void openImage(image, index));
    void withBeside(index, (beside) => editor.keep(image, beside));
    if (!(await shown)) return;
    startVisit(image.filename);
    void withBeside(index, (beside) => editor.prepare(image, beside));
    opened(index);
}

/** Do something with the images beside the one asked for, once they are known and it is still that one. */
async function withBeside(index: number, then: (beside: Beside) => Promise<void> | void): Promise<void> {
    try {
        const at = async (near: number) => (near >= 0 && near < matching() ? fetchImage(near) : undefined);
        const [next, previous] = await Promise.all([at(index + 1), at(index - 1)]);
        // Another one may have been asked for by now: nothing of that is to be let go of.
        if (openIndex === index) await then({ next, previous });
    } catch {
        // It costs nothing when it fails: the image loads when it is opened.
    }
}

/** The editor shows an image now: the one asked for, or the one before it again; null when one could not be opened. */
export function imageShown(url: string | null): void {
    if (asked && asked.url === url) shownIndex = asked.index;
    asked = null;
    openIndex = shownIndex;
}

/** What the browser knows of the image open in the editor. */
export function currentImageSummary(): Promise<ImageSummary | undefined> {
    return openIndex < 0 ? Promise.resolve(undefined) : fetchImage(openIndex);
}

/** Whether there is an image that far from the one in view. */
export const canStepImage = (delta: number): boolean =>
    openIndex + delta >= 0 && openIndex + delta < matching();

/** The next or previous image, from wherever the editor is. */
export function stepImage(delta: number): void {
    void showImage(openIndex + delta);
}
