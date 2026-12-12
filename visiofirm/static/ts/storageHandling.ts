import { annotationCache, setAnnotationCache, type AnnotationCache } from './globals.js';

export function saveCacheToStorage() {
    localStorage.setItem('annotationCache', JSON.stringify(annotationCache));
}

export function loadCacheFromStorage() {
    const cached = localStorage.getItem('annotationCache');
    if (cached) {
        setAnnotationCache(JSON.parse(cached) as AnnotationCache);
    }
}