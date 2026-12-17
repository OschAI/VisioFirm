import { taskKey } from './annotypes/registry.js';
import { api } from './api.js';
import { classPicker, parseClasses } from './classPicker.js';
import { errorText, h, plural, query, queryAll, requireId } from './dom.js';
import { createImporter, type ImportMedia } from './importHandler.js';
import { preferences } from './preferences.js';
import { DOMAINS, TASKS, type TaskDomain, type TaskGroup } from './projectCatalog.js';
import { bindSlider } from './slider.js';
import { hideLoadingOverlay, showLoadingOverlay } from './spinnerLoader.js';
import type {
    AnnotationFileSummary, AnnotationTypeInfo, SetupType, TaskCreate, TemplateInfo, UpAxis,
} from './types.js';
import { vfAlert, vfPrompt } from './ui/dialog.js';
import { enhanceSelect, initSelects } from './ui/select.js';
import { setTip } from './ui/tooltip.js';
import { notify, notifyError } from './ui/tray.js';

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
    const ignored = summary.ignored_files;
    if (!files.length && !ignored.length) {
        container.replaceChildren(h('p', { class: 'vf-hint' },
            'No annotation files in the upload: images will start unlabelled.'));
        return;
    }
    const parts: HTMLElement[] = [];
    if (files.length) {
        parts.push(h('p', {}, `${summary.annotated_images} annotated image(s) found in ${files.join(', ')}.`));
        const mapping = Object.entries(summary.class_mapping);
        if (mapping.length) {
            parts.push(h('ul', { class: 'class-mapping' }, ...mapping.map(([source, target]) =>
                h('li', { class: target ? 'match' : 'no-match' },
                    target ? `${source} → ${target}` : `${source}: no matching class, skipped`))));
        }
    }
    if (ignored.length) {
        parts.push(h('div', { class: 'vf-callout annotation-ignored', role: 'status' },
            h('strong', {}, 'Skipped annotations'),
            h('ul', {}, ...ignored.map((item) =>
                h('li', {}, h('strong', {}, item.filename), `: ${item.reason}`)))));
    }
    container.replaceChildren(...parts);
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
/** The annotation types an image project's tasks can mix, once asked for. */
let mixable: AnnotationTypeInfo[] = [];
const taskRows = requireId('task-rows');
/** Only the latest annotation check may write its answer. */
let inspection = 0;
/** The template chosen in the gallery, or null for Custom. */
let template: TemplateInfo | null = null;
let templates: TemplateInfo[] = [];
let currentMedia: ImportMedia = 'images';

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
    }, h('span', { class: 'np-thumb' },
        task.clip ? clipElement(task.clip) : h('i', { class: 'fas fa-font np-thumb__icon', 'aria-hidden': 'true' })),
        task.name, task.fresh ? badge('New', 'new') : null);
    if (type === '3D Scene' && scenesMissing) {
        row.disabled = true;
        setTip(row, `Needs the scenes extra: ${scenesMissing}`);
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
    const section = requireId('templates-section');
    const custom = requireId<HTMLButtonElement>('template-custom');
    const customMatches = matches(custom.dataset.search ?? 'custom build from scratch');
    custom.hidden = Boolean(words.length) && !customMatches;
    const templateRows = queryAll<HTMLElement>('.np-template', requireId('template-rows'));
    let templatesShown = 0;
    for (const row of templateRows) {
        row.hidden = Boolean(words.length) && !matches(row.dataset.search ?? '');
        if (!row.hidden) templatesShown += 1;
    }
    section.hidden = Boolean(words.length) && templatesShown === 0 && !customMatches;
    if (words.length) any ||= templatesShown > 0 || customMatches;
    for (const domain of queryAll('.np-domain', list)) {
        let shown = 0;
        for (const group of queryAll('.np-group', domain)) {
            const rows = queryAll('.np-row', group);
            rows.forEach((row) => { row.hidden = !matches(row.dataset.search ?? ''); });
            const visible = rows.filter((row) => !row.hidden).length;
            group.hidden = visible === 0 && words.length > 0;
            shown += visible;
        }
        domain.hidden = shown === 0 && words.length > 0 && !matches(domain.dataset.search ?? '');
        any ||= !domain.hidden;
    }
    requireId('task-none').hidden = any;
}

