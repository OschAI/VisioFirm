/** The dashboard: the projects' cards, and what their menus do. */
import { initPopover, queryAll, requireId, requireQuery } from '../../core/dom.js';
import { editorOf } from '../../core/api/paths.js';
import { hideLoadingOverlay, showLoadingOverlay } from '../../ui/spinner.js';
import { importDialog } from '../importDialog.js';
import type { ImportMedia } from '../importZone.js';
import { watchAssistantChanges } from './assistantChanges.js';
import { openClassesDialog } from './classesDialog.js';
import { showOverview } from './overview.js';

const imports = importDialog('import');
const MEDIA: readonly ImportMedia[] = ['images', 'videos', 'scenes'];

/** What the menu of a project's card can do, by its folder and what it is called; the page tells which of it. */
const ACTIONS: Record<string, (project: string, title: string, button: HTMLButtonElement) => void> = {
    overview: (project, title) => void showOverview(project, title),
    classes: (project, title) => void openClassesDialog(project, title),
    import: (project, title, { dataset }) => {
        requireId('import-project-name').textContent = title;
        imports.open({
            project,
            title,
            media: MEDIA.find((media) => media === dataset.media) ?? 'images',
            // The cards count what is in a project.
            finished: () => location.reload(),
            action: { label: 'Show it', run: () => location.reload() },
        });
    },
};

function initCard(card: HTMLElement): void {
    const { project = '', title = '' } = card.dataset;
    const menu = requireQuery('.menu-dropdown', card);
    const toggle = requireQuery<HTMLButtonElement>('.menu-btn', card);
    const close = initPopover(card, toggle, menu);
    const inSight = (): void => { if (!menu.hidden) menu.scrollIntoView({ block: 'nearest' }); };
    toggle.addEventListener('click', inSight);
    window.addEventListener('resize', inSight);
    for (const button of queryAll<HTMLButtonElement>('button', menu)) {
        button.addEventListener('click', () => {
            close();
            // The dialog gives the focus back to what is still there.
            toggle.focus();
            // Share is a button of every page: account/share.ts.
            ACTIONS[button.dataset.action ?? '']?.(project, title, button);
        });
    }
    card.addEventListener('click', (event) => {
        // The card's links go where they point, and its menu is its own.
        if (event.target instanceof Element && event.target.closest('a, button, .menu-dropdown')) return;
        const url = editorOf(project);
        // Modifier-click opens a new tab, as on any link.
        if (event.ctrlKey || event.metaKey || event.shiftKey) {
            window.open(url, '_blank', 'noopener');
            return;
        }
        showLoadingOverlay(`Opening ${title}…`);
        window.location.href = url;
    });
}

queryAll('.project-card').forEach(initCard);
watchAssistantChanges((grid) => queryAll('.project-card', grid).forEach(initCard));
hideLoadingOverlay();
