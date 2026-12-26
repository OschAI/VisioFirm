/** The template gallery: those of the server, and a project.json of one's own. */
import { api } from '../../core/api.js';
import { flashRetry, h, queryAll, requireId } from '../../core/dom.js';
import type { TemplateInfo } from '../../core/types.js';
import { whileBusy } from '../../ui/busy.js';
import { loadingLine } from '../../ui/listState.js';
import { vfPrompt } from '../../ui/dialog.js';
import { oneStop } from '../../ui/oneStop.js';
import { notify, notifyError } from '../../ui/tray.js';
import { readDocument } from '../schema/document.js';
import { chooseTemplate, chooseType, chosen, onChoice } from './choice.js';
import { filter } from './search.js';

const host = requireId('template-rows');
const custom = requireId('template-custom');
let templates: TemplateInfo[] = [];

function syncSelection(): void {
    const { template } = chosen();
    const mark = (row: HTMLElement, on: boolean): void => {
        row.classList.toggle('is-on', on);
        row.setAttribute('aria-pressed', String(on));
    };
    mark(custom, template === null);
    for (const row of queryAll('.np-template', host)) mark(row, row.dataset.template === template?.key);
}

const templateRow = (info: TemplateInfo): HTMLElement => h('button', {
    type: 'button', class: 'np-row np-template', 'data-template': info.key, 'aria-pressed': 'false',
    'data-search': [info.name, info.description, info.media, 'template', ...info.document.tasks.map((task) => task.name ?? task.key)].join(' ').toLowerCase(),
    onclick: () => chooseTemplate(info),
},
h('span', { class: 'np-thumb np-thumb--text' },
    h('i', { class: `fas ${info.media === 'video' ? 'fa-film' : 'fa-layer-group'}`, 'aria-hidden': 'true' })),
h('span', { class: 'np-template-name' },
    h('span', {}, info.name, !info.builtin ? h('span', { class: 'np-badge np-badge--new' }, 'Saved') : null),
    h('small', {}, info.description)));

function show(): void {
    host.replaceChildren(...(templates.length ? templates.map(templateRow) : [h('p', { class: 'vf-hint' }, 'No templates yet.')]));
    syncSelection();
    filter();
}

async function loadTemplates(): Promise<void> {
    if (!templates.length) host.replaceChildren(loadingLine('the templates'));
    try {
        const found = await api.templates.list();
        // One imported meanwhile stays.
        templates = [...found, ...templates.filter((one) => !found.some(({ key }) => key === one.key))];
        show();
    } catch (error) {
        flashRetry(host, 'Could not load the templates', error, () => void loadTemplates());
    }
}

async function importTemplate(file: File): Promise<void> {
    try {
        const document = readDocument(await file.text());
        const name = await vfPrompt({
            title: 'Import project.json',
            label: 'Template name',
            value: file.name.replace(/\.json$/i, ''),
            validate: (value) => (value ? null : 'Name the template'),
        });
        if (!name) return;
        const created = await api.templates.create({ name, description: `Imported from ${file.name}`, document });
        templates = [...templates, created];
        show();
        chooseTemplate(created);
        notify({ tone: 'ok', title: `Imported "${created.name}"`, body: 'Add data and create the project.' });
    } catch (error) {
        notifyError('Could not import project.json', error);
    }
}

export function initTemplates(): void {
    onChoice(syncSelection);
    custom.addEventListener('click', () => chooseType());
    const open = requireId<HTMLButtonElement>('template-import');
    const picker = requireId<HTMLInputElement>('template-import-file');
    open.addEventListener('click', () => picker.click());
    picker.addEventListener('change', () => {
        const file = picker.files?.[0];
        picker.value = '';
        if (file) void whileBusy(open, () => importTemplate(file));
    });
    oneStop(host);
    void loadTemplates();
}