function templateMedia(info: TemplateInfo): ImportMedia {
    if (info.media === 'video') return 'videos';
    return info.media === 'scene' ? 'scenes' : 'images';
}

function syncTemplateSelection(): void {
    const custom = requireId('template-custom');
    const customOn = template === null;
    custom.classList.toggle('is-on', customOn);
    custom.setAttribute('aria-pressed', String(customOn));
    for (const row of queryAll<HTMLButtonElement>('.np-template', requireId('template-rows'))) {
        const on = row.dataset.template === template?.key;
        row.classList.toggle('is-on', on);
        row.setAttribute('aria-pressed', String(on));
    }
}

function renderTemplates(): void {
    const host = requireId('template-rows');
    host.replaceChildren(...(templates.length ? templates.map((info) => {
        const tasks = info.document.tasks;
        const button = h('button', {
            type: 'button', class: 'np-row np-template', 'data-template': info.key, 'aria-pressed': 'false',
            'data-search': [info.name, info.description, info.media, 'template', ...tasks.map((task) => task.name ?? task.key)].join(' ').toLowerCase(),
            onclick: () => chooseTemplate(info),
        },
        h('span', { class: 'np-thumb np-thumb--text' },
            h('i', { class: `fas ${info.media === 'video' ? 'fa-film' : 'fa-layer-group'}`, 'aria-hidden': 'true' })),
        h('span', { class: 'np-template-name' },
            h('span', {}, info.name, !info.builtin ? h('span', { class: 'np-badge np-badge--new' }, 'Saved') : null),
            h('small', {}, info.description)));
        return button;
    }) : [h('p', { class: 'vf-hint' }, 'No templates yet.')]));
    syncTemplateSelection();
}

function mediaBox(): HTMLElement {
    return query('.np-hero__media', hero);
}

function chooseTemplate(info: TemplateInfo): void {
    template = info;
    syncTemplateSelection();
    queryAll<HTMLButtonElement>('.np-row[data-type]', list).forEach((row) => {
        row.classList.toggle('is-on', false);
        row.setAttribute('aria-pressed', 'false');
    });
    const media = templateMedia(info);
    const box = mediaBox();
    box.classList.remove('is-text');
    box.classList.add('is-template');
    heroVideo.pause();
    heroVideo.hidden = true;
    heroVideo.style.display = 'none';
    heroVideo.removeAttribute('src');
    query('[data-kicker]', hero).textContent = `Template · ${info.media}`;
    query('[data-title]', hero).textContent = info.name;
    query('[data-blurb]', hero).textContent = info.description;
    const tasks = info.document.tasks;
    const fields = info.document.fields;
    const columns = info.document.columns;
    const features = [
        `${tasks.length} task${tasks.length === 1 ? '' : 's'}: ${tasks.map((task) => task.name ?? task.key).join(', ')}`,
        ...(fields.length ? [`${fields.length} item field${fields.length === 1 ? '' : 's'}: ${fields.map((field) => field.key).join(', ')}`] : []),
        ...(columns.length ? [`${columns.length} custom column${columns.length === 1 ? '' : 's'}: ${columns.map((column) => column.name).join(', ')}`] : []),
        'Ready-made tasks, fields and columns you can change later in settings',
    ];
    query('[data-features]', hero).replaceChildren(...features.map((feature) => h('li', {}, feature)));
    query('[data-exports]', hero).replaceChildren(...tasks.map((task) => h('span', {}, task.type)));
    if (media !== currentMedia && importer.uploadId) importer.reset();
    currentMedia = media;
    importer.setMedia(media);
    requireId('fps-option').hidden = media !== 'videos';
    requireId('up-axis-option').hidden = media !== 'scenes';
    requireId('classes-option').hidden = true;
    requireId('tasks-option').hidden = true;
    requireId('ocr-language-option').hidden = true;
    refresh();
    void inspectUpload();
}

