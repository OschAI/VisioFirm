/**
 * The editors' actions, and the one listener that turns keys into them.
 *
 * The server owns the list (`visiofirm/shortcuts.py`: labels, groups, keys
 * with this person's own applied) and embeds it in the page; an editor gives
 * each id what it does. The shortcuts card, the command palette, the tooltips
 * and the Preferences page all read it here, so no key is written anywhere
 * else in the browser.
 */

import { call } from '../../core/api.js';
import { dialogIsOpen, isTypingTarget, queryAll, readConfig } from '../../core/dom.js';
import { comboOf } from '../../core/keys.js';
import { keyCaps } from './keyCaps.js';
import { notify } from '../tray.js';

export type Editor = 'image' | 'video';

/** `visiofirm.schemas.ShortcutAction`. */
export interface Action {
    id: string;
    label: string;
    group: string;
    editors: Editor[];
    types: string[];
    not_types: string[];
    keys: string[];
    default_keys: string[];
    edits: boolean;
    needs: string;
    help: string;
    gesture: string;
}

/** One of a person's keys that a class of a project also has: there, the class wins. */
export interface ShortcutWarning {
    action: string;
    key: string;
    project: string;
    class_name: string;
    message: string;
}

export interface Shortcuts {
    groups: string[];
    actions: Action[];
    /** Only the actions with keys of their own. */
    custom: Record<string, string[]>;
    warnings: ShortcutWarning[];
}

export interface Handler {
    run(): void;
    /** Whether it can run now; the palette says what is missing when it cannot. */
    when?(): boolean;
    /** What letting go of the key does, for an action that lasts while it is held. */
    release?(): void;
    /** Holding the key repeats it, as the arrows do. */
    repeats?: boolean;
}

export type Handlers = Record<string, Handler | (() => void)>;
/** Keys that depend on what is in hand (digits, a class's own key, Esc): true when it took the press. */
export type KeyLayer = (combo: string, event: KeyboardEvent) => boolean;

interface EditorActions {
    editor: Editor;
    /** The annotation types in hand: the active task's, or every task of a video. */
    types(): readonly string[];
    /** Whether the editor is on screen and has the keyboard. */
    active(): boolean;
    readOnly(): boolean;
    /** What the palette's key opens while the editor is not on screen. */
    elsewhere?(): void;
    /** Asked in order before the actions. */
    layers: readonly KeyLayer[];
    handlers: Handlers;
    /** Gestures with nothing to act on here, left out of the card. */
    absent?(): readonly string[];
}

export let shortcuts = readConfig<Shortcuts>('vf-shortcuts');

let editor: EditorActions | null = null;
/** The action that lasts: while its key is down, or, started without one, until one of `endedBy`. */
let held: { code: string | null; endedBy: readonly string[]; release: () => void } | null = null;
const listeners: Array<() => void> = [];
const channel = new BroadcastChannel('vf-shortcuts');

function apply(next: Shortcuts): void {
    shortcuts = next;
    paintKeys();
    for (const listener of listeners) listener();
}

channel.addEventListener('message', (event: MessageEvent<Shortcuts>) => apply(event.data));

/** Called after the keys change, in this tab or another. */
export function onShortcutsChange(listener: () => void): void {
    listeners.push(listener);
}

/** Give actions other keys (`[]` for none, null for the default); every open editor follows. */
export async function changeShortcuts(changes: Record<string, string[] | null>): Promise<void> {
    const saved = await call<Shortcuts>('PATCH', '/me/shortcuts', { shortcuts: changes });
    apply(saved);
    channel.postMessage(saved);
}

export async function resetShortcuts(): Promise<void> {
    const saved = await call<Shortcuts>('PUT', '/me/shortcuts', { shortcuts: {} });
    apply(saved);
    channel.postMessage(saved);
}

const byId = (id: string): Action | undefined => shortcuts.actions.find((action) => action.id === id);

/** The first key of an action (`ctrl+z`), or '' when it has none. */
export const keyOfAction = (id: string): string => byId(id)?.keys[0] ?? '';

function applies(action: Action, types: readonly string[], of: Editor): boolean {
    return action.editors.includes(of)
        && (!action.types.length || action.types.some((type) => types.includes(type)))
        && !(action.not_types.length > 0 && types.every((type) => action.not_types.includes(type)));
}

/** The actions of the editor for the tasks in hand, gestures included. */
export function editorActions(): Action[] {
    const now = editor;
    if (!now) return [];
    const absent = now.absent?.() ?? [];
    return shortcuts.actions.filter((action) => applies(action, now.types(), now.editor) && !absent.includes(action.id));
}

function handlerOf(action: Action): Handler | null {
    const handler = editor?.handlers[action.id];
    return typeof handler === 'function' ? { run: handler } : handler ?? null;
}

/** Whether a button of the page is there to be pressed: shown, and not disabled. */
export function isPressable(id: string): boolean {
    const button = document.getElementById(id);
    return button !== null && !button.matches(':disabled') && button.checkVisibility();
}

