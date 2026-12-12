import { annotationCache, currentImageKey, annotations, confidenceThreshold } from './globals.js';
import { saveCacheToStorage } from './storageHandling.js';
import { updateAnnotationSummary } from './imageHandling.js';
import { api } from './api.js';

const SAVED_BANNER_MS = 3000;

export function initSaveHandling(
    updateAnnotationStatus: (imagePath: string, isAnnotated: boolean, isPreannotated: boolean) => void,
): void {
    document.getElementById('approve-btn').addEventListener('click', async (event) => {
        if (event) event.preventDefault();

        if (!currentImageKey) {
            alert('No image selected for annotation');
            return;
        }

        // Approving accepts the predictions the annotator left above the
        // confidence slider and drops the rest; what survives is theirs.
        const kept = annotations
            .filter((anno) => !anno.isPreannotation || anno.confidence >= confidenceThreshold)
            .map((anno) => ({ ...anno, isPreannotation: false }));

        annotations.length = 0;
        annotations.push(...kept);
        annotationCache[currentImageKey] = [...kept];
        updateAnnotationSummary();
        updateAnnotationStatus(currentImageKey, true, false);
        saveCacheToStorage();

        const config = JSON.parse(document.getElementById('app-config').textContent);
        const filename = currentImageKey.split('/').pop();

        try {
            // api.js converts each annotation to the wire shape, so the COCO-ish
            // payload this used to assemble by hand (area, score, image_id --
            // none of which the server reads) is gone.
            await api.images.saveAnnotations(config.projectName, filename, kept);
            const modal = document.getElementById('save-modal');
            if (modal) {
                modal.style.display = 'flex';
                setTimeout(() => { modal.style.display = 'none'; }, SAVED_BANNER_MS);
            }
        } catch (error) {
            alert(`Failed to save annotations: ${error.message}`);
        }
    });
}
