/** The labels in the sidebar: which one is drawn with, by a click, its key or its name. */
import { ClassKeys } from '../core/classKeys.js';
import { inkOn } from '../core/colour.js';
import { query, queryAll, requireId, requireQuery } from '../core/dom.js';
import { bindLabelSearch } from '../editor/shared/labelSearch.js';
import type { KeyLayer } from '../ui/keyboard/actions.js';
import { keyCaps } from '../ui/keyboard/keyCaps.js';
import type { Command } from '../ui/keyboard/palette.js';
import { showPicked } from '../ui/overflow.js';
import { classes, colourOf, config, tasks, writable } from './state/page.js';
import { pickClass } from './state/selection.js';

const cells = queryAll('.classes-bottom .class-tag');
const keys = new ClassKeys(classes, tasks.find((task) => task.key === config.classTask)?.class_schemas);

const cellOf = (name: string | undefined): HTMLElement | undefined => cells.find((cell) => cell.dataset.class === name);

/** Draw with this label. */
function pick(cell: HTMLElement | undefined): void {
    if (!cell || !writable) return;
    for (const other of cells) other.classList.toggle('selected', other === cell);
    pickClass(cell.dataset.class ?? null);
    showPicked(requireQuery('.classes-bottom'));
}

export const classKeys: KeyLayer = (combo) => {
    const cell = writable ? cellOf(keys.classFor(combo)) : undefined;
    pick(cell);
    return cell !== undefined;
};

export const classCommands = (): Command[] => classes.map((name) => ({
    label: name, group: 'Class', colour: colourOf(name, '#cccccc'), key: keys.keyFor(name),
    blocked: writable ? undefined : 'This project is read-only for you',
    run: () => pick(cellOf(name)),
}));

export function initClassBar(): void {
    for (const cell of cells) {
        const name = cell.dataset.class ?? '';
        const combo = keys.keyFor(name);
        if (combo) query('.class-tag-label', cell)?.append(' ', keyCaps(combo, { hidden: true }));
        const colour = colourOf(name, '#cccccc');
        cell.style.setProperty('--class-colour', colour);
        cell.style.setProperty('--class-ink', inkOn(colour));
        cell.addEventListener('click', () => pick(cell));
    }
    pick(cells[0]);
    bindLabelSearch(requireId<HTMLInputElement>('class-search-input'), () => cells, pick);
}
