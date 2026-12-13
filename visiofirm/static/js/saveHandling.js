import { annotationCache, currentImageKey, annotations, passesPredictionFilter, projectName } from './globals.js';
import { updateAnnotationSummary } from './predictionFilter.js';
import { api } from './api.js';
import { setImageStatus } from './imageBrowser.js';
import { requireId } from './dom.js';
const BANNER_MS = 3000;
let bannerTimer = 0;
/** The brief banner at the top of the editor: green for a save, blue for other news. */
export function showBanner(message, blue = false) {
    const modal = requireId('save-modal');
    modal.querySelector('.save-message').textContent = message;
    const content = modal.querySelector('.modal-content');
    content.classList.toggle('blue-theme', blue);
    modal.style.display = 'flex';
    clearTimeout(bannerTimer);
    bannerTimer = window.setTimeout(() => { modal.style.display = 'none'; }, BANNER_MS);
}
export function initSaveHandling() {
    requireId('approve-btn').addEventListener('click', async (event) => {
        event.preventDefault();
        if (!currentImageKey) {
            alert('No image selected for annotation');
            return;
        }
        // Approving accepts the predictions the filter shows and drops the
        // rest; what survives is the annotator's.
        const kept = annotations
            .filter(passesPredictionFilter)
            .map((anno) => ({ ...anno, isPreannotation: false }));
        annotations.length = 0;
        annotations.push(...kept);
        annotationCache[currentImageKey] = [...kept];
        updateAnnotationSummary();
        const filename = decodeURIComponent(currentImageKey.split('/').pop());
        setImageStatus(filename, true, false);
        try {
            // api.js converts each annotation to the wire shape.
            await api.images.saveAnnotations(projectName, filename, kept);
            showBanner('Annotations saved successfully!');
        }
        catch (error) {
            alert(`Failed to save annotations: ${error.message}`);
        }
    });
}
//# sourceMappingURL=saveHandling.js.map