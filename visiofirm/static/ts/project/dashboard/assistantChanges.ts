/** What the assistant changed: the dashboard shows the projects as they are now, and the conversation goes on. */
import { query } from '../../core/dom.js';
import { send } from '../../core/http.js';
import { latest } from '../../core/latest.js';
import { paintEmblems } from '../../ui/emblem.js';
import { notifyError } from '../../ui/tray.js';

/** What of the page tells of the projects. */
const PARTS = ['#dash-sub', '.dashboard-tabs', '.projects-grid'];
const reads = latest();

/** Read the page again and take over the parts that are others now; `drawn` is given a new grid. */
async function refresh(served: Map<string, string>, drawn: (grid: HTMLElement) => void): Promise<void> {
    const isLatest = reads.begin();
    const answer = await send('GET', location.pathname + location.search, { root: '' });
    const page = new DOMParser().parseFromString(await answer.text(), 'text/html');
    if (!isLatest()) return;
    for (const part of PARTS) {
        const now = page.querySelector<HTMLElement>(part);
        if (!now || served.get(part) === now.outerHTML) continue;
        served.set(part, now.outerHTML);
        query(part)?.replaceWith(now);
        paintEmblems(now);
        if (part === '.projects-grid') drawn(now);
    }
}

export function watchAssistantChanges(drawn: (grid: HTMLElement) => void): void {
    const served = new Map<string, string>();
    let pending: number | undefined;
    window.addEventListener('vf:annotations-changed', () => {
        // Once per burst: a turn changes many things in a row, and a conversation resumed tells of all it did.
        window.clearTimeout(pending);
        pending = window.setTimeout((): void => {
            refresh(served, drawn).catch((error: unknown) => notifyError('Could not refresh the projects', error));
        }, 500);
    });
}
