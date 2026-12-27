/** What the console's sections are built from. */
import { h } from '../core/dom.js';
import type { SetupType } from '../core/types.js';
import { TASKS } from '../project/catalog.js';
import { notifyError } from '../ui/tray.js';

export const typeName = (setupType: SetupType): string => TASKS[setupType].name;

export const pill = (text: string, kind = ''): HTMLElement => h('span', { class: `adm-pill${kind ? ` adm-pill--${kind}` : ''}` }, text);

export function head(title: string, sub: string, ...actions: HTMLElement[]): HTMLElement {
    return h('div', { class: 'adm-head' }, h('div', {}, h('h1', {}, title), h('p', {}, sub)), h('span', { class: 'adm-spacer' }), ...actions);
}

export function panel(title: string, link: [string, string] | null, ...body: Array<Node | null>): HTMLElement {
    return h('section', { class: 'adm-panel' },
        h('h2', {}, title, h('span', { class: 'adm-spacer' }),
            link ? h('a', { href: `/admin/${link[0]}`, 'data-section': link[0] }, link[1]) : null),
        ...body);
}

/** A KPI tile; with a section, a link to it. */
export function tile(label: string, value: string, note: string, section?: string): HTMLElement {
    const body = [h('span', { class: 'adm-kpi__label' }, label), h('span', { class: 'adm-kpi__value' }, value), h('span', { class: 'adm-kpi__note' }, note)];
    return section
        ? h('a', { class: 'adm-kpi', href: `/admin/${section}`, 'data-section': section }, ...body)
        : h('div', { class: 'adm-kpi' }, ...body);
}

export function kv(rows: Array<[string, string | Node]>): HTMLElement {
    const list = h('dl', { class: 'adm-kv' });
    for (const [key, value] of rows) list.append(h('dt', {}, key), h('dd', {}, value));
    return list;
}

export function table(headers: string[], rows: Array<Array<string | Node>>, empty: string): HTMLElement {
    const body = h('tbody', {});
    for (const cells of rows) body.append(h('tr', {}, ...cells.map((cell) => h('td', {}, cell))));
    if (!rows.length) body.append(h('tr', {}, h('td', { colspan: String(headers.length), class: 'adm-empty' }, empty)));
    return h('div', { class: 'adm-panel adm-table', role: 'region', tabindex: '0', 'aria-label': headers.filter(Boolean).join(', ') }, h('table', {}, h('thead', {}, h('tr', {}, ...headers.map((x) => h('th', {}, x)))), body));
}

/** A drop-down; `change` gets the value picked. */
export function picker(label: string, options: ReadonlyArray<readonly [value: string, text: string]>, change: (value: string) => void,
                       value = ''): HTMLSelectElement {
    const select = h('select', { class: 'vf-select adm-range', 'data-size': 'sm', 'aria-label': label },
        ...options.map(([one, text]) => new Option(text, one, false, one === value)));
    select.addEventListener('change', () => change(select.value));
    return select;
}

export const range = (days: number, change: (days: number) => void): HTMLSelectElement =>
    picker('Period', [7, 30, 90, 365].map((value) => [String(value), `Last ${value} days`] as const), (value) => change(Number(value)), String(days));

/** A field to search with, `delay` ms after the last key. */
export function searchField(placeholder: string, label: string, change: (text: string) => void, delay = 0): HTMLInputElement {
    let timer = 0;
    const field = h('input', { class: 'vf-input', placeholder, 'aria-label': label });
    field.addEventListener('input', () => {
        window.clearTimeout(timer);
        if (delay) timer = window.setTimeout(() => change(field.value), delay);
        else change(field.value);
    });
    return field;
}

export function switchRow(id: string, title: string, note: string, checked: boolean, change: (on: boolean) => Promise<void>): HTMLElement {
    const input = h('input', { type: 'checkbox', id, 'aria-label': title });
    input.checked = checked;
    input.addEventListener('change', () => {
        input.disabled = true;
        change(input.checked).catch((error: unknown) => {
            input.checked = !input.checked;
            notifyError(`Could not change “${title}”`, error);
        }).finally(() => { input.disabled = false; });
    });
    return h('div', { class: 'adm-opt adm-opt--static' }, h('div', {}, h('b', {}, title), h('small', {}, note)),
        h('label', { class: 'vf-switch' }, input, h('span', {})));
}
