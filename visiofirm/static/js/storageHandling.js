import { annotationCache, setAnnotationCache } from './globals.js';
export function saveCacheToStorage() {
    localStorage.setItem('annotationCache', JSON.stringify(annotationCache));
}
export function loadCacheFromStorage() {
    const cached = localStorage.getItem('annotationCache');
    if (cached) {
        setAnnotationCache(JSON.parse(cached));
    }
}
//# sourceMappingURL=storageHandling.js.map