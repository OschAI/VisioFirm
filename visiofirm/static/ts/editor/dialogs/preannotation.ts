/**
 * The AI pre-annotation dialog: pick where proposals come from (an
 * open-vocabulary model, a pretrained fixed-class model, or your own
 * weights), the model, the device and a confidence floor. Run hands the job
 * to the activity tray, so the image stays in reach while it works.
 *
 * Proposals are for the task being worked on: its classes, and models of its
 * kind (CLIP for an image's class, detectors or segmenters for objects). The
 * page has the controls of the kinds its project needs, so some may be missing.
 *
 * Open vocabulary goes to the server as ``mode: "zero-shot"``; pretrained and
 * custom weights both as ``mode: "custom-model"``, which is all the server
 * needs to know: the weight name or path says which.
 */
import { api } from '../../core/api.js';
import { byId, h, queryAll, query, requireId, requireQuery, setPicked } from '../../core/dom.js';
import { initModal } from '../../ui/modal.js';
import { menuSays } from '../../ui/listState.js';
import { refreshSelect } from '../../ui/select.js';
import { asDecimal, bindSlider } from '../../ui/slider.js';
import { modelName } from '../../core/modelNames.js';
import { NO_WORKER, describeOpenVocabulary, describePretrained, populateModelMenus, pretrainedTitle } from '../modelPicker.js';
import { work } from '../state/task.js';
import { startRun, type ProposalsPage, type StartRequest } from './preannotationJob.js';

const SOURCES = ['open', 'pretrained', 'custom', 'clip'] as const;
type Source = typeof SOURCES[number];

const modal = (): HTMLElement => requireId('ai-preannotator-modal');
const openSelect = (): HTMLSelectElement | null => byId<HTMLSelectElement>('dino-model');
const pretrainedSelect = (): HTMLSelectElement | null => byId<HTMLSelectElement>('custom-model-select');
const pathInput = (): HTMLInputElement | null => byId<HTMLInputElement>('model-path-input');
const modeInput = (): HTMLInputElement => requireId<HTMLInputElement>('mode');
const deviceInput = (): HTMLInputElement => requireId<HTMLInputElement>('processing-unit');

let source: Source = 'open';
/** `alone`: they loaded, and no worker is there to run a job. */
let menus: 'loading' | 'ready' | 'failed' | 'alone' = 'loading';
/** The source last picked for objects, kept while an image-class task is worked on. */
let objectSource: Source = 'open';

const readsText = (): boolean => work.type.models === 'ocr';

// ---------------------------------------------------------------- the task

/** The source its kind of model leaves: poses have no open vocabulary, an image's class only CLIP. */
function settleSource(): void {
    if (work.type.models === 'pose') objectSource = 'pretrained';
    else if (source !== 'clip') objectSource = source;
    source = readsText() || work.type.perItem ? 'clip' : objectSource;
}

/** The dialog follows the active task: its sections, its kind of model and its classes. */
function followTask(): void {
    const title = byId('pa-pretrained-title');
    if (title) title.textContent = pretrainedTitle(work.type.models);
    const scope = readsText() ? 'ocr' : (work.type.perItem ? 'item' : 'object');
    for (const section of queryAll('[data-scope]', modal())) section.hidden = section.dataset.scope !== scope;
    const openCard = query('.pa-source[data-source="open"]', modal());
    if (openCard) openCard.hidden = work.type.models === 'pose';
    requireId('pa-settings').hidden = readsText();
    settleSource();
    if (readsText()) followTextTask();
    showClasses();
}

/** What the text task is set to read by default. */
function followTextTask(): void {
    for (const pane of queryAll('[data-pane]', modal())) pane.hidden = true;
    const config = work.task.config ?? {};
    const granularity = byId<HTMLSelectElement>('ocr-granularity');
    if (granularity && typeof config.granularity === 'string') granularity.value = config.granularity;
    const languages = byId<HTMLInputElement>('ocr-languages');
    if (languages) languages.value = typeof config.language === 'string' ? config.language : 'en';
}

