/** Every workspace and every project of the install. */
import { formatBytes, h, plural } from '../core/dom.js';
import { emblem } from '../ui/emblem.js';
import { ago } from './format.js';
import { head, picker, pill, searchField, table, typeName } from './parts.js';
import { get, type Section } from './requests.js';
import type { AdminOrg, AdminProject } from './types.js';

export const orgs: Section = async (main) => {
    const all = await get<AdminOrg[]>('/orgs');
    const shared = all.filter((o) => !o.personal);
    const personal = all.filter((o) => o.personal);
    const rows: Array<Array<string | Node>> = shared.map((o) => [
        h('div', { class: 'adm-user' }, emblem(o.slug), h('b', {}, o.name)),
        o.owners.join(', ') || '–', String(o.members), String(o.projects), formatBytes(o.bytes),
    ]);
    if (personal.length) {
        rows.push([
            h('div', { class: 'adm-user' }, h('span', { class: 'vf-emblem vf-emblem--all' }, '∗'),
                h('b', {}, 'Personal workspaces'), h('small', {}, plural(personal.length, 'account'))),
            '–', '–', String(personal.reduce((s, o) => s + o.projects, 0)), formatBytes(personal.reduce((s, o) => s + o.bytes, 0)),
        ]);
    }
    main.replaceChildren(
        head('Workspaces', 'Shared workspaces, their owners and what they hold.'),
        table(['Workspace', 'Owners', 'Members', 'Projects', 'Storage'], rows, 'No workspace yet.'),
    );
};

/** The values there are, each once, after one for all of them. */
const choices = <T extends string>(all: string, values: T[], name: (value: T) => string): Array<[string, string]> =>
    [['', all], ...[...new Set(values)].sort().map((value): [string, string] => [value, name(value)])];

export const projects: Section = async (main) => {
    const all = await get<AdminProject[]>('/projects');
    const holder = h('div', {});
    const draw = (): void => {
        const needle = search.value.trim().toLowerCase();
        const shown = all.filter((p) => (!needle || `${p.title} ${p.name}`.toLowerCase().includes(needle))
            && (!org.value || p.org === org.value) && (!kind.value || p.setup_type === kind.value));
        holder.replaceChildren(table(['Project', 'Workspace', 'Type', 'Items', 'Storage', 'Created', ''], shown.map((p) => [
            h('b', {}, p.title), p.org, typeName(p.setup_type), p.images.toLocaleString(), formatBytes(p.bytes),
            `${ago(p.created_at)}${p.created_by ? ` by ${p.created_by}` : ''}`, p.archived ? pill('archived', 'warn') : '',
        ]), 'No project matches.'));
    };
    const search = searchField('Search projects', 'Search projects', draw);
    const org = picker('Workspace', choices('All workspaces', all.map((p) => p.org), (slug) => slug), draw);
    const kind = picker('Type', choices('All types', all.map((p) => p.setup_type), typeName), draw);
    main.replaceChildren(
        head('Projects', 'Across every workspace. You see names and sizes here; opening a project still needs membership of its workspace.'),
        h('div', { class: 'adm-toolbar' }, search, org, kind), holder);
    draw();
};
