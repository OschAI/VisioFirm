/** Many buttons as one Tab stop: the arrow keys, Home and End go between them, and Tab goes on past them. */

const STEPS: Record<string, (at: number, count: number) => number> = {
    ArrowRight: (at, count) => (at + 1) % count,
    ArrowDown: (at, count) => (at + 1) % count,
    ArrowLeft: (at, count) => (at + count - 1) % count,
    ArrowUp: (at, count) => (at + count - 1) % count,
    Home: () => 0,
    End: (_at, count) => count - 1,
};

/** For the buttons that `host` has at any time and that are shown: they may be drawn again, and filtered. */
export function oneStop(host: HTMLElement): void {
    const all = (): HTMLButtonElement[] => Array.from(host.querySelectorAll('button'));
    // As far as this list goes: all of it can be on a part of the page that is not shown yet.
    const isHidden = (button: HTMLButtonElement): boolean => {
        const hidden = button.closest('[hidden]');
        return hidden !== null && hidden !== host && host.contains(hidden);
    };
    const shown = (): HTMLButtonElement[] => all().filter((button) => !button.disabled && !isHidden(button));
    const keep = (wanted?: HTMLButtonElement): void => {
        const buttons = shown();
        const stop = wanted ?? buttons.find(({ tabIndex }) => tabIndex === 0)
            ?? buttons.find((button) => button.getAttribute('aria-pressed') === 'true') ?? buttons[0];
        for (const button of all()) button.tabIndex = button === stop ? 0 : -1;
    };
    host.addEventListener('focusin', ({ target }) => { if (target instanceof HTMLButtonElement) keep(target); });
    host.addEventListener('keydown', (event) => {
        const buttons = shown();
        const at = buttons.findIndex((button) => button === event.target);
        const step = STEPS[event.key];
        if (event.defaultPrevented || at < 0 || !step || event.altKey || event.ctrlKey || event.metaKey) return;
        event.preventDefault();
        buttons[step(at, buttons.length)].focus();
    });
    new MutationObserver(() => { keep(); }).observe(host, { childList: true, subtree: true, attributes: true, attributeFilter: ['hidden', 'disabled'] });
    keep();
}