function showClasses(): void {
    const chips = Object.entries(work.colours).map(([name, colour]) => {
        const chip = h('span', { class: 'pa-class' }, name);
        if (colour) chip.style.setProperty('--dot', colour);
        return chip;
    });
    requireId('pa-classes').replaceChildren(...(chips.length ? chips : [h('span', { class: 'pa-empty' }, readsText()
        ? 'No entity classes: lines are labelled "text".' : 'This task has no classes yet: add some first.')]));
}

/** The OCR engines the server lists, with their licences; unavailable ones say why. */
async function populateOcrEngines(): Promise<void> {
    const select = byId<HTMLSelectElement>('ocr-engine');
    if (!select) return;
    menuSays(select, 'Loading engines…');
    menus = 'loading';
    try {
        const catalog = await api.models();
        menus = catalog.workers === 0 ? 'alone' : 'ready';
        if (menus === 'alone') {
            menuSays(select, NO_WORKER);
            return;
        }
        const engines = (catalog.ocr ?? []).map((spec) => {
            const option = new Option(`${spec.label} · ${spec.licence}`, spec.name);
            option.disabled = !spec.available;
            if (!spec.available) {
                option.dataset.reason = spec.missing.length ? `needs ${spec.missing.join(', ')}` : 'not available on this host';
            }
            return option;
        });
        select.replaceChildren(new Option('Auto (RapidOCR when installed)', 'auto'), ...engines);
        select.value = 'auto';
        refreshSelect(select);
    } catch (error) {
        // Reading goes on with the engine the server picks.
        menus = 'ready';
        select.replaceChildren(new Option('Auto (the list did not load)', 'auto'));
        refreshSelect(select);
        console.error('Could not load the OCR engines:', error);
    }
}

// ---------------------------------------------------------------- the source and its model

/** What the model picked is good at. */
function hint(): void {
    if (readsText()) return;
    const [open, pretrained] = [openSelect(), pretrainedSelect()];
    const openHint = byId('pa-open-hint');
    const pretrainedHint = byId('pa-pretrained-hint');
    if (openHint && open) openHint.textContent = describeOpenVocabulary(open.value);
    if (pretrainedHint && pretrained) pretrainedHint.textContent = describePretrained(pretrained.value, work.type.models);
}

function choose(next: Source): void {
    source = next;
    for (const card of queryAll('.pa-source', modal())) {
        const on = card.dataset.source === next;
        card.classList.toggle('active', on);
        card.setAttribute('aria-checked', String(on));
        if (on) modeInput().value = card.dataset.mode ?? 'zero-shot';
    }
    for (const pane of queryAll('[data-pane]', modal())) pane.hidden = readsText() || pane.dataset.pane !== next;
    if (next === 'custom' && !readsText()) pathInput()?.focus();
    validate();
}

function model(): string {
    if (source === 'open') return openSelect()?.value ?? 'tiny';
    if (source === 'pretrained') return pretrainedSelect()?.value ?? '';
    if (source === 'custom') return pathInput()?.value.trim() ?? '';
    return 'clip';
}

/** Run waits for a model and classes; beside it stands what is missing. */
function validate(): void {
    const value = model();
    const ok = menus !== 'alone' && (readsText() || (Object.keys(work.colours).length > 0 && (source === 'clip' || (source === 'custom'
        ? /\.pt$/i.test(value) && /^([/~]|[A-Za-z]:[\\/])/.test(value)
        : Boolean(value)))));
    requireQuery<HTMLButtonElement>('.pa-btn-primary', modal()).disabled = !ok;
    const reason = source === 'custom' && !readsText() ? 'Give the absolute path of a .pt file.'
        : menus === 'loading' ? 'Loading models…' : 'Pick a model.';
    const failed = menus === 'alone' ? `${NO_WORKER}. `
        : !ok && menus === 'failed' && source !== 'custom' && source !== 'clip' ? 'The models did not load. ' : '';
    requireId('pa-run-reason').replaceChildren(...(failed
        ? [failed, h('button', { type: 'button', class: 'ma-link', onclick: () => void ask() }, 'Retry')]
        : [ok ? '' : reason]));
}

function deviceButtons(): HTMLButtonElement[] {
    return queryAll<HTMLButtonElement>('#pa-device button', modal());
}

