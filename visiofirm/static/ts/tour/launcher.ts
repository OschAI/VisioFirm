/**
 * What starts a tour: the Tutorial button in the header, the buttons of the
 * empty dashboard, and one offer for a new account. A tour never opens by itself.
 */
import { h, initPopover, requireQuery } from '../core/dom.js';
import { loadPart } from '../core/loadPart.js';
import { onPreferencesChange, preferences, savePreferences } from '../core/preferences.js';
import { notify, notifyError } from '../ui/tray.js';
import { openSample } from './sample.js';
import { TOURS, type TourName } from './steps.js';

const isTour = (name: string): name is TourName => name in TOURS;

/** A tour is on its way: asked for again meanwhile, it is not started twice. */
let starting = false;

/** Run a tour; what draws it loads with the first one. */
async function run(name: TourName): Promise<void> {
    if (starting) return;
    starting = true;
    try {
        const { startTour } = await loadPart(() => import('./runner.js'));
        await startTour(name);
    } catch (error) {
        notifyError('Could not start the tour', error, { retry: () => void run(name) });
    } finally {
        starting = false;
    }
}

function mountButton(root: HTMLElement, names: readonly TourName[]): void {
    const button = requireQuery<HTMLButtonElement>('button', root);
    if (names.length === 1) {
        button.addEventListener('click', () => void run(names[0]));
        return;
    }
    const panel = h('div', { class: 'vf-popover__panel vf-tutorial__menu', role: 'menu', 'aria-label': 'Tours of this page' });
    panel.hidden = true;
    button.setAttribute('aria-haspopup', 'menu');
    button.setAttribute('aria-expanded', 'false');
    root.append(panel);
    const close = initPopover(root);
    const fill = (): void => panel.replaceChildren(...names.map((name) => {
        const seen = preferences.tours_seen.includes(name);
        const start = (): void => {
            close();
            // The focus comes back here when the tour ends, not to a menu that is closed.
            button.focus();
            void run(name);
        };
        return h('button', { type: 'button', role: 'menuitem', class: 'ws-link', onclick: start },
            h('i', { class: `fa-solid ${seen ? 'fa-check' : 'fa-play'}`, 'aria-hidden': 'true' }), TOURS[name].name,
            seen && h('span', { class: 'vf-sr-only' }, ', seen'));
    }));
    fill();
    onPreferencesChange(fill);
}

/** Once for each new account, and not where the page itself already offers the tour. */
function offerOnce(first: TourName): void {
    if (!preferences.offer_tour || document.querySelector('[data-tour-start]')) return;
    savePreferences({ offer_tour: false }).catch((): void => undefined);
    notify({
        tone: 'info',
        title: 'New here?',
        body: 'A short tour shows you around. You find it again under Tutorial, at the top.',
        actions: [
            { label: 'Take the tour', primary: true, run: () => void run(first) },
            { label: 'Not now', run: () => undefined },
        ],
    });
}

/** `root` is the Tutorial button's place in the header, and names the page's tours, the first one first. */
export function initTours(root: HTMLElement): void {
    const names = (root.dataset.tours ?? '').split(' ').filter(isTour);
    if (!names.length) throw new Error('the Tutorial button names no tour');
    mountButton(root, names);
    // On the document: the dashboard draws its empty list anew.
    document.addEventListener('click', ({ target }) => {
        if (!(target instanceof Element)) return;
        if (target.closest('[data-tour-start]')) void run(names[0]);
        const sample = target.closest<HTMLButtonElement>('[data-sample]');
        if (sample) void openSample(sample);
    });
    offerOnce(names[0]);
}
