/** The webhooks of an organisation. */
import { h } from '../core/dom.js';
import { mountWebhooks } from '../project/webhooks.js';
import { head } from './parts.js';
import { get, type Section } from './requests.js';
import type { AdminOrg } from './types.js';

export const webhooks: Section = async (main) => {
    const orgs = await get<AdminOrg[]>('/orgs');
    if (!orgs.length) {
        main.replaceChildren(
            head('Webhooks', 'Workspace-wide subscriptions: every documented event is POSTed to each enabled receiver, signed with HMAC-SHA256.'),
            h('p', { class: 'adm-empty' }, 'No workspace yet.'),
        );
        return;
    }
    const org = h('select', { class: 'vf-select adm-range', 'aria-label': 'Workspace' },
        ...orgs.map((item) => new Option(item.name, item.slug)));
    const holder = h('div', {});
    const draw = (): Promise<void> => mountWebhooks(holder, { scope: 'org', org: org.value, writer: true });
    org.addEventListener('change', () => void draw());
    main.replaceChildren(
        head('Webhooks', 'Workspace-wide subscriptions: every documented event of the workspace’s projects is POSTed to each enabled receiver, signed with HMAC-SHA256 in X-VisioFirm-Signature. Project-scoped subscriptions live in that project’s settings.'),
        h('div', { class: 'adm-toolbar' }, h('label', { class: 'adm-range' }, 'Workspace', org)),
        holder,
    );
    await draw();
};