function choose(type: SetupType): void {
    if (template !== null) {
        template = null;
        syncTemplateSelection();
    }
    setupType = type;
    const task = TASKS[type];
    queryAll<HTMLButtonElement>('.np-row[data-type]', list).forEach((row) => {
        const on = row.dataset.type === type;
        row.classList.toggle('is-on', on);
        row.setAttribute('aria-pressed', String(on));
    });
    const mediaBox = query('.np-hero__media', hero);
    mediaBox.classList.remove('is-template');
    mediaBox.classList.toggle('is-text', !task.clip);
    if (task.clip) {
        heroVideo.hidden = false;
        heroVideo.style.display = '';
        play(heroVideo, task.clip);
    } else {
        heroVideo.pause();
        heroVideo.hidden = true;
        heroVideo.style.display = 'none';
        heroVideo.removeAttribute('src');
    }
    query('[data-kicker]', hero).textContent = kicker(type);
    query('[data-title]', hero).textContent = task.name;
    query('[data-blurb]', hero).textContent = task.blurb;
    query('[data-features]', hero).replaceChildren(...task.features.map((feature) => h('li', {}, feature)));
    query('[data-exports]', hero).replaceChildren(...task.exports.map((format) => h('span', {}, format)));

    const media = mediaOf(type);
    // Files already uploaded are of the other kind; start the data afresh.
    if (media !== currentMedia && importer.uploadId) importer.reset();
    currentMedia = media;
    importer.setMedia(media);
    requireId('fps-option').hidden = media !== 'videos';
    requireId('up-axis-option').hidden = media !== 'scenes';
    const several = type === 'Multi-task';
    const ocr = type === 'Text Recognition (OCR)';
    requireId('classes-option').hidden = several;
    requireId('tasks-option').hidden = !several;
    requireId('ocr-language-option').hidden = !ocr;
    requireId('classes-hint').textContent = ocr
        ? 'Optional: entity types such as phone number or address. Leave empty to label every line "text".'
        : 'Separate with commas. The order sets their numbering in a YOLO export.';
    requireId('classes-req').hidden = ocr;
    if (several && !taskRows.childElementCount) void startTasks();
    refresh();
    void inspectUpload();
}

/** Which annotation files came with the images, and how their classes map onto the project's. */
async function inspectUpload(): Promise<void> {
    const ticket = ++inspection;
    summary.replaceChildren();
    if (!uploadReady || !importer.uploadId || template !== null || mediaOf(setupType) !== 'images'
        || setupType === 'Classification' || setupType === 'Multi-task' || setupType === 'Text Recognition (OCR)') return;
    try {
        const found = await api.uploads.inspectAnnotations(importer.uploadId, parseClasses(classesInput.value).join(','));
        if (ticket === inspection) renderAnnotationSummary(summary, found);
    } catch (error) {
        if (ticket === inspection) summary.textContent = `Could not read the annotation files: ${errorText(error)}`;
    }
}

/** One task of a Multi-task project: its type, its name and its classes. */
function taskRow(type: string, name: string): HTMLElement {
    const select = h('select', { class: 'vf-select', 'aria-label': 'Annotation type', 'data-task-type': '' },
        ...mixable.map((t) => h('option', { value: t.key }, t.label)));
    select.value = type;
    const row = h('div', { class: 'np-task' },
        select,
        h('input', { type: 'text', class: 'vf-input', 'aria-label': 'Task name', 'data-task-name': '',
                     value: name, placeholder: 'Objects' }),
        h('input', { type: 'text', class: 'vf-input', 'aria-label': 'Classes', 'data-task-classes': '',
                     placeholder: 'car, truck, person', autocomplete: 'off' }),
        h('button', { type: 'button', class: 'vf-btn vf-btn--sm vf-btn--ghost', 'aria-label': `Remove ${name || 'task'}`,
                      'data-tip': `Remove ${name || 'task'}`, 'data-tip-side': 'left',
                      onclick: () => { row.remove(); refresh(); } },
          h('i', { class: 'fas fa-xmark', 'aria-hidden': 'true' })));
    enhanceSelect(select);
    return row;
}

/** Two tasks to start from: objects and the image's class. */
async function startTasks(): Promise<void> {
    if (!mixable.length) {
        try {
            mixable = (await api.annotationTypes()).filter((t) => t.shares.includes('image'));
        } catch (error) {
            summary.textContent = `Could not load the annotation types: ${errorText(error)}`;
            return;
        }
    }
    if (!taskRows.childElementCount) {
        taskRows.append(taskRow('box', 'Objects'), taskRow('classification', 'Weather'));
    }
    refresh();
}

