/**
 * The workspace switcher in the top bar, on every signed-in page.
 *
 * Choosing a workspace saves it in the account's preferences, so the
 * dashboard opens on it from any browser and new projects go to it by
 * default; "All workspaces" shows every project, each tagged with its own.
 */

import { api } from '../core/api.js';
import { paintEmblems, workspaceEmblem } from '../ui/emblem.js';
import { h, initPopover, plural, requireId } from '../core/dom.js';
import { preferences, savePreferences } from '../core/preferences.js';
import { notifyError } from '../ui/tray.js';

const ALL = 'all';

function allEmblem(): HTMLElement {
    return h('span', { class: 'vf-emblem vf-emblem--all', 'aria-hidden': 'true' }, h('i', { class: 'fa-solid fa-layer-group' }));
}

function row(icon: HTMLElement, title: string, sub: string, chosen: boolean, role: string | null): HTMLButtonElement {
    return h('button', { type: 'button', role: 'menuitemradio', 'aria-checked': String(chosen), class: `ws-item${chosen ? ' is-on' : ''}` },
        icon,
        h('span', { class: 'ws-item__text' }, title, h('small', {}, sub)),
        role ? h('span', { class: 'ws-item__role' }, role) : null,
        chosen ? h('i', { class: 'fa-solid fa-check ws-item__tick', 'aria-hidden': 'true' }) : null,
    );
}

async function choose(slug: string | null): Promise<void> {
    await savePreferences({ workspace: slug });
    // The dashboard is filtered on the server; anywhere else the choice leads back to it.
    location.href = '/dashboard/';
}

async function mount(root: HTMLElement): Promise<void> {
    const username = root.dataset.username ?? '';
    const orgs = await api.orgs.list();
    const current = orgs.find((org) => org.slug === preferences.workspace) ?? null;
    const label = current ? (current.personal ? 'Personal' : current.name) : 'All workspaces';

    const button = h('button', { type: 'button', class: 'ws-button', 'aria-haspopup': 'menu', 'aria-expanded': 'false', 'data-tip': 'Switch workspace' },
        current ? workspaceEmblem(current, username) : allEmblem(),
        h('span', { class: 'ws-button__name' }, label),
        h('i', { class: 'fa-solid fa-chevron-down ws-button__caret', 'aria-hidden': 'true' }),
    );
    const panel = h('div', { class: 'vf-popover__panel ws-menu', role: 'menu', 'aria-label': 'Workspaces' });
    panel.hidden = true;
    panel.append(h('p', { class: 'ws-menu__heading' }, 'Workspaces'));
    const all = row(allEmblem(), 'All workspaces', 'Every project you can see', current === null, null);
    all.dataset.workspace = ALL;
    panel.append(all);
    for (const org of orgs) {
        const sub = org.personal ? 'Only you' : plural(org.members, 'member');
        const item = row(workspaceEmblem(org, username), org.personal ? 'Personal' : org.name, sub, org === current, org.role);
        item.dataset.workspace = org.slug;
        panel.append(item);
    }
    const shared = current && !current.personal ? current : null;
    panel.append(h('hr', {}), h('a', { class: 'ws-link', role: 'menuitem', href: '/settings/organisations#create' },
        h('i', { class: 'fa-solid fa-plus', 'aria-hidden': 'true' }), 'Create a workspace'));
    if (shared?.role === 'owner') {
        panel.append(h('a', { class: 'ws-link', role: 'menuitem', href: `/settings/organisations#${shared.slug}-invite` },
            h('i', { class: 'fa-regular fa-envelope', 'aria-hidden': 'true' }), `Invite people to ${shared.name}`));
    }
    panel.append(h('a', { class: 'ws-link', role: 'menuitem', href: `/settings/organisations${shared ? `#${shared.slug}` : ''}` },
        h('i', { class: 'fa-solid fa-gear', 'aria-hidden': 'true' }), 'Workspace settings'));
    panel.addEventListener('click', (event) => {
        const item = event.target instanceof Element && event.target.closest<HTMLElement>('[data-workspace]');
        if (!item) return;
        const slug = item.dataset.workspace === ALL ? null : item.dataset.workspace ?? null;
        void choose(slug).catch((error) => notifyError('Could not switch workspace', error));
    });
    root.replaceChildren(button, panel);
    root.hidden = false;
    initPopover(root);
}

const root = requireId('vf-workspace');
/** Without the list there is no menu; what stands in its place asks for it again. */
const start = (): Promise<void> => mount(root).catch(() => {
    root.replaceChildren(h('button', { type: 'button', class: 'ws-button', onclick: () => void start() },
        h('span', { class: 'ws-button__name' }, 'Workspaces not loaded · Retry')));
    root.hidden = false;
});
void start();
paintEmblems();
