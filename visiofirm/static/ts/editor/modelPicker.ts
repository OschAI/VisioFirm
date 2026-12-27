import { api } from '../core/api.js';
import { byId } from '../core/dom.js';
import { refreshSelect } from '../ui/select.js';
import { menuSays } from '../ui/listState.js';
import type { ModelTask } from '../core/annotypes/registry.js';
import type { ModelCatalog } from '../core/types.js';

/** Said where models would stand, while nobody is there to run them. */
export const NO_WORKER = 'No worker is running';
const NONE_INSTALLED = 'No model installed for this task';

/**
 * Fills the pre-annotation model menus from `/api/v1/models`.
 *
 * The catalogue is ultralytics' own asset registry, so a new family appears
 * here the moment the dependency is upgraded. These menus used to be sixty
 * hand-written `<option>` tags that had already fallen a release behind.
 *
 * Two menus: open-vocabulary models (Grounding DINO, YOLOE, YOLO-World),
 * which are prompted with the project's class names, and pretrained
 * fixed-class models for the project's task, grouped by the dataset they
 * were trained on. A custom weight is typed as a path, not picked.
 */

/** What a weight's suffix means, where the suffix alone would mislead. */
const VARIANTS: Record<string, string> = {
    'text': 'text regions',            // finds writing, as oriented boxes -- not text prompts
    'seg-pf': 'prompt-free',           // YOLOE's built-in vocabulary
    'objv1-150': '',
    'sem': '',
    'sem-ade20k': '',
    'objv1-seg': 'seg',
    'oiv7': '',
    'spp': 'SPP',
    'tiny': 'tiny',
};

const SIZES: Record<string, string> = { n: 'nano', s: 'small', m: 'medium', l: 'large', x: 'extra large',
                                         t: 'tiny', b: 'base', c: 'compact', e: 'extended' };

/** "yolo26n-seg.pt" -> "YOLO26 nano · seg"; "yoloe-26s-seg-pf.pt" -> "YOLOE-26 small · prompt-free" */
export function label(weight: string): string {
    if (weight === 'tiny') return 'Grounding DINO Tiny';
    if (weight === 'base') return 'Grounding DINO Base';
    if (weight === 'eomt-small-coco') return 'EoMT small';
    if (weight === 'eomt-large-ade') return 'EoMT large';
    if (weight === 'upernet-convnext-tiny') return 'UperNet ConvNeXt-T';
    if (weight === 'segformer-b0-ade') return 'SegFormer-B0';
    const detr = weight.match(/^rtdetr-v2-r(\d+)$/);
    if (detr) return `RT-DETRv2 R${detr[1]}`;
    // "u" marks ultralytics' anchor-free retrains of YOLOv3/v5, and "6" the
    // P6 (1280 px) variants; neither is a size.
    const stem = weight.replace(/\.pt$/, '').replace(/u(?=$|-)/, '');
    const match = stem.match(/^yolo(e-)?(v)?(\d+)([nsmlxtbce])?(6)?(?:-(.+))?$/);
    if (!match) return stem;
    const [, yoloe, v, version, size, p6, variant] = match;
    const family = yoloe ? `YOLOE-${version}` : `YOLO${v && Number(version) < 11 ? 'v' : ''}${version}`;
    const shown = variant === undefined ? '' : (VARIANTS[variant] ?? variant);
    return [`${family}${size ? ` ${SIZES[size] ?? size}` : ''}${p6 ? ' P6' : ''}`, shown]
        .filter(Boolean).join(' · ');
}

/** Which dataset a fixed-class weight was trained on, for grouping and the hint. */
function dataset(weight: string, task: string): string {
    if (weight.includes('-objv1')) return 'Objects365 · 365 classes';
    if (weight.includes('-oiv7')) return 'Open Images V7 · 600 classes';
    if (weight.endsWith('-text.pt')) return 'Text regions · 1 class';
    if (task === 'obb') return 'DOTA aerial · 15 classes';
    if (task === 'classify') return 'ImageNet · 1000 classes';
    if (task === 'pose') return 'COCO · 17 keypoints';
    if (weight === 'eomt-small-coco') return 'COCO panoptic · 127 classes';
    if (task === 'semantic') {
        return weight.endsWith('-sem.pt') ? 'Cityscapes streets · 19 classes' : 'ADE20K scenes · 150 classes';
    }
    return 'COCO · 80 classes';
}

function family(weight: string): string {
    if (weight === 'tiny' || weight === 'base') return 'Grounding DINO';
    if (weight.startsWith('rtdetr')) return 'RT-DETRv2';
    if (weight.startsWith('eomt')) return 'EoMT';
    if (weight.startsWith('upernet')) return 'UperNet';
    if (weight.startsWith('segformer')) return 'SegFormer';
    const match = weight.match(/^yolo(e-)?(v)?(\d+)/);
    if (!match) return 'Other';
    if (match[1]) return `YOLOE-${match[3]}`;
    if (weight.includes('-world')) return 'YOLO-World';
    return `YOLO${match[2] && Number(match[3]) < 11 ? 'v' : ''}${match[3]}`;
}

/** Newest family first, then the sizes in ultralytics' order. */
function grouped(weights: string[], key: (w: string) => string): Record<string, string[]> {
    const groups: Record<string, string[]> = {};
    for (const weight of weights) (groups[key(weight)] ??= []).push(weight);
    return groups;
}

