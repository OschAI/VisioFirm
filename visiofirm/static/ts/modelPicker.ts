import { api } from './api.js';
import { byId } from './dom.js';
import type { SetupType } from './types.js';

/**
 * Fills the pre-annotation model menus from `/api/v1/models`.
 *
 * The catalogue is ultralytics' own asset registry, so a new family appears
 * here the moment the dependency is upgraded. These menus used to be sixty
 * hand-written `<option>` tags that had already fallen a release behind.
 */

/** Which task's weights suit a project: a segmentation project wants -seg. */
function taskFor(setupType: SetupType | undefined): string {
    switch (setupType) {
        case 'Segmentation':
        case 'Video Segmentation':
            return 'segment';
        case 'Oriented Bounding Box':
            return 'obb';
        case 'Classification':
            return 'classify';
        default:
            return 'detect';
    }
}

/** "yolo26n-seg.pt" -> "YOLO26 n (seg)" */
function label(weight: string): string {
    const stem = weight.replace(/\.pt$/, '');
    const match = stem.match(/^yolo(?:v)?(\d+)([nsmlx])?(?:-(.+))?$/);
    if (!match) return stem;
    const [, version, size, variant] = match;
    return `YOLO${version}${size ? ` ${size}` : ''}${variant ? ` (${variant})` : ''}`;
}

function fill(select: HTMLSelectElement, groups: Record<string, string[]>, placeholder: string): void {
    select.innerHTML = '';
    const blank = document.createElement('option');
    blank.value = '';
    blank.textContent = placeholder;
    select.appendChild(blank);

    for (const [groupLabel, weights] of Object.entries(groups)) {
        if (!weights.length) continue;
        const group = document.createElement('optgroup');
        group.label = groupLabel;
        for (const weight of weights) {
            const option = document.createElement('option');
            option.value = weight;
            option.textContent = label(weight);
            group.appendChild(option);
        }
        select.appendChild(group);
    }
}

/** Group weights by family so the menu stays navigable. */
function byFamily(weights: string[]): Record<string, string[]> {
    const groups: Record<string, string[]> = {};
    for (const weight of weights) {
        const match = weight.match(/^yolo(?:e-)?(?:v)?(\d+)/);
        const family = match ? `YOLO${match[1]}` : 'Other';
        (groups[family] ??= []).push(weight);
    }
    return groups;
}

export async function populateModelMenus(setupType?: SetupType): Promise<void> {
    const custom = byId<HTMLSelectElement>('custom-model-select');
    const zeroShot = byId<HTMLSelectElement>('dino-model');
    if (!custom && !zeroShot) return;

    try {
        const catalog = await api.models();

        if (custom) {
            const task = taskFor(setupType);
            fill(custom, byFamily(catalog.detectors[task] ?? []), 'Select Preset Model');
        }
        if (zeroShot) {
            const [tiny, base, ...weights] = catalog.open_vocabulary;
            fill(zeroShot, { 'Grounding DINO': [tiny, base], ...byFamily(weights) },
                 'Select Open Vocabulary Model');
            // Grounding DINO is named by size, not by a weight file.
            for (const option of Array.from(zeroShot.options)) {
                if (option.value === 'tiny') option.textContent = 'Grounding DINO Tiny';
                if (option.value === 'base') option.textContent = 'Grounding DINO Base';
            }
            zeroShot.value = 'tiny';
        }
    } catch (error) {
        const message = `Could not load models: ${(error as Error).message}`;
        for (const select of [custom, zeroShot]) {
            if (select) select.innerHTML = `<option value="">${message}</option>`;
        }
    }
}
