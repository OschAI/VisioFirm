/** The sample project: made the first time, then the one the person has. */
import { call } from '../core/api.js';
import { editorOf } from '../core/api/paths.js';
import { notifyError } from '../ui/tray.js';

/** Open it; `button` waits while it is made. */
export async function openSample(button: HTMLButtonElement): Promise<void> {
    button.disabled = true;
    try {
        const { project } = await call<{ project: string }>('POST', '/projects/sample', {});
        location.assign(editorOf(project));
    } catch (error) {
        button.disabled = false;
        notifyError('Could not open the sample project', error);
    }
}
