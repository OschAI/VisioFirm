/** The dialog that accepts every prediction of the project above a confidence. */
import { api } from '../../core/api.js';
import { byId, plural, requireId, requireQuery } from '../../core/dom.js';
import { latest, type IsLatest } from '../../core/latest.js';
import { reloadImages } from '../../project/browser/source.js';
import { initModal } from '../../ui/modal.js';
import { notify, notifyError } from '../../ui/tray.js';
import { projectName } from '../state/page.js';

export function initAcceptDialog(): void {
    /** The dialogs opened: an answer for one left since does nothing to the next. */
    const opened = latest();
    const modal = initModal(requireId('blind-trust-modal'), () => { opened.begin(); });
    const form = requireId<HTMLFormElement>('blind-trust-form');
    const applyButton = requireQuery<HTMLButtonElement>('button[type="submit"]', form);
    byId('ai-blind-trust')?.addEventListener('click', modal.open);
    async function accept(minConfidence: number, isLatest: IsLatest): Promise<void> {
        try {
            // One UPDATE server-side: there is no progress to poll for.
            const { accepted } = await api.predictions.accept(projectName, { min_confidence: minConfidence });
            if (isLatest()) modal.close();
            notify({ tone: 'ok', title: `Accepted ${plural(accepted, 'suggestion')}` });
            await reloadImages();
        } catch (error) {
            notifyError('Could not accept the suggestions', error, { retry: () => void accept(minConfidence, isLatest) });
        }
    }
    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        applyButton.disabled = true;
        applyButton.textContent = 'Accepting\u2026';
        try {
            // Tried again from its note, it is what was asked for, whatever the dialog says by then.
            await accept(Number(requireId<HTMLInputElement>('confidence-threshold').value), opened.watch());
        } finally {
            applyButton.disabled = false;
            applyButton.textContent = 'Accept';
        }
    });
}