/** Whether an action can run now. */
export function isAvailable(action: Action): boolean {
    const handler = handlerOf(action);
    return handler !== null && !(action.edits && editor?.readOnly()) && (handler.when?.() ?? true);
}

/**
 * Run an action from a button or the palette. One that lasts while its key is
 * held has no key to let go of there: Enter, its own key or a click on the
 * image ends it.
 */
export function runAction(id: string): void {
    const action = byId(id);
    const handler = action && isAvailable(action) ? handlerOf(action) : null;
    if (!action || !handler) return;
    letGo();
    if (handler.release) {
        held = { code: null, endedBy: ['enter', 'esc', ...action.keys], release: () => handler.release?.() };
        notify({ tone: 'info', title: 'Press Enter when you are done', body: action.label });
    }
    handler.run();
}

/** Whether the press is text for a field. On a checkbox, an attribute just ticked, digits still pick and set values. */
function isTyping(event: KeyboardEvent, combo: string): boolean {
    if (!isTypingTarget(event.target)) return false;
    const box = event.target instanceof HTMLInputElement && event.target.type === 'checkbox';
    return !(box && /(^|\+)[1-9]$/.test(combo)) || dialogIsOpen();
}

/** The actions that save: asked for from a field too, whose text they take in. A form, as of a comment, has its own button. */
const SAVES: readonly string[] = ['image.save', 'image.approve', 'video.save'];

/** Whether an action's key works in a text field: one that types nothing there. */
const worksTyping = ({ id }: Action, combo: string, field: EventTarget | null): boolean => /^(ctrl|alt)\+/.test(combo) && !dialogIsOpen()
    && (id === 'palette.open' || (SAVES.includes(id) && field instanceof Element && !field.closest('form')));

/** Have the field with the focus take in what was typed, as when it is left; the focus stays on it, or on the one drawn in its place. */
function takeTyped(): void {
    const field = document.activeElement;
    if (!(field instanceof HTMLElement)) return;
    field.blur();
    (field.isConnected || !field.id ? field : document.getElementById(field.id))?.focus();
}

function onKeyDown(event: KeyboardEvent): void {
    const combo = comboOf(event);
    if (!combo || !editor || event.defaultPrevented) return;
    if (!editor.active()) {
        if (!editor.elsewhere || !byId('palette.open')?.keys.includes(combo) || dialogIsOpen()) return;
        event.preventDefault();
        editor.elsewhere();
        return;
    }
    // A digit held down sets a value once.
    if (event.repeat && /[1-9]$/.test(combo)) return;
    if (held?.code === null && held.endedBy.includes(combo) && !isTypingTarget(event.target)) {
        event.preventDefault();
        if (!event.repeat) letGo();
        return;
    }
    const typing = isTyping(event, combo);
    if (!typing && editor.layers.some((layer) => layer(combo, event))) {
        event.preventDefault();
        return;
    }
    const owners = editorActions().filter((action) => action.keys.includes(combo));
    const ready = owners.filter((action) => !typing || worksTyping(action, combo, event.target));
    const action = ready.find(isAvailable);
    if (!action) {
        // Ctrl+D with nothing selected must not bookmark the page; a text selection still copies.
        if (ready.length && combo.startsWith('ctrl+') && getSelection()?.isCollapsed !== false) event.preventDefault();
        return;
    }
    event.preventDefault();
    const handler = handlerOf(action);
    if (!handler || (event.repeat && !handler.repeats)) return;
    if (typing && SAVES.includes(action.id)) takeTyped();
    if (handler.release) held = { code: event.code, endedBy: [], release: () => handler.release?.() };
    handler.run();
}

function letGo(): void {
    const release = held?.release;
    held = null;
    release?.();
}

/** Every element that names an action (`data-action`) shows its key in its tooltip, or, a `.vf-keys`, as its content. */
function paintKeys(root: ParentNode = document): void {
    for (const element of queryAll<HTMLElement>('[data-action]', root)) {
        const key = keyOfAction(element.dataset.action ?? '');
        if (element.matches('.vf-keys')) {
            element.replaceChildren(...key ? keyCaps(key).childNodes : []);
            element.hidden = !key;
        } else if (key) {
            element.dataset.tipKbd = key;
        } else {
            delete element.dataset.tipKbd;
        }
    }
}

/** Connect an editor: what each action does there, and the keys that come before them. */
export function initActions(actions: EditorActions): void {
    editor = actions;
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('keyup', (event) => { if (held?.code === event.code) letGo(); });
    // The click that ends it is only that: it selects and draws nothing.
    document.addEventListener('mousedown', (event) => {
        if (held?.code !== null || !(event.target instanceof HTMLCanvasElement)) return;
        event.preventDefault();
        event.stopPropagation();
        letGo();
    }, true);
    // A key released in another window never comes up here.
    window.addEventListener('blur', letGo);
    paintKeys();
}

/** The editor's actions that nothing handles: none, or an entry of the list does nothing (checked by the e2e). */
export function unhandledActions(): string[] {
    return shortcuts.actions
        .filter((action) => !action.gesture && editor && action.editors.includes(editor.editor) && !handlerOf(action))
        .map((action) => action.id);
}