function fill(select: HTMLSelectElement, groups: Record<string, string[]>): void {
    select.innerHTML = '';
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

/** One line on what the selected open-vocabulary model does differently. */
export function describeOpenVocabulary(weight: string): string {
    if (weight === 'tiny' || weight === 'base') {
        return 'Best with descriptive phrases ("red car", "person wearing a helmet"). The slowest option; '
            + 'gives boxes, and masks come from the segmenter.';
    }
    if (weight.includes('-seg-pf')) {
        return 'Prompt-free: detects from a built-in vocabulary of thousands of classes, then keeps those '
            + 'named like yours. Returns its own masks.';
    }
    if (weight.startsWith('yoloe')) {
        return 'Real-time and prompted with your class names. Returns its own masks, so segmentation '
            + 'projects need no extra step.';
    }
    if (weight.includes('-world')) {
        return 'Real-time and prompted with your class names. Gives boxes; masks come from the segmenter.';
    }
    return '';
}

export function describePretrained(weight: string, task: ModelTask): string {
    if (!weight) return '';
    if (weight.endsWith('-text.pt')) {
        return 'Finds regions of written text as rotated boxes, under the class name "text".';
    }
    if (weight.startsWith('segformer')) {
        return 'Gives every pixel one of ADE20K\'s 150 classes; small and fast. NVIDIA\'s licence '
            + 'allows non-commercial use only.';
    }
    if (task === 'semantic') {
        return `Gives every pixel one of ${dataset(weight, task).replace(' · ', '\'s ')}. Name your `
            + 'classes as that dataset does ("road", "sky", "person") for them to be kept.';
    }
    return `Trained on ${dataset(weight, task).replace(' · ', ' (')}). Name your classes as that dataset does `
        + '("person", "car") for them to be found.';
}

/** The headline for the pretrained card: the data set, where all models of the project's task share one. */
export function pretrainedTitle(task: ModelTask): string {
    if (task === 'obb') return 'Pretrained (DOTA)';
    if (task === 'classify') return 'Pretrained (ImageNet)';
    if (task === 'pose') return 'Pretrained (COCO pose)';
    if (task === 'semantic') return 'Pretrained (scenes)';
    return 'Pretrained';
}

/** Why a job can use no model of a kind, which an extra of VisioFirm installs. */
function whyNone(catalog: ModelCatalog, extra: 'inference' | 'ultralytics'): string {
    if (catalog.workers === null) return `None installed: needs visiofirm[${extra}]`;
    return catalog.workers ? `Not on every worker: needs visiofirm[${extra}] there` : NO_WORKER;
}

/** The families a source card advertises: only what a job can run. */
function advertise(id: string, weights: string[], none: string): void {
    const element = byId(id);
    if (!element) return;
    const families = [...new Set(weights.map(family))];
    element.textContent = families.length
        ? families.slice(0, 3).join(' · ') + (families.length > 3 ? ' …' : '')
        : none;
}

/** The preferred first choice: the small model of the newest family. */
function preferred(weights: string[], pattern: RegExp): string {
    return weights.find((w) => pattern.test(w)) ?? weights[0] ?? '';
}

/** Fill the menus with the models for a task; until then they say that they load, or that they could not.
 *  Returns how many workers there are to run one; null: the server does. */
export async function populateModelMenus(task: ModelTask): Promise<number | null> {
    const pretrained = byId<HTMLSelectElement>('custom-model-select');
    const open = byId<HTMLSelectElement>('dino-model');
    if (!pretrained && !open) return null;
    const cards = [byId('pa-pretrained-families'), byId('pa-open-families')];
    const picked = [pretrained?.value ?? '', open?.value ?? ''];
    for (const select of [pretrained, open]) menuSays(select, 'Loading models…');
    for (const card of cards) if (card) card.textContent = 'Loading models…';

    try {
        const catalog = await api.models();

        if (pretrained) {
            const weights = catalog.detectors[task] ?? [];
            advertise('pa-pretrained-families', weights, whyNone(catalog, task === 'detect' || task === 'semantic' ? 'inference' : 'ultralytics'));
            const [previous] = picked;
            // Grouped by training set first (COCO, then Objects365 …), then
            // by family, so the COCO models come first.
            const groups: Record<string, string[]> = {};
            for (const [set, inSet] of Object.entries(grouped(weights, (w) => dataset(w, task)))) {
                for (const [fam, list] of Object.entries(grouped(inSet, family))) {
                    groups[`${fam} — ${set}`] = list;
                }
            }
            fill(pretrained, groups);
            if (!weights.length) menuSays(pretrained, catalog.workers === 0 ? NO_WORKER : NONE_INSTALLED);
            pretrained.value = weights.includes(previous)
                ? previous : preferred(weights.filter((w) => dataset(w, task).startsWith('COCO')
                                                         || task === 'obb' || task === 'classify'
                                                         || task === 'semantic'),
                                       /^(yolo26s|eomt-small)/);
        }
        if (open) {
            const [, previous] = picked;
            advertise('pa-open-families', catalog.open_vocabulary, whyNone(catalog, 'inference'));
            fill(open, grouped(catalog.open_vocabulary, family));
            if (!catalog.open_vocabulary.length) menuSays(open, catalog.workers === 0 ? NO_WORKER : NONE_INSTALLED);
            open.value = catalog.open_vocabulary.includes(previous) ? previous : (catalog.open_vocabulary[0] ?? '');
        }
        for (const select of [pretrained, open]) if (select) refreshSelect(select);
        return catalog.workers;
    } catch (error) {
        for (const select of [pretrained, open]) menuSays(select, 'Could not load the models');
        for (const card of cards) if (card) card.textContent = '';
        throw error;
    }
}
