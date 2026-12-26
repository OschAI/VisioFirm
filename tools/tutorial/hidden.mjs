/** What a recording must not show, or shows better without. Secrets that a page shows once are dots, and a blur over the QR code. */
const SECRETS = ['[data-testid="totp-secret"]', '[data-testid="recovery-codes"] span', '#token-created input', '#api-key-feedback input'];
/** The release that the films are of: a checkout says how many commits it is away from the one before. */
export const VERSION = '2.0.0';

const MASKS = [
    ['(vf[kp]_)[\\w-]{8,}', '$1••••••••'], // a key or token
    ['(/[^\\s/]+)+/agents(?![\\w-])', '~'], // the home folder of the people in the films
    ['\\d+\\.\\d+\\.\\d+\\.dev\\d+(\\+\\w+(\\.\\w+)*)?', VERSION],
];

export const HIDDEN = {
    css: `${SECRETS.join(', ')} { -webkit-text-security: disc !important; } #twofactor img, #twofactor svg { filter: blur(9px) !important; }`
        + ' #loading-overlay { visibility: hidden; }', // a dark page for a blink, each time an editor opens
    masks: MASKS,
};

export const masked = (text) => MASKS.reduce((shown, [what, by]) => shown.replace(new RegExp(what, 'g'), by), text);

/** Runs in every page before its own scripts; what it hides is never drawn, as an observer runs before that. */
export function hide({ css, masks }) {
    const style = document.createElement('style');
    style.textContent = css;
    const mask = (node) => {
        const texts = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
        for (let text = node.nodeType === Node.TEXT_NODE ? node : texts.nextNode(); text; text = texts.nextNode()) {
            if (/^(SCRIPT|STYLE)$/.test(text.parentNode?.nodeName)) continue;
            const shown = masks.reduce((so, [what, by]) => so.replace(new RegExp(what, 'g'), by), text.data);
            if (shown !== text.data) text.data = shown;
        }
    };
    new MutationObserver((changes) => {
        if (!style.isConnected) document.head?.append(style);
        for (const { target, type, addedNodes } of changes) {
            if (type === 'characterData') mask(target);
            else addedNodes.forEach(mask);
        }
    }).observe(document, { childList: true, characterData: true, subtree: true });
}
