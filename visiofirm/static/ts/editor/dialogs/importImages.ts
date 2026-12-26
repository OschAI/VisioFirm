/** The Import dialog of the grid: add images or scenes to the project. */
import { requireId } from '../../core/dom.js';
import { reloadImages } from '../../project/browser/source.js';
import { addedText, importDialog } from '../../project/importDialog.js';
import { notify } from '../../ui/tray.js';
import { config, media, projectName } from '../state/page.js';

export function initImportDialog(): void {
    const dialog = importDialog('import-images');
    const kind = media === 'scene' ? 'scenes' : 'images';
    const open = (): void => dialog.open({
        project: projectName,
        title: config.projectTitle,
        media: kind,
        imported: reloadImages,
        finished: (result) => {
            // Its list of skipped files was read in the dialog.
            if (!result.rejected.length) notify({ tone: 'ok', title: `Imported ${addedText(result, kind)}` });
        },
    });
    requireId('import-images-btn').addEventListener('click', open);
    // Files dragged onto the page open the dialog, ready for the drop.
    document.addEventListener('dragover', (event) => {
        if (event.dataTransfer?.types.includes('Files') && !dialog.isOpen()) open();
    });
}
