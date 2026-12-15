import { api } from './api.js';
import { classPicker, parseClasses } from './classPicker.js';
import { errorText, h, query, queryAll, requireId } from './dom.js';
import { createImporter, type ImportMedia } from './importHandler.js';
import { preferences } from './preferences.js';
import { DOMAINS, TASKS, type TaskDomain, type TaskGroup } from './projectCatalog.js';
import { bindSlider } from './slider.js';
import { hideLoadingOverlay, showLoadingOverlay } from './spinnerLoader.js';
import type { AnnotationFileSummary, SetupType, UpAxis } from './types.js';

/**
 * The new-project page: the project types in a searchable list, the chosen
 * one shown large, and the form that creates the project.
 */

const STILL = matchMedia('(prefers-reduced-motion: reduce)').matches;

/** What a project of this type imports. */
function mediaOf(setupType: SetupType): ImportMedia {
    if (setupType.includes('Video')) return 'videos';
    return setupType === '3D Scene' ? 'scenes' : 'images';
}

/**
 * A card animation. A video made by script autoplays only once its `muted`
 * property is set (the attribute is not enough), and not at all for those
 * who asked for less motion: they see its first frame.
 */
function play(video: HTMLVideoElement, clip: string): void {
    video.src = `/static/img/${clip}.mp4`;
    video.muted = true;
    if (!STILL) video.play().catch(() => {});
}

function clipElement(clip: string): HTMLVideoElement {
    const video = h('video', { loop: true, playsinline: true, preload: 'metadata', 'aria-hidden': 'true' });
    play(video, clip);
    return video;
}

function badge(text: string, kind: string): HTMLElement {
    return h('span', { class: `np-badge np-badge--${kind}` }, text);
}

function renderAnnotationSummary(container: HTMLElement, summary: AnnotationFileSummary): void {
    const files = [...summary.coco_files, ...summary.yolo_files];
    if (!files.length) {
        container.replaceChildren(h('p', { class: 'vf-hint' },
            'No annotation files in the upload: images will start unlabelled.'));
        return;
    }
    container.replaceChildren(
        h('p', {}, `${summary.annotated_images} annotated image(s) found in ${files.join(', ')}.`),
        h('ul', { class: 'class-mapping' }, ...Object.entries(summary.class_mapping).map(([source, target]) =>
            h('li', { class: target ? 'match' : 'no-match' },
              target ? `${source} → ${target}` : `${source}: no matching class, skipped`))),
    );
}

const root = requireId('new-project');
const list = requireId('task-list');
const search = requireId<HTMLInputElement>('task-search');
const hero = requireId('task-hero');
const heroVideo = h('video', { loop: true, playsinline: true, preload: 'auto', 'aria-hidden': 'true' });
query('.np-hero__media', hero).append(heroVideo);
const form = requireId<HTMLFormElement>('project-form');
const nameInput = requireId<HTMLInputElement>('project-name');
const classesInput = requireId<HTMLInputElement>('class-names');
const orgSelect = requireId<HTMLSelectElement>('project-org');
const fps = requireId<HTMLInputElement>('target-fps');
const createBtn = requireId<HTMLButtonElement>('create-btn');
const summary = requireId('annotation-summary');
const scenesMissing = root.dataset.scenesMissing;
classPicker(classesInput, requireId('class-picker')).render();

let setupType: SetupType = 'Bounding Box';
let uploadReady = false;
/** Only the latest annotation check may write its answer. */
let inspection = 0;

const importer = createImporter(requireId('create-zone'), (ready) => {
    uploadReady = ready;
    refresh();
    void inspectUpload();
});

/** Where a type sits: "Computer vision · 3D perception". */
function kicker(type: SetupType): string {
    for (const domain of DOMAINS) {
        const group = domain.groups.find((g) => g.types.includes(type));
        if (group) return `${domain.name} · ${group.name}`;
    }
    return '';
}

function rowFor(type: SetupType): HTMLButtonElement {
    const task = TASKS[type];
    const row = h('button', {
        type: 'button', class: 'np-row', 'data-type': type, 'aria-pressed': 'false',
        'data-search': [type, task.name, task.blurb, ...task.features, ...task.exports].join(' ').toLowerCase(),
    }, h('span', { class: 'np-thumb' }, clipElement(task.clip)), task.name,
    task.fresh ? badge('New', 'new') : null);
    if (type === '3D Scene' && scenesMissing) {
        row.disabled = true;
        row.title = `Needs the scenes extra: ${scenesMissing}`;
        row.append(badge('Extra', 'soon'));
    }
    row.addEventListener('click', () => choose(type));
    return row;
}

function groupFor(group: TaskGroup): HTMLElement {
    return h('div', { class: 'np-group' },
        h('p', { class: 'np-group__name' }, group.name),
        ...group.types.map(rowFor));
}

function domainFor(domain: TaskDomain): HTMLElement {
    return h('section', { class: 'np-domain', 'data-search': domain.name.toLowerCase() },
        h('h2', { class: 'np-domain__name' }, h('i', { class: `fa-solid fa-${domain.icon}`, 'aria-hidden': 'true' }),
          domain.name, domain.groups.length ? null : badge('Later', 'soon')),
        ...domain.groups.map(groupFor));
}

