/** The project types, by domain: chosen with a click, or with the arrows. */
import { h, requireId } from '../../core/dom.js';
import type { SetupType } from '../../core/types.js';
import { oneStop } from '../../ui/oneStop.js';
import { setTip } from '../../ui/tooltip.js';
import { DOMAINS, TASKS, type TaskDomain, type TaskGroup } from '../catalog.js';
import { chooseType, onChoice } from './choice.js';
import { clipElement } from './preview.js';

const list = requireId('task-list');
/** Why there can be no 3D scenes here, if there cannot. */
const { scenesMissing } = requireId('new-project').dataset;
const rows = new Map<HTMLButtonElement, SetupType>();

function badge(text: string, kind: string): HTMLElement {
    return h('span', { class: `np-badge np-badge--${kind}` }, text);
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
    row.addEventListener('click', () => chooseType(type));
    rows.set(row, type);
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

/** Up and down walk the rows that can be chosen, and choose as they go. */
list.addEventListener('keydown', (event) => {
    const steps: Record<string, number> = { ArrowDown: 1, ArrowUp: -1 };
    if (!(event.key in steps) && event.key !== 'Home' && event.key !== 'End') return;
    const open = [...rows].filter(([row]) => !row.hidden && !row.disabled);
    if (!open.length) return;
    event.preventDefault();
    const at = open.findIndex(([row]) => row === document.activeElement);
    const next = event.key === 'Home' ? 0
        : event.key === 'End' ? open.length - 1
            : Math.min(open.length - 1, Math.max(0, at + steps[event.key]));
    const [row, type] = open[next];
    row.focus();
    chooseType(type);
});

list.replaceChildren(...DOMAINS.map(domainFor));
oneStop(list);
onChoice(({ type, template }) => {
    for (const [row, its] of rows) {
        const on = !template && its === type;
        row.classList.toggle('is-on', on);
        row.setAttribute('aria-pressed', String(on));
    }
});
