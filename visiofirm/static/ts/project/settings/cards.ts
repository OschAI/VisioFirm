/** What the cards of the settings pages do alike: a form that saves, and asking before unsaved changes are left. */
import { errorText, queryAll, requireId } from '../../core/dom.js';
import { whileBusy } from '../../ui/busy.js';

/** Say beside a card's button that it is saved, for a moment. */
export function savedNote(target: HTMLElement): void {
    target.textContent = 'Saved';
    window.setTimeout(() => { if (target.textContent === 'Saved') target.textContent = ''; }, 2500);
}

/** Draw a list again; a name being typed in it stays, as does the focus on it. */
export function redrawList(list: HTMLElement, rows: readonly HTMLElement[]): void {
    const typing = queryAll<HTMLInputElement>('input', list).find((input) => input === document.activeElement && input.value !== input.defaultValue);
    const typed = typing?.value ?? '';
    // Taken from the page, it would say that it has changed, and half a name be stored.
    if (typing) typing.value = typing.defaultValue;
    list.replaceChildren(...rows);
    const again = typing && queryAll<HTMLInputElement>('input', list).find((input) => input.ariaLabel === typing.ariaLabel);
    if (!again) return;
    again.value = typed;
    again.focus();
    // What a script puts in is no change to the browser: a field left without another key says so itself.
    let told = false;
    again.addEventListener('change', () => { told = true; }, { once: true });
    again.addEventListener('blur', () => {
        if (!told && again.value !== again.defaultValue) again.dispatchEvent(new Event('change'));
    }, { once: true });
}

/** Save with `button`, and say how it went in the element `feedback`. */
export function saveWith(button: HTMLButtonElement, feedback: string, save: () => Promise<void>): Promise<void> {
    return whileBusy(button, async () => {
        const said = requireId(feedback);
        said.textContent = '';
        try {
            await save();
            savedNote(said);
        } catch (error) {
            said.textContent = errorText(error);
        }
    });
}

/** Whether each card has something that is not saved. */
const unsaved: Array<() => boolean> = [];
let leaving = false;

export const watchUnsaved = (isUnsaved: () => boolean): void => { unsaved.push(isUnsaved); };

/** Whether leaving the page, or reading it again, would lose something. */
export const hasUnsaved = (): boolean => unsaved.some((isUnsaved) => isUnsaved());

window.addEventListener('beforeunload', (event) => {
    if (!leaving && hasUnsaved()) event.preventDefault();
});

/** Go on to another page without asking again: the dialog that led here has said what is lost. */
export function leaveFor(address: string): void {
    leaving = true;
    location.href = address;
}

const differs = (a: unknown, b: unknown): boolean => JSON.stringify(a) !== JSON.stringify(b);

/** Those of `now` that are not as they were in `before`. */
function changesOf<T extends object>(now: T, before: T): Partial<T> {
    const changes: Partial<T> = {};
    for (const key in now) if (differs(now[key], before[key])) changes[key] = now[key];
    return changes;
}

/**
 * A form that its button saves; `read` gives its values. Only those changed since they were
 * read or saved are sent: the others can be somebody else's by now.
 */
export function saveForm<T extends object>(form: HTMLFormElement, feedback: string, read: () => T, save: (changes: Partial<T>) => Promise<void>): void {
    const button = form.querySelector<HTMLButtonElement>('button[type="submit"]');
    if (!button) throw new Error(`The form ${form.id} has no button to save it`);
    let saved = read();
    watchUnsaved(() => differs(read(), saved));
    form.addEventListener('submit', (event) => {
        event.preventDefault();
        void saveWith(button, feedback, async () => {
            const values = read();
            await save(changesOf(values, saved));
            saved = values;
        });
    });
}
