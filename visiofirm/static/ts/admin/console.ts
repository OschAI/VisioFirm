/**
 * The admin console at /admin: every number comes from /api/v1/admin, which
 * the SDK, the CLI and the agent tools read too. Sections switch in place;
 * each has its own address, so an overview panel links to its deeper page.
 */
import { flashRetry, h, queryAll, requireId } from '../core/dom.js';
import { initSelects } from '../ui/select.js';
import { initSteppers } from '../ui/stepper.js';
import { access } from './access.js';
import { agents } from './agents.js';
import { audit } from './audit.js';
import { incidents } from './incidents.js';
import { overview } from './overview.js';
import { drawings, sections, showWith, type Section } from './requests.js';
import { system } from './system.js';
import { usage } from './usage.js';
import { users } from './users.js';
import { webhooks } from './webhooks.js';
import { orgs, projects } from './workspaces.js';

const SECTIONS: Partial<Record<string, Section>> = {
    overview, usage, users, orgs, projects, access, agents, system, incidents, webhooks, audit,
};

async function open(section: string, push = false): Promise<void> {
    const isLatest = drawings.begin();
    const main = requireId('admin-main');
    if (main.dataset.section !== section) sections.begin();
    const render = SECTIONS[section] ?? overview;
    queryAll('.adm-nav').forEach((link) => {
        const on = link.dataset.section === section;
        link.classList.toggle('is-on', on);
        if (on) link.setAttribute('aria-current', 'page');
        else link.removeAttribute('aria-current');
    });
    if (push) history.pushState({ section }, '', `/admin/${section}`);
    main.dataset.section = section;
    main.setAttribute('aria-busy', 'true');
    const title = h('h1', { class: 'sr-only' }, 'Admin console');
    if (!main.hasChildNodes()) main.append(title, h('p', { class: 'vf-muted adm-loading' }, 'Loading…'));
    try {
        await render(main);
        initSelects(main);
        initSteppers(main);
    } catch (error) {
        const note = h('div', {});
        flashRetry(note, 'Could not load this section', error, () => void open(section));
        main.replaceChildren(title, note);
    } finally {
        if (isLatest()) main.removeAttribute('aria-busy');
    }
}

document.addEventListener('click', (event) => {
    const link = event.target instanceof Element ? event.target.closest<HTMLElement>('a[data-section]') : null;
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    void open(link.dataset.section ?? 'overview', true);
    window.scrollTo(0, 0);
});
window.addEventListener('popstate', () => void open(location.pathname.split('/')[2] || 'overview'));
showWith(open);
void open(requireId('admin-console').dataset.section ?? 'overview');