function setDevice(device: string): void {
    deviceInput().value = device;
    for (const button of deviceButtons()) setPicked(button, button.dataset.device === device, 'active');
}

/** The devices this server has; which one it runs on is not known until it says. */
async function readDevices(): Promise<void> {
    const warning = requireId('cpu-warning');
    warning.hidden = false;
    warning.textContent = 'Looking for a GPU…';
    try {
        const { gpu, workers } = await api.devices();
        const button = requireId<HTMLButtonElement>('pa-gpu');
        button.disabled = !gpu;
        if (gpu) button.dataset.device = gpu;
        warning.hidden = Boolean(gpu);
        warning.textContent = workers === 0 ? 'No worker is running to say whether it has a GPU.'
            : 'No GPU found: this will be slower.';
        setDevice(gpu ?? 'cpu');
    } catch (error) {
        warning.textContent = 'The server did not say whether it has a GPU: the CPU always works.';
        console.error('Could not read the devices:', error);
    }
}

// ---------------------------------------------------------------- running

/** What the dialog asks for, and what the tray calls it by. */
function chosenRun(): { request: StartRequest; name: string } {
    const task = work.task.key;
    if (readsText()) {
        const engine = byId<HTMLSelectElement>('ocr-engine');
        const languages = (byId<HTMLInputElement>('ocr-languages')?.value ?? '').split(/[\s,]+/).filter(Boolean);
        const picked = engine?.value ?? 'auto';
        return {
            request: {
                mode: 'ocr', engine: picked, languages: languages.length ? languages : null,
                granularity: byId<HTMLSelectElement>('ocr-granularity')?.value ?? 'line', task,
            },
            name: picked === 'auto' ? 'OCR' : engine?.selectedOptions[0]?.textContent?.split(' · ')[0] ?? picked,
        };
    }
    const mode = modeInput().value;
    const weight = model();
    const file = weight.endsWith('.pt') ? weight.split(/[\\/]/).pop() ?? weight : modelName(weight);
    return {
        request: {
            mode, model: weight, device: deviceInput().value,
            box_threshold: Number(requireId<HTMLInputElement>('box-threshold').value), task,
        },
        name: mode === 'clip' ? 'CLIP' : file,
    };
}

async function loadMenus(): Promise<void> {
    menus = 'loading';
    const filled = populateModelMenus(work.type.models);
    hint();
    validate();
    try {
        menus = await filled === 0 ? 'alone' : 'ready';
    } catch (error) {
        menus = 'failed';
        console.error('Could not load the models:', error);
    }
    hint();
    validate();
}

/** Ask what a job can use now. */
async function ask(): Promise<void> {
    if (!readsText()) {
        await Promise.all([loadMenus(), readDevices()]);
        return;
    }
    const listed = populateOcrEngines();
    validate();
    await listed;
    validate();
}

async function openDialog(open: () => void): Promise<void> {
    open();
    followTask();
    menus = 'loading';
    if (!readsText()) choose(source);
    await ask();
}

/** A 3D scene's page has no button to open it. */
export function initPreannotationDialog(page: ProposalsPage): void {
    const { open, close } = initModal(modal());
    source = modeInput().value === 'clip' ? 'clip' : 'open';
    for (const card of queryAll('.pa-source', modal())) {
        card.addEventListener('click', () => choose(SOURCES.find((one) => one === card.dataset.source) ?? 'open'));
    }
    openSelect()?.addEventListener('change', hint);
    pretrainedSelect()?.addEventListener('change', hint);
    pathInput()?.addEventListener('input', validate);
    bindSlider(requireId<HTMLInputElement>('box-threshold'), requireId('pa-threshold-value'), asDecimal);
    for (const button of deviceButtons()) button.addEventListener('click', () => setDevice(button.dataset.device ?? 'cpu'));
    byId('ai-preannotator-btn')?.addEventListener('click', () => void openDialog(open));
    requireId('ai-preannotator-form').addEventListener('submit', (event) => {
        event.preventDefault();
        close();
        const { request, name } = chosenRun();
        void startRun(page, request, name);
    });
}
