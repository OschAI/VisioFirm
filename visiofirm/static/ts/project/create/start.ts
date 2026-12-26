/**
 * The new-project page: the project types in a searchable list, the chosen
 * one shown large, and the form that creates the project.
 */
import { api } from '../../core/api.js';
import { editorOf } from '../../core/api/paths.js';
import { plural, requireId } from '../../core/dom.js';
import { preferences } from '../../core/preferences.js';
import type { UpAxis } from '../../core/types.js';
import { vfAlert } from '../../ui/dialog.js';
import { initSelects } from '../../ui/select.js';
import { bindSlider } from '../../ui/slider.js';
import { hideLoadingOverlay, showLoadingOverlay } from '../../ui/spinner.js';
import { notifyError } from '../../ui/tray.js';
import { classPicker, joinClasses, parseClasses } from '../classPicker.js';
import { createImporter } from '../importZone.js';
import { attributesOf, inspectUpload, onTake } from './annotationFiles.js';
import { chooseType, chosen, mediaOf, onChoice } from './choice.js';
import { initTaskRows, startTasks, taskBlocker, tasksOf } from './taskRows.js';
import { initTemplates } from './templates.js';
import './typeList.js';

const OCR = 'Text Recognition (OCR)';
const SEVERAL = 'Multi-task';
const UP_AXES: readonly UpAxis[] = ['auto', '+z', '+y', '-y'];

const form = requireId<HTMLFormElement>('project-form');
const nameInput = requireId<HTMLInputElement>('project-name');
const classesInput = requireId<HTMLInputElement>('class-names');
const orgSelect = requireId<HTMLSelectElement>('project-org');
const fps = requireId<HTMLInputElement>('target-fps');
const createBtn = requireId<HTMLButtonElement>('create-btn');

let uploadReady = false;
/** The project is being made. */
let creating = false;

const importer = createImporter(requireId('create-zone'), (ready) => {
    uploadReady = ready;
    refresh();
    inspect();
});
const inspect = (): void => void inspectUpload(uploadReady ? importer.uploadId : null, parseClasses(classesInput.value));

/** Why the project cannot be created yet, or null when it can. */
function blocker(): string | null {
    if (!nameInput.value.trim()) return 'Name the project.';
    const { type, template } = chosen();
    if (template === null) {
        if (type === SEVERAL) {
            const reason = taskBlocker();
            if (reason) return reason;
        } else if (type !== OCR && !parseClasses(classesInput.value).length) {
            return 'Add at least one class.';
        }
    }
    if (!uploadReady) return 'Add some data and wait for the upload to finish.';
    return null;
}

function refresh(): void {
    const reason = blocker();
    createBtn.disabled = creating || reason !== null;
    requireId('create-blocker').textContent = reason ?? '';
}

/** The parts of the form that such a project has. */
function showOptions(): void {
    const choice = chosen();
    const media = mediaOf(choice);
    // Files already uploaded are of the other kind; start the data afresh.
    if (media !== currentMedia && importer.uploadId) importer.reset();
    currentMedia = media;
    importer.setMedia(media);
    const type = choice.template ? null : choice.type;
    requireId('fps-option').hidden = media !== 'videos';
    requireId('up-axis-option').hidden = media !== 'scenes';
    requireId('classes-option').hidden = !type || type === SEVERAL;
    requireId('tasks-option').hidden = type !== SEVERAL;
    requireId('ocr-language-option').hidden = type !== OCR;
    requireId('classes-req').hidden = type === OCR;
    requireId('classes-hint').textContent = type === OCR
        ? 'Optional: entity types such as phone number or address. Leave empty to give every line the class "text".'
        : 'Separate with commas. The order sets their numbering in a YOLO export.';
    if (type === SEVERAL) void startTasks();
    refresh();
    inspect();
}
let currentMedia = mediaOf(chosen());

/** What the form says of the project's type: a template, or a type with its classes or tasks. */
function setup(): Record<string, unknown> {
    const { type, template } = chosen();
    if (template) return { template: template.key };
    if (type === SEVERAL) return { setup_type: type, tasks: tasksOf() };
    return {
        setup_type: type,
        classes: parseClasses(classesInput.value),
        attributes: attributesOf(parseClasses(classesInput.value)),
        ...(type === OCR ? { ocr_language: requireId<HTMLInputElement>('ocr-language').value.trim() || 'en' } : {}),
    };
}

async function create(uploadId: string): Promise<void> {
    const upAxis = requireId<HTMLSelectElement>('up-axis').value;
    const name = nameInput.value.trim();
    const project = await api.projects.create({
        name,
        description: requireId<HTMLTextAreaElement>('description').value,
        ...setup(),
        upload_id: uploadId,
        org: orgSelect.value || null,
        target_fps: Number(fps.value),
        up_axis: UP_AXES.find((axis) => axis === upAxis) ?? 'auto',
    });
    if (project.rejected.length) {
        hideLoadingOverlay();
        await vfAlert({
            title: `${name} was created`, tone: 'warn',
            body: `${plural(project.rejected.length, 'file')} could not be imported:`,
            items: project.rejected.map((r) => `${r.filename}: ${r.reason}`),
        });
    }
    // On to the annotating: what was just made need not be looked for among the others.
    location.href = editorOf(project.name);
}

form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const { uploadId } = importer;
    if (creating || blocker() !== null || !uploadId) return; // the reason is beside the button
    creating = true;
    refresh();
    showLoadingOverlay('Creating project…');
    try {
        await create(uploadId);
    } catch (error) {
        hideLoadingOverlay();
        notifyError('Could not create the project', error);
        creating = false;
        refresh();
    }
});

/** Where the project goes: the workspace chosen in the top bar, else the person's own, unless changed here. */
async function loadWorkspaces(): Promise<void> {
    try {
        const orgs = await api.orgs.list();
        const chosen = orgs.find((o) => o.slug === preferences.workspace) ?? orgs.find((o) => o.personal);
        orgSelect.replaceChildren(...orgs.map((o) => new Option(
            o.personal ? 'My workspace' : o.name, o.slug, false, o === chosen,
        )));
        requireId('project-org-group').hidden = orgs.length < 2;
    } catch (error) {
        notifyError('Could not load your workspaces', error, { retry: () => void loadWorkspaces() });
    }
}

classPicker(classesInput, requireId('class-picker')).render();
initTaskRows(refresh);
form.addEventListener('input', refresh);
classesInput.addEventListener('change', inspect);
onTake((names) => {
    classesInput.value = joinClasses(names);
    classesInput.dispatchEvent(new Event('input', { bubbles: true }));
    inspect();
    classesInput.focus();
});
bindSlider(fps, requireId('fps-value'), (value) => `${value} fps`);
initSelects();
onChoice(showOptions);
initTemplates();
chooseType();
hideLoadingOverlay();
nameInput.focus();
// A free name to start from; without one the field stays empty to type in.
api.projects.suggestName().then((found) => {
    if (!nameInput.value) nameInput.value = found.name;
    refresh();
}, (): void => undefined);
void loadWorkspaces();
