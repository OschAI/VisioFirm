/** Which annotation files came with the images, how their classes map onto the project's, and taking theirs over. */
import { api } from '../../core/api.js';
import { errorText, h, plural, requireId } from '../../core/dom.js';
import { latest } from '../../core/latest.js';
import type { AnnotationFileSummary, AttributeDef, FoundClass, SetupType } from '../../core/types.js';
import { joinClasses } from '../classPicker.js';
import { chosen, mediaOf } from './choice.js';

const summary = requireId('annotation-summary');
/** Types whose annotations do not come from files. */
const WITHOUT: readonly SetupType[] = ['Classification', 'Multi-task', 'Text Recognition (OCR)'];
const LISTED = 12;

/** The attributes taken over from the files of one upload, by class. */
let taken = new Map<string, AttributeDef[]>();
let takenFrom: string | null = null;
let take: (names: string[]) => void = () => undefined;

/** Where the classes go when somebody takes those of the files. */
export function onTake(put: (names: string[]) => void): void {
    take = put;
}

/** The attributes that these of the project's classes get. */
export function attributesOf(classes: readonly string[]): Record<string, AttributeDef[]> {
    return Object.fromEntries(classes.flatMap((name) => {
        const attributes = taken.get(name);
        return attributes?.length ? [[name, attributes]] : [];
    }));
}

const firstOf = (names: readonly string[]): string =>
    `${names.slice(0, LISTED).join(', ')}${names.length > LISTED ? ` and ${names.length - LISTED} more` : ''}`;

function attributeText({ key, options }: AttributeDef): string {
    return options?.length ? `${key} (${firstOf(options)})` : key;
}

/** What the files list, with the one click that takes it; nothing more when it is taken. */
function offer(found: readonly FoundClass[], classes: readonly string[]): HTMLElement {
    const names = found.map((item) => item.name);
    const withAttributes = found.filter((item) => item.attributes.length);
    const same = names.length === classes.length && names.every((name, i) => name === classes[i]);
    const all = same && withAttributes.every((item) => taken.has(item.name));
    const what = withAttributes.length ? 'classes and attributes' : 'classes';
    return h('div', { class: 'files-offer' },
        h('p', {}, `The files list ${names.length} ${names.length === 1 ? 'class' : 'classes'}: ${joinClasses(names.slice(0, LISTED))}${names.length > LISTED ? ` and ${names.length - LISTED} more` : ''}.`),
        withAttributes.length ? h('ul', {}, ...withAttributes.slice(0, LISTED).map((item) =>
            h('li', {}, h('strong', {}, item.name), `: ${item.attributes.map(attributeText).join(', ')}`))) : null,
        all
            ? h('p', { class: 'vf-hint', role: 'status' }, `The project gets these ${what}.`)
            : h('button', {
                type: 'button', class: 'vf-btn vf-btn--sm', id: 'take-classes',
                onclick: () => {
                    taken = new Map(found.map((item) => [item.name, item.attributes]));
                    take(names);
                },
            }, `Use these ${what}`));
}

function show(found: AnnotationFileSummary, classes: readonly string[]): void {
    const files = [...found.coco_files, ...found.yolo_files];
    const ignored = found.ignored_files;
    if (!files.length && !ignored.length) {
        summary.replaceChildren(h('p', { class: 'vf-hint' },
            'No annotation files in the upload: the images start without annotations.'));
        return;
    }
    const parts: HTMLElement[] = [];
    if (files.length) {
        parts.push(h('p', {}, `${plural(found.annotated_images, 'annotated image')} found in ${firstOf(files)}.`));
        const mapping = Object.entries(found.class_mapping);
        if (mapping.length && classes.length) {
            parts.push(h('ul', { class: 'class-mapping' }, ...mapping.map(([source, target]) =>
                h('li', { class: target ? 'match' : 'no-match' },
                    target ? `${source} → ${target}` : `${source}: no matching class, left out`))));
        }
        if (found.classes.length) parts.push(offer(found.classes, classes));
    }
    if (ignored.length) {
        parts.push(h('div', { class: 'vf-callout annotation-ignored', role: 'status' },
            h('strong', {}, 'Skipped annotations'),
            h('ul', {}, ...ignored.map((item) =>
                h('li', {}, h('strong', {}, item.filename), `: ${item.reason}`)))));
    }
    summary.replaceChildren(...parts);
}

const checks = latest();

/** Look into an upload that is ready, or empty the summary. */
export async function inspectUpload(uploadId: string | null, classes: readonly string[]): Promise<void> {
    const isLatest = checks.begin();
    summary.replaceChildren();
    if (uploadId !== takenFrom) taken = new Map();
    takenFrom = uploadId;
    const choice = chosen();
    if (!uploadId || choice.template || mediaOf(choice) !== 'images' || WITHOUT.includes(choice.type)) return;
    try {
        const found = await api.uploads.inspectAnnotations(uploadId, classes);
        if (isLatest()) show(found, classes);
    } catch (error) {
        if (isLatest()) summary.textContent = `Could not read the annotation files: ${errorText(error)}`;
    }
}
