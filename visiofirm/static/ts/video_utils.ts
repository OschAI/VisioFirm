import type { Annotation, Point } from './types.js';
import type { ViewTransform } from './videoTypes.js';

export function getTextColor(bgColor: string): string {
    const r = parseInt(bgColor.slice(1, 3), 16);
    const g = parseInt(bgColor.slice(3, 5), 16);
    const b = parseInt(bgColor.slice(5, 7), 16);
    const luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
    return luminance > 0.5 ? '#000' : '#fff';
}

export function darkenColor(hex: string, percent = 20): string {
    const channel = (offset: number) =>
        Math.floor(parseInt(hex.slice(offset, offset + 2), 16) * (1 - percent / 100))
            .toString(16).padStart(2, '0');
    return `#${channel(1)}${channel(3)}${channel(5)}`;
}

export function formatTime(seconds: number): string {
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
}

export function toImageCoords(canvasX: number, canvasY: number, viewport: ViewTransform): Point {
    return { x: (canvasX - viewport.x) / viewport.zoom, y: (canvasY - viewport.y) / viewport.zoom };
}

export function toCanvasCoords(x: number, y: number, viewport: ViewTransform): Point {
    return { x: viewport.x + x * viewport.zoom, y: viewport.y + y * viewport.zoom };
}

export function clampToImageBounds(point: Point, currentVideo: HTMLVideoElement | null): Point {
    if (!currentVideo) return point;
    return {
        x: Math.max(0, Math.min(point.x, currentVideo.videoWidth)),
        y: Math.max(0, Math.min(point.y, currentVideo.videoHeight))
    };
}

export function clampAnnotationToBounds(annotation: Annotation, currentVideo: HTMLVideoElement | null): void {
    if (!currentVideo || annotation.type !== 'rect') return;
    annotation.x = Math.max(0, annotation.x);
    annotation.y = Math.max(0, annotation.y);
    annotation.width = Math.min(annotation.width, currentVideo.videoWidth - annotation.x);
    annotation.height = Math.min(annotation.height, currentVideo.videoHeight - annotation.y);
}

export function clampPosition(annotation: Annotation, currentVideo: HTMLVideoElement | null): void {
    if (!currentVideo || annotation.type !== 'rect') return;
    annotation.x = Math.max(0, Math.min(annotation.x, currentVideo.videoWidth - annotation.width));
    annotation.y = Math.max(0, Math.min(annotation.y, currentVideo.videoHeight - annotation.height));
}

function isPointInAnnotation(imgPoint: Point, annotation: Annotation): boolean {
    if (annotation.type === 'rect') {
        return imgPoint.x >= annotation.x && imgPoint.x <= annotation.x + annotation.width &&
               imgPoint.y >= annotation.y && imgPoint.y <= annotation.y + annotation.height;
    } else if (annotation.type === 'polygon') {
        const points = annotation.points;
        let inside = false;
        for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
            const xi = points[i].x, yi = points[i].y;
            const xj = points[j].x, yj = points[j].y;
            const intersect = ((yi > imgPoint.y) !== (yj > imgPoint.y)) &&
                (imgPoint.x < (xj - xi) * (imgPoint.y - yi) / (yj - yi) + xi);
            if (intersect) inside = !inside;
        }
        return inside;
    }
    return false;
}

/** The topmost annotation under a point, or `null`. */
export function findAnnotationByPoint(imgPoint: Point, annotations: Annotation[]): Annotation | null {
    for (let i = annotations.length - 1; i >= 0; i--) {
        if (isPointInAnnotation(imgPoint, annotations[i])) return annotations[i];
    }
    return null;
}

/**
 * Move one handle by (dx, dy) in image pixels.
 *
 * Rect handles are numbered 0 top-left, 1 top-right, 2 bottom-left,
 * 3 bottom-right, 4 top-mid, 5 bottom-mid, 6 left-mid, 7 right-mid; a polygon's
 * handle is its vertex index. The caller clamps to the frame afterwards.
 */
export function resizeAnnotation(anno: Annotation, index: number, dx: number, dy: number): void {
    if (anno.type === 'rect') {
        switch (index) {
            case 0: // top-left
                anno.x += dx;
                anno.y += dy;
                anno.width -= dx;
                anno.height -= dy;
                break;
            case 1: // top-right
                anno.y += dy;
                anno.width += dx;
                anno.height -= dy;
                break;
            case 2: // bottom-left
                anno.x += dx;
                anno.width -= dx;
                anno.height += dy;
                break;
            case 3: // bottom-right
                anno.width += dx;
                anno.height += dy;
                break;
            case 4: // top-mid
                anno.y += dy;
                anno.height -= dy;
                break;
            case 5: // bottom-mid
                anno.height += dy;
                break;
            case 6: // left-mid
                anno.x += dx;
                anno.width -= dx;
                break;
            case 7: // right-mid
                anno.width += dx;
                break;
        }
        if (anno.width < 0) {
            anno.x += anno.width;
            anno.width = Math.abs(anno.width);
        }
        if (anno.height < 0) {
            anno.y += anno.height;
            anno.height = Math.abs(anno.height);
        }
        anno.width = Math.max(1, anno.width);
        anno.height = Math.max(1, anno.height);
    } else if (anno.type === 'polygon' && index >= 0) {
        anno.points[index].x += dx;
        anno.points[index].y += dy;
    }
}

/** A deep copy through JSON, which is what the undo stack and frame map store. */
export function deepCopy<T>(value: T): T {
    return JSON.parse(JSON.stringify(value));
}
