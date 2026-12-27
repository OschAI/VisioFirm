/** The page's look, light or dark: `data-theme` of the page, which css/theme/tokens.css has the colours for. */

export type Theme = 'light' | 'dark' | 'system';

const root = document.documentElement;
const system = window.matchMedia('(prefers-color-scheme: dark)');
const listeners: Array<() => void> = [];

/** Called when the page turned light or dark: what a script drew has the colours of before. */
export function onThemeChange(listener: () => void): void {
    listeners.push(listener);
}

/** The value of a colour of css/theme/tokens.css now, for a canvas. */
export const colourNamed = (name: string): string => getComputedStyle(root).getPropertyValue(name).trim();

let chosen: Theme = 'light';

/** Give the page a look, that of the computer from then on for `system`. */
export function showTheme(theme: Theme): void {
    chosen = theme;
    const next = theme === 'system' ? (system.matches ? 'dark' : 'light') : theme;
    if (root.dataset.theme === next) return;
    root.dataset.theme = next;
    for (const listener of listeners) listener();
}

system.addEventListener('change', () => showTheme(chosen));
