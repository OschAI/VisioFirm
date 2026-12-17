import { keyOfAction } from './actions.js';
import { h } from './dom.js';
import { keyCaps } from './ui/keyCaps.js';
/** The keys that place a pose, for the hint over either editor's canvas. */
export function keypointKeyHints() {
    const keys = [
        [keyOfAction('keypoints.occluded'), 'occluded'], [keyOfAction('keypoints.skip'), 'not visible'],
        ['tab', 'next point'], ['esc', 'finish'],
    ];
    return h('span', { class: 'keypoints-hint__keys' }, ...keys.filter(([key]) => key)
        .flatMap(([key, text], index) => [index ? ' \u00b7 ' : null, keyCaps(key), ` ${text}`]));
}
//# sourceMappingURL=keypointHints.js.map