/** The tasks as the form has them, each with a key no earlier one took. */
function tasksOf(): TaskCreate[] {
    const tasks: TaskCreate[] = [];
    for (const row of queryAll('.np-task', taskRows)) {
        const name = query<HTMLInputElement>('[data-task-name]', row).value.trim();
        tasks.push({
            key: taskKey(name, tasks.map((task) => task.key)),
            type: query<HTMLSelectElement>('[data-task-type]', row).value,
            name,
            classes: parseClasses(query<HTMLInputElement>('[data-task-classes]', row).value),
        });
    }
    return tasks;
}

/** Why the tasks cannot be created as they are, or null. */
function taskBlocker(): string | null {
    const tasks = tasksOf();
    if (!tasks.length) return 'Add a task.';
    if (tasks.some((task) => !task.name)) return 'Name every task.';
    if (tasks.some((task) => !task.classes.length)) return 'Give every task at least one class.';
    return null;
}

/** Why the project cannot be created yet, or null when it can. */
function blocker(): string | null {
    if (!nameInput.value.trim()) return 'Name the project.';
    if (template === null) {
        if (setupType === 'Multi-task') {
            const reason = taskBlocker();
            if (reason) return reason;
        } else if (setupType !== 'Text Recognition (OCR)' && !parseClasses(classesInput.value).length) {
            return 'Add at least one class.';
        }
    }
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
requireId('add-task').addEventListener('click', () => {
    taskRows.append(taskRow('box', ''));
    refresh();
});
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
            ...(template
                ? { template: template.key }
                : {
                    setup_type: setupType,
                    ...(setupType === 'Multi-task'
                        ? { tasks: tasksOf() }
                        : { classes: parseClasses(classesInput.value) }),
                    ...(setupType === 'Text Recognition (OCR)'
                        ? { ocr_language: requireId<HTMLInputElement>('ocr-language').value.trim() || 'en' }
                        : {}),
                }),
            upload_id: importer.uploadId,
            org: orgSelect.value || null,
            target_fps: Number(fps.value),
            up_axis: requireId<HTMLSelectElement>('up-axis').value as UpAxis,
        });
        if (project.rejected.length) {
            hideLoadingOverlay();
            await vfAlert({
                title: `${project.name} was created`, tone: 'warn',
                body: `${plural(project.rejected.length, 'file')} could not be imported:`,
                items: project.rejected.map((r) => `${r.filename}: ${r.reason}`),
            });
        }
        location.href = '/dashboard/';
    } catch (error) {
        hideLoadingOverlay();
        notifyError('Could not create the project', error);
        createBtn.disabled = false;
    }
});

requireId('template-custom').addEventListener('click', () => {
    template = null;
    syncTemplateSelection();
    choose(setupType);
});
const importFile = requireId<HTMLInputElement>('template-import-file');
requireId('template-import').addEventListener('click', () => importFile.click());
importFile.addEventListener('change', () => {
    const file = importFile.files?.[0];
    importFile.value = '';
    if (!file) return;
    void (async () => {
        try {
            const raw = JSON.parse(await file.text()) as Record<string, unknown>;
            if (!raw || typeof raw !== 'object' || !Array.isArray(raw.tasks) || !Array.isArray(raw.fields)) {
                throw new Error('project.json needs tasks and fields lists');
            }
            const suggested = file.name.replace(/\.json$/i, '');
            const name = await vfPrompt({
                title: 'Import project.json',
                label: 'Template name',
                value: suggested,
                validate: (value) => (value ? null : 'Name the template'),
            });
            if (!name) return;
            const created = await api.templates.create({
                name,
                description: `Imported from ${file.name}`,
                document: raw as unknown as TemplateInfo['document'],
            });
            templates = [...templates, created];
            renderTemplates();
            chooseTemplate(created);
            notify({ tone: 'ok', title: `Imported "${created.name}"`, body: 'Add data and create the project.' });
        } catch (error) {
            notifyError('Could not import project.json', error);
        }
    })();
});
initSelects();
choose(setupType);
syncTemplateSelection();
api.templates.list().then((list) => {
    templates = list;
    renderTemplates();
    filter();
}, (error) => console.error('Could not load the templates:', errorText(error)));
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
