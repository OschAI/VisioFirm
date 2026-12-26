import { keyOfAction } from '../../ui/keyboard/actions.js';
import { h } from '../../core/dom.js';
import { keyCaps } from '../../ui/keyboard/keyCaps.js';

/** The keys that place a pose, for the hint over either editor's canvas. */
export function keypointKeyHints(): HTMLElement {
    const keys: Array<[string, string]> = [
        [keyOfAction('keypoints.occluded'), 'occluded'], [keyOfAction('keypoints.skip'), 'not visible'],
        ['tab', 'next point'], ['backspace', 'take back'], ['enter', 'finish'], ['esc', 'drop'],
    ];
    return h('span', { class: 'keypoints-hint__keys' }, ...keys.filter(([key]) => key)
        .flatMap(([key, text], index) => [index ? ' \u00b7 ' : null, keyCaps(key), ` ${text}`]));
}
