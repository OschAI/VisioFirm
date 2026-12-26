/** The search over the templates and the project types. */
import { queryAll, requireId } from '../../core/dom.js';

const search = requireId<HTMLInputElement>('task-search');

/** Show only what the search matches; a domain or group with nothing left goes too. */
export function filter(): void {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    const matches = (text: string) => words.every((word) => text.includes(word));
    let any = false;
    const section = requireId('templates-section');
    const custom = requireId<HTMLButtonElement>('template-custom');
    const customMatches = matches(custom.dataset.search ?? 'custom build from scratch');
    custom.hidden = Boolean(words.length) && !customMatches;
    const templateRows = queryAll('.np-template', requireId('template-rows'));
    let templatesShown = 0;
    for (const row of templateRows) {
        row.hidden = Boolean(words.length) && !matches(row.dataset.search ?? '');
        if (!row.hidden) templatesShown += 1;
    }
    section.hidden = Boolean(words.length) && templatesShown === 0 && !customMatches;
    if (words.length) any ||= templatesShown > 0 || customMatches;
    for (const domain of queryAll('.np-domain', requireId('task-list'))) {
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

search.addEventListener('input', filter);
