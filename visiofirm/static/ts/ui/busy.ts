/** One request for one press: while it runs, the button that asked for it is off. */
import { h, requireQuery } from '../core/dom.js';

/** Run `act` with `button` off until it is done, so that a double click does it once; the focus stays where it was. */
export async function whileBusy(button: HTMLButtonElement, act: () => Promise<void>): Promise<void> {
    if (button.disabled) return;
    const focused = document.activeElement === button;
    button.disabled = true;
    try {
        await act();
    } finally {
        button.disabled = false;
        if (focused && document.activeElement === document.body) button.focus();
    }
}

/** A button that does one thing at a time; `failed` says what went wrong with it. */
export function busyButton(text: string, look: string, act: () => Promise<void>, failed: (error: unknown) => void): HTMLButtonElement {
    const button: HTMLButtonElement = h('button', {
        type: 'button', class: look, onclick: () => void whileBusy(button, () => act().catch(failed)),
    }, text);
    return button;
}

/** Send a form once, however often its button is pressed; `send` says itself what failed. */
export function onSubmit(form: HTMLFormElement, send: () => Promise<void>): void {
    const button = requireQuery<HTMLButtonElement>('button[type="submit"]', form);
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        void whileBusy(button, send);
    });
}