/** Show only what the search matches; a domain or group with nothing left goes too. */
function filter(): void {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    const matches = (text: string) => words.every((word) => text.includes(word));
    let any = false;
    for (const domain of queryAll('.np-domain', list)) {
        let shown = 0;
        for (const group of queryAll('.np-group', domain)) {
            const rows = queryAll('.np-row', group);
            rows.forEach((row) => { row.hidden = !matches(row.dataset.search); });
            const visible = rows.filter((row) => !row.hidden).length;
            group.hidden = visible === 0;
            shown += visible;
        }
        domain.hidden = shown === 0 && words.length > 0 && !matches(domain.dataset.search);
        any ||= !domain.hidden;
    }
    requireId('task-none').hidden = any;
}

function choose(type: SetupType): void {
    const before = mediaOf(setupType);
    setupType = type;
    const task = TASKS[type];
    queryAll<HTMLButtonElement>('.np-row[data-type]', list).forEach((row) => {
        const on = row.dataset.type === type;
        row.classList.toggle('is-on', on);
        row.setAttribute('aria-pressed', String(on));
    });
    play(heroVideo, task.clip);
    query('[data-kicker]', hero).textContent = kicker(type);
    query('[data-title]', hero).textContent = task.name;
    query('[data-blurb]', hero).textContent = task.blurb;
    query('[data-features]', hero).replaceChildren(...task.features.map((feature) => h('li', {}, feature)));
    query('[data-exports]', hero).replaceChildren(...task.exports.map((format) => h('span', {}, format)));

    const media = mediaOf(type);
    // Files already uploaded are of the other kind; start the data afresh.
    if (media !== before && importer.uploadId) importer.reset();
    importer.setMedia(media);
    requireId('fps-option').hidden = media !== 'videos';
    requireId('up-axis-option').hidden = media !== 'scenes';
    refresh();
    void inspectUpload();
}

/** Which annotation files came with the images, and how their classes map onto the project's. */
async function inspectUpload(): Promise<void> {
    const ticket = ++inspection;
    summary.replaceChildren();
    if (!uploadReady || !importer.uploadId || mediaOf(setupType) !== 'images' || setupType === 'Classification') return;
    try {
        const found = await api.uploads.inspectAnnotations(importer.uploadId, parseClasses(classesInput.value).join(','));
        if (ticket === inspection) renderAnnotationSummary(summary, found);
    } catch (error) {
        if (ticket === inspection) summary.textContent = `Could not read the annotation files: ${errorText(error)}`;
    }
}

/** Why the project cannot be created yet, or null when it can. */
function blocker(): string | null {
    if (!nameInput.value.trim()) return 'Name the project.';
    if (!parseClasses(classesInput.value).length) return 'Add at least one class.';
    if (!uploadReady) return 'Add some data and wait for the upload to finish.';
    return null;
}

function refresh(): void {
    const reason = blocker();
    createBtn.disabled = reason !== null;
    requireId('create-blocker').textContent = reason ?? '';
}

/** Up and down walk the rows that can be chosen, and choose as they go. */
list.addEventListener('keydown', (event) => {
    const steps: Record<string, number> = { ArrowDown: 1, ArrowUp: -1 };
    if (!(event.key in steps) && event.key !== 'Home' && event.key !== 'End') return;
    const rows = queryAll<HTMLButtonElement>('.np-row[data-type]', list).filter((row) => !row.hidden && !row.disabled);
    if (!rows.length) return;
    event.preventDefault();
    const at = rows.findIndex((row) => row === document.activeElement);
    const next = event.key === 'Home' ? 0
        : event.key === 'End' ? rows.length - 1
            : Math.min(rows.length - 1, Math.max(0, at + steps[event.key]));
    rows[next].focus();
    choose(rows[next].dataset.type as SetupType);
});

list.replaceChildren(...DOMAINS.map(domainFor));
search.addEventListener('input', filter);
form.addEventListener('input', refresh);
classesInput.addEventListener('change', () => void inspectUpload());
bindSlider(fps, requireId('fps-value'), (value) => `${value} fps`);

form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (blocker() !== null || !importer.uploadId) return;
    createBtn.disabled = true;
    showLoadingOverlay('Creating project…');
    try {
        const project = await api.projects.create({
            name: nameInput.value.trim(),
            description: requireId<HTMLTextAreaElement>('description').value,
            setup_type: setupType,
            classes: parseClasses(classesInput.value),
            upload_id: importer.uploadId,
            org: orgSelect.value || null,
            target_fps: Number(fps.value),
            up_axis: requireId<HTMLSelectElement>('up-axis').value as UpAxis,
        });
        if (project.rejected.length) {
            alert(`${project.name} was created. ${project.rejected.length} file(s) were skipped:\n`
                  + project.rejected.slice(0, 20).map((r) => `${r.filename}: ${r.reason}`).join('\n'));
        }
        location.href = '/dashboard/';
    } catch (error) {
        hideLoadingOverlay();
        alert(`Could not create the project: ${errorText(error)}`);
        createBtn.disabled = false;
    }
});

choose(setupType);
hideLoadingOverlay();
nameInput.focus();
// A free name to start from; without one the field stays empty to type in.
api.projects.suggestName().then((found) => {
    if (!nameInput.value) nameInput.value = found.name;
    refresh();
}, () => {});
api.orgs.list().then((orgs) => {
    // The workspace chosen in the top bar is where the project goes unless changed here.
    orgSelect.replaceChildren(...orgs.map((o) => new Option(
        o.personal ? 'My workspace' : o.name, o.slug, false, o.slug === preferences.workspace,
    )));
    requireId('project-org-group').hidden = orgs.length < 2;
}, (error) => console.error('Could not load workspaces:', errorText(error)));
