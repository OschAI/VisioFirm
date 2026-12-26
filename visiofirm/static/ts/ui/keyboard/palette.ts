/**
 * The command palette: every action of the editor and every class, found by
 * typing a few letters of its name, whether or not it has a key.
 *
 * A modal `<dialog>` (the browser keeps the focus in it and gives it back)
 * around an ARIA combobox: the focus stays in the search field, and
 * `aria-activedescendant` follows the arrows through the list.
 */
import { editorActions, isAvailable, runAction } from './actions.js';
import { h, queryAll } from '../../core/dom.js';
import { openDialog } from '../dialog.js';
import { keyCaps } from './keyCaps.js';

export interface Command {
    label: string;
    /** What kind of thing it is: "Tools", "Class". */
    group: string;
    key?: string;
    /** A class's colour. */
    colour?: string;
    /** Why it cannot run now. */
    blocked?: string;
    run(): void;
}

const MAX_SHOWN = 200;

/**
 * How well `text` answers `query`, or null when it does not: the letters in
 * order, better together, better still at the start of a word.
 */
function fuzzyScore(query: string, text: string): number | null {
    const wanted = query.toLowerCase().replace(/\s+/g, '');
    const hay = text.toLowerCase();
    if (!wanted) return 0;
    const whole = hay.indexOf(query.trim().toLowerCase());
    if (whole >= 0) return 1000 - whole + (whole === 0 || hay[whole - 1] === ' ' ? 500 : 0) - hay.length / 100;
    let score = 0;
    let from = 0;
    let previous = -2;
    for (const letter of wanted) {
        const at = hay.indexOf(letter, from);
        if (at < 0) return null;
        score += at === previous + 1 ? 8 : at === 0 || hay[at - 1] === ' ' ? 6 : 0;
        score -= at - from;
        previous = at;
        from = at + 1;
    }
    return score;
}

function found(commands: readonly Command[], query: string): Command[] {
    if (!query.trim()) return commands.slice(0, MAX_SHOWN);
    return commands
        .map((command) => ({ command, score: fuzzyScore(query, command.label) }))
        .filter((hit): hit is { command: Command; score: number } => hit.score !== null)
        // What can run now comes first among equals.
        .sort((a, b) => b.score - a.score || Number(Boolean(a.command.blocked)) - Number(Boolean(b.command.blocked)))
        .slice(0, MAX_SHOWN)
        .map((hit) => hit.command);
}

function actionCommands(): Command[] {
    return editorActions()
        .filter((action) => !action.gesture && action.id !== 'palette.open')
        .map((action) => ({
            label: action.label,
            group: action.group,
            key: action.keys[0],
            blocked: isAvailable(action) ? undefined : action.needs || 'Not available here',
            run: () => runAction(action.id),
        }));
}

/** The buttons and links of `bar` that can be pressed now, by what they say; those of a panel that opens from it are not. */
export function barCommands(bar: HTMLElement, group: string): Command[] {
    return queryAll<HTMLElement>('button, a[href]', bar)
        .filter((control) => !control.matches(':disabled') && !control.closest('.vf-popover__panel') && control.checkVisibility())
        .map((control) => ({
            label: control.ariaLabel ?? (control.textContent ?? '').replace(/\s+/g, ' ').trim(), group,
            run: () => {
                control.focus();
                control.click();
            },
        }));
}

/** Open the palette over the editor's actions and `extras` (its classes), and run what is picked. */
export const openPalette = (extras: readonly Command[]): Promise<void> => chooseCommand([...actionCommands(), ...extras]);

/** Open the palette over `commands`, and run the one picked. */
export async function chooseCommand(commands: readonly Command[]): Promise<void> {
    const list = h('ul', { class: 'vf-palette__list', role: 'listbox', id: 'vf-palette-list', 'aria-label': 'Commands' });
    const input = h('input', {
        type: 'text', class: 'vf-palette__input', role: 'combobox', placeholder: 'Type a command or a class\u2026',
        'aria-label': 'Search commands and classes', 'aria-expanded': 'true', 'aria-controls': list.id,
        'aria-autocomplete': 'list', autocomplete: 'off', spellcheck: 'false',
    });
    const count = h('span', { class: 'vf-palette__count', role: 'status' });
    const hint = (text: string, ...keys: string[]): HTMLElement =>
        h('span', {}, ...keys.flatMap((key) => [keyCaps(key), ' ']), text);
    const dialog = h('dialog', { class: 'vf-palette', 'aria-label': 'Command palette' },
        h('div', { class: 'vf-palette__box' },
            h('div', { class: 'vf-palette__search' },
                h('i', { class: 'fas fa-magnifying-glass', 'aria-hidden': 'true' }), input),
            list,
            h('p', { class: 'vf-palette__foot' },
                hint('move', 'up', 'down'), hint('run', 'enter'), hint('close', 'esc'), count)));

    let shown: Command[] = [];
    let active = 0;
    const choice: { picked?: Command } = {};

    const option = (index: number): HTMLElement | null => list.querySelector(`#vf-palette-${index}`);
    const activate = (index: number): void => {
        option(active)?.setAttribute('aria-selected', 'false');
        active = index;
        const next = option(active);
        next?.setAttribute('aria-selected', 'true');
        next?.scrollIntoView({ block: 'nearest' });
        if (next) input.setAttribute('aria-activedescendant', next.id);
        else input.removeAttribute('aria-activedescendant');
    };
    const pick = (command: Command | undefined): void => {
        if (!command || command.blocked) return;
        choice.picked = command;
        dialog.close();
    };
    const render = (): void => {
        shown = found(commands, input.value);
        list.replaceChildren(...shown.length ? shown.map((command, index) => h('li', {
            role: 'option', id: `vf-palette-${index}`, class: 'vf-palette__item',
            'aria-selected': 'false', 'aria-disabled': command.blocked ? 'true' : false,
            onclick: () => pick(command),
            onpointermove: () => { if (index !== active) activate(index); },
        },
        command.colour ? h('span', { class: 'vf-palette__dot', 'aria-hidden': 'true', style: `background:${command.colour}` }) : null,
        h('span', { class: 'vf-palette__label' }, command.label),
        h('span', { class: 'vf-palette__note' }, command.blocked ?? command.group),
        h('span', { class: 'vf-palette__key' }, command.key ? keyCaps(command.key) : null)))
            : [h('li', { class: 'vf-palette__empty', role: 'option', 'aria-disabled': 'true', 'aria-selected': 'false' },
                `Nothing matches \u201c${input.value.trim()}\u201d`)]);
        count.textContent = `${shown.length} ${shown.length === 1 ? 'command' : 'commands'}`;
        active = 0;
        activate(0);
    };

    input.addEventListener('input', render);
    // The whole dialog listens: a click on the list takes the focus off the field.
    dialog.addEventListener('keydown', (event) => {
        const last = shown.length - 1;
        const moves: Record<string, () => void> = {
            ArrowDown: () => activate(active >= last ? 0 : active + 1),
            ArrowUp: () => activate(active <= 0 ? last : active - 1),
            PageDown: () => activate(Math.min(last, active + 8)),
            PageUp: () => activate(Math.max(0, active - 8)),
            Enter: () => pick(shown[active]),
        };
        const move = moves[event.key];
        if (!move || event.isComposing) return;
        event.preventDefault();
        if (shown.length) move();
    });
    dialog.addEventListener('click', (event) => { if (event.target === dialog) dialog.close(); });

    const closed = openDialog(dialog, input);
    render();
    await closed;
    choice.picked?.run();
}
