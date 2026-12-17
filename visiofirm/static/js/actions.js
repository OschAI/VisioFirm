/**
 * The editors' actions, and the one listener that turns keys into them.
 *
 * The server owns the list (`visiofirm/shortcuts.py`: labels, groups, keys
 * with this person's own applied) and embeds it in the page; an editor gives
 * each id what it does. The shortcuts card, the command palette, the tooltips
 * and the Preferences page all read it here, so no key is written anywhere
 * else in the browser.
 */
import { call } from './assistantApi.js';
import { isTypingTarget, queryAll, readConfig } from './dom.js';
import { comboOf } from './keys.js';
import { keyCaps } from './ui/keyCaps.js';
import { notify } from './ui/tray.js';
export let shortcuts = readConfig('vf-shortcuts');
let editor = null;
/** The action that lasts: while its key is down, or, started without one, until one of `endedBy`. */
let held = null;
const listeners = [];
const channel = new BroadcastChannel('vf-shortcuts');
function apply(next) {
    shortcuts = next;
    paintKeys();
    for (const listener of listeners)
        listener();
}
channel.addEventListener('message', (event) => apply(event.data));
/** Called after the keys change, in this tab or another. */
export function onShortcutsChange(listener) {
    listeners.push(listener);
}
/** Give actions other keys (`[]` for none, null for the default); every open editor follows. */
export async function changeShortcuts(changes) {
    const saved = await call('PATCH', '/me/shortcuts', { shortcuts: changes });
    apply(saved);
    channel.postMessage(saved);
}
export async function resetShortcuts() {
    const saved = await call('PUT', '/me/shortcuts', { shortcuts: {} });
    apply(saved);
    channel.postMessage(saved);
}
const byId = (id) => shortcuts.actions.find((action) => action.id === id);
/** The first key of an action (`ctrl+z`), or '' when it has none. */
export const keyOfAction = (id) => byId(id)?.keys[0] ?? '';
function applies(action, types, of) {
    return action.editors.includes(of)
        && (!action.types.length || action.types.some((type) => types.includes(type)))
        && !(action.not_types.length > 0 && types.every((type) => action.not_types.includes(type)));
}
/** The actions of the editor for the tasks in hand, gestures included. */
export function editorActions() {
    const now = editor;
    if (!now)
        return [];
    const absent = now.absent?.() ?? [];
    return shortcuts.actions.filter((action) => applies(action, now.types(), now.editor) && !absent.includes(action.id));
}
function handlerOf(action) {
    const handler = editor?.handlers[action.id];
    return typeof handler === 'function' ? { run: handler } : handler ?? null;
}
/** Whether a button of the page is there to be pressed: shown, and not disabled. */
export function isPressable(id) {
    const button = document.getElementById(id);
    return button !== null && !button.matches(':disabled') && button.checkVisibility();
}
/** Whether an action can run now. */
export function isAvailable(action) {
    const handler = handlerOf(action);
    return handler !== null && !(action.edits && editor?.readOnly()) && (handler.when?.() ?? true);
}
/**
 * Run an action from a button or the palette. One that lasts while its key is
 * held has no key to let go of there: Enter, its own key or a click on the
 * image ends it.
 */
export function runAction(id) {
    const action = byId(id);
    const handler = action && isAvailable(action) ? handlerOf(action) : null;
    if (!action || !handler)
        return;
    letGo();
    if (handler.release) {
        held = { code: null, endedBy: ['enter', 'esc', ...action.keys], release: () => handler.release?.() };
        notify({ tone: 'info', title: 'Press Enter when you are done', body: action.label });
    }
    handler.run();
}
/** Whether the press is text for a field. On a checkbox, an attribute just ticked, digits still pick and set values. */
function isTyping(event, combo) {
    if (!isTypingTarget(event.target))
        return false;
    const box = event.target instanceof HTMLInputElement && event.target.type === 'checkbox';
    return !(box && /(^|\+)[1-9]$/.test(combo)) || document.querySelector('dialog:modal') !== null;
}
function onKeyDown(event) {
    const combo = comboOf(event);
    if (!combo || !editor?.active() || event.defaultPrevented)
        return;
    // A digit held down sets a value once.
    if (event.repeat && /[1-9]$/.test(combo))
        return;
    if (held?.code === null && held.endedBy.includes(combo) && !isTypingTarget(event.target)) {
        event.preventDefault();
        if (!event.repeat)
            letGo();
        return;
    }
    const typing = isTyping(event, combo);
    if (!typing && editor.layers.some((layer) => layer(combo, event))) {
        event.preventDefault();
        return;
    }
    const owners = editorActions().filter((action) => action.keys.includes(combo));
    // The palette is asked for from a text field too, as long as its key types nothing.
    const ready = owners.filter((action) => !typing || (action.id === 'palette.open' && /^(ctrl|alt)\+/.test(combo)
        && !document.querySelector('dialog:modal')));
    const action = ready.find(isAvailable);
    if (!action) {
        // Ctrl+D with nothing selected must not bookmark the page; a text selection still copies.
        if (ready.length && combo.startsWith('ctrl+') && getSelection()?.isCollapsed !== false)
            event.preventDefault();
        return;
    }
    event.preventDefault();
    const handler = handlerOf(action);
    if (!handler || (event.repeat && !handler.repeats))
        return;
    if (handler.release)
        held = { code: event.code, endedBy: [], release: () => handler.release?.() };
    handler.run();
}
function letGo() {
    const release = held?.release;
    held = null;
    release?.();
}
/** Every element that names an action (`data-action`) shows its key in its tooltip, or, a `.vf-keys`, as its content. */
function paintKeys(root = document) {
    for (const element of queryAll('[data-action]', root)) {
        const key = keyOfAction(element.dataset.action ?? '');
        if (element.matches('.vf-keys')) {
            element.replaceChildren(...key ? keyCaps(key).childNodes : []);
            element.hidden = !key;
        }
        else if (key) {
            element.dataset.tipKbd = key;
        }
        else {
            delete element.dataset.tipKbd;
        }
    }
}
/** Connect an editor: what each action does there, and the keys that come before them. */
export function initActions(actions) {
    editor = actions;
    document.addEventListener('keydown', onKeyDown);
    document.addEventListener('keyup', (event) => { if (held?.code === event.code)
        letGo(); });
    // The click that ends it is only that: it selects and draws nothing.
    document.addEventListener('mousedown', (event) => {
        if (held?.code !== null || !(event.target instanceof HTMLCanvasElement))
            return;
        event.preventDefault();
        event.stopPropagation();
        letGo();
    }, true);
    // A key released in another window never comes up here.
    window.addEventListener('blur', letGo);
    paintKeys();
}
/** The editor's actions that nothing handles: none, or an entry of the list does nothing (checked by the e2e). */
export function unhandledActions() {
    return shortcuts.actions
        .filter((action) => !action.gesture && editor && action.editors.includes(editor.editor) && !handlerOf(action))
        .map((action) => action.id);
}
//# sourceMappingURL=actions.js.map