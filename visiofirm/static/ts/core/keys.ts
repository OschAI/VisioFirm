/**
 * Key presses in the one spelling the server uses (`visiofirm/core/keys.py`):
 * `ctrl+shift+z`, the modifiers in that order, then one key.
 *
 * Letters and symbols are the character typed (`event.key`), so Z is where the
 * keyboard's own layout has it. Digits are the physical key (`event.code`):
 * AZERTY and others type them with Shift, which would make 1 and Shift+1 the
 * same press. A letter of another alphabet is the physical key, so Ctrl+Z works
 * on a Cyrillic layout too, and so is what Option types on a Mac. A symbol is
 * never one: on AZERTY the comma is where QWERTY has M, and is still a comma.
 */

const NAMED: Record<string, string> = {
    ' ': 'space', Escape: 'esc', Delete: 'delete', Backspace: 'backspace', Enter: 'enter', Tab: 'tab',
    ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down',
    Home: 'home', End: 'end', PageUp: 'pageup', PageDown: 'pagedown', Insert: 'insert', '+': 'plus',
};
const SYMBOLS: Record<string, string> = {
    left: '\u2190', right: '\u2192', up: '\u2191', down: '\u2193', plus: '+', pageup: 'Page up', pagedown: 'Page down',
};

/** On a Mac the Command key does what Ctrl does elsewhere. */
const COMMAND = /^(Mac|iP)/.test(navigator.platform) ? 'Cmd' : 'Ctrl';

function keyOf(event: KeyboardEvent): string | null {
    const digit = /^(?:Digit|Numpad)([0-9])$/.exec(event.code)?.[1];
    // With Num Lock off the pad's keys are the arrows, Home and End.
    if (digit && !(event.code.startsWith('Numpad') && event.key.length > 1)) return digit;
    if (event.key in NAMED) return NAMED[event.key];
    if (/^F\d{1,2}$/.test(event.key)) return event.key.toLowerCase();
    const letter = /^Key([A-Z])$/.exec(event.code)?.[1];
    if (letter && (event.altKey || /^\p{L}$/u.test(event.key)) && !/^[a-z]$/i.test(event.key)) return letter.toLowerCase();
    return event.key.length === 1 ? event.key.toLowerCase() : null;
}

/** What was pressed, or null for a modifier alone or a key no shortcut can name. */
export function comboOf(event: KeyboardEvent): string | null {
    // Autofill sends a keydown with no key; a composition is text being typed.
    if (!event.key || event.isComposing) return null;
    // AltGr is how a layout types a symbol, not Ctrl+Alt.
    if (event.getModifierState('AltGraph')) {
        return event.key.length === 1 ? NAMED[event.key] ?? event.key.toLowerCase() : null;
    }
    const key = keyOf(event);
    if (!key) return null;
    // A symbol is the character typed: Shift, where it takes Shift, is already in it.
    const symbol = key === 'plus' || (key.length === 1 && !/[\p{L}\d]/u.test(key));
    const held = [
        (event.ctrlKey || event.metaKey) && 'ctrl', event.altKey && 'alt', event.shiftKey && !symbol && 'shift',
    ].filter((part): part is string => Boolean(part));
    return [...held, key].join('+');
}

/** A combination's keys as a person reads them: `['Ctrl', 'Shift', 'Z']`, or `['Cmd', …]` on a Mac. */
export function keyParts(combo: string): string[] {
    return combo.split('+').map((part) => (part.toLowerCase() === 'ctrl' ? COMMAND : SYMBOLS[part] ?? part.charAt(0).toUpperCase() + part.slice(1)));
}

/** `Ctrl+Shift+Z`. */
export const keyLabel = (combo: string): string => keyParts(combo).join('+');
