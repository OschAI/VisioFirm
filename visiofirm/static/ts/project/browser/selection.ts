/** The images ticked in the grid, for the actions on several at once. */
import type { ImageSummary } from '../../core/types.js';

/** Filename to URL, in the order they were ticked. */
const chosen = new Map<string, string>();
let follow: (count: number) => void = () => {};

/** Call `listener` with how many are selected, whenever that changes. */
export function followSelection(listener: typeof follow): void {
    follow = listener;
}

export const isSelected = (filename: string): boolean => chosen.has(filename);
export const selectedFilenames = (): string[] => [...chosen.keys()];
export const selectedImageUrls = (): string[] => [...chosen.values()];

export function selectImages(images: readonly ImageSummary[]): void {
    for (const { filename, url } of images) chosen.set(filename, url);
    follow(chosen.size);
}

export function unselect({ filename }: ImageSummary): void {
    chosen.delete(filename);
    follow(chosen.size);
}

export function clearSelection(): void {
    chosen.clear();
    follow(0);
}
