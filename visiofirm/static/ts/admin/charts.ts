/** The console's drawings: work per day, and shares of the storage. */
import { formatBytes, h } from '../core/dom.js';
import { accuracyText, activeTime } from './format.js';
import type { StorageItem, Usage } from './types.js';

export function chart(usage: Usage, tall = false): HTMLElement {
    const top = Math.max(1, ...usage.series.map((d) => d.people + d.accepted));
    const bars = h('div', { class: `adm-chart${tall ? ' adm-chart--tall' : ''}`, role: 'img', 'aria-label': 'Work per day' });
    for (const day of usage.series) {
        const column = h('div', {
            class: 'adm-col',
            'data-tip': `${day.day}: ${day.people} by people, ${day.accepted} accepted, ${activeTime(day.seconds)} active, ${accuracyText(day.accuracy)} accuracy`,
        });
        column.style.height = `${(100 * (day.people + day.accepted)) / top}%`;
        const people = h('span', { class: 'adm-col__people' });
        people.style.flexGrow = String(day.people);
        const accepted = h('span', { class: 'adm-col__accepted' });
        accepted.style.flexGrow = String(day.accepted);
        column.append(people, accepted);
        bars.append(column);
    }
    const first = usage.series[0]?.day ?? '';
    const last = usage.series[usage.series.length - 1]?.day ?? '';
    const total = usage.series.reduce((sum, d) => sum + d.people + d.accepted, 0);
    return h('div', {},
        total ? bars : h('p', { class: 'adm-empty' }, 'Nothing finished or accepted in this period yet.'),
        h('div', { class: 'adm-axis' }, h('span', {}, first), h('span', {}, last)),
        h('div', { class: 'adm-legend' },
            h('span', {}, h('i', { class: 'adm-col__people' }), 'Finished by people'),
            h('span', {}, h('i', { class: 'adm-col__accepted' }), 'Accepted from models & agents')));
}

const SHADES = ['#0d9488', '#2563eb', '#d97706', '#7c3aed', '#db2777', '#94a3b8'];

/** A stacked bar and its legend: the largest items, each in its own shade. */
export function shares(items: StorageItem[]): HTMLElement[] {
    const shown = items.filter((i) => i.bytes > 0).slice(0, SHADES.length);
    if (!shown.length) return [h('p', { class: 'adm-empty' }, 'No project data on disk yet.')];
    const stack = h('div', { class: 'adm-stack' });
    const list = h('dl', { class: 'adm-kv' });
    shown.forEach((item, index) => {
        const part = h('span', { 'data-tip': item.name });
        part.style.flexGrow = String(item.bytes);
        part.style.background = SHADES[index];
        const swatch = h('i', { class: 'adm-swatch' });
        swatch.style.background = SHADES[index];
        stack.append(part);
        list.append(h('dt', {}, swatch, item.name), h('dd', {}, formatBytes(item.bytes)));
    });
    return [stack, list];
}
