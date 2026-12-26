/** The Add classes dialog of a project's card. */
import { api } from '../../core/api.js';
import { errorText, requireId, requireQuery } from '../../core/dom.js';
import { latest } from '../../core/latest.js';
import { offerToAsk } from '../../ui/askForChange.js';
import { initModal } from '../../ui/modal.js';
import { notify, notifyError } from '../../ui/tray.js';
import { classPicker, parseClasses } from '../classPicker.js';

const form = requireId<HTMLFormElement>('classes-form');
const input = requireId<HTMLInputElement>('new-class-names');
const submit = requireQuery<HTMLButtonElement>('button[type="submit"]', form);
/** The dialogs opened: an answer for one left since does nothing to the next. */
const opened = latest();
const modal = initModal(requireId('classes-modal'), () => { opened.begin(); });

let project = '';
/** What it is called. */
let title = '';
/** Its classes, in lower case: they are not offered again. */
let existing: string[] = [];
const picker = classPicker(input, requireId('new-class-picker'), () => existing);
const fresh = (): string[] => parseClasses(input.value).filter((name) => !existing.includes(name.toLowerCase()));
/** Classes are on their way: the button waits for the answer. */
let adding = false;
const refresh = (): void => { submit.disabled = adding || !fresh().length; };

export async function openClassesDialog(folder: string, name: string): Promise<void> {
    const isLatest = opened.begin();
    project = folder;
    title = name;
    existing = [];
    requireId('classes-project-name').textContent = title;
    const note = requireId('existing-classes');
    note.textContent = '';
    picker.reset();
    refresh();
    modal.open();
    try {
        const classes = await api.projects.classes(project);
        if (!isLatest()) return;
        existing = classes.map((one) => one.toLowerCase());
        note.textContent = `Already in the project: ${classes.join(', ')}. New classes are numbered after them.`;
    } catch (error) {
        if (!isLatest()) return;
        note.textContent = `Could not load the existing classes: ${errorText(error)}`;
    }
    picker.render();
    refresh();
}

input.addEventListener('input', refresh);
form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const isLatest = opened.watch();
    const [to, called, typed, names] = [project, title, input.value, fresh()];
    // Typed while the ones before go: those come next.
    if (adding || !names.length) return;
    adding = true;
    refresh();
    try {
        await api.projects.addClasses(to, names);
        if (isLatest() && input.value === typed) modal.close();
        else notify({ tone: 'ok', title: `Added ${names.join(', ')} to ${called}` });
        if (isLatest()) existing.push(...names.map((name) => name.toLowerCase()));
    } catch (error) {
        if (!await offerToAsk(to, error)) notifyError(`Could not add the classes to ${called}`, error);
    } finally {
        adding = false;
        refresh();
    }
});
