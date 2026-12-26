/**
 * The photographs of the image in view and of the ones beside it: those load,
 * and are decoded, while this one is looked at, and are let go of once they
 * are no longer beside it.
 */
import { preferences } from '../core/preferences.js';
import { cameBack } from '../core/session.js';
import { fitZoomOf, viewport } from './state/view.js';

interface Loading {
    picture: HTMLImageElement;
    ready: Promise<HTMLImageElement>;
}

/** By URL: at most the image in view or asked for, the next and the previous one. */
const kept = new Map<string, Loading>();

/**
 * The largest picture decoded ahead, in pixels: that holds the page up once
 * for some 60 ms, and takes 100 MB each. A larger one is only downloaded.
 */
const DECODED_AHEAD = 25e6;

function load(url: string, priority: 'high' | 'low'): Loading {
    const picture = new Image();
    picture.fetchPriority = priority;
    const ready = new Promise<HTMLImageElement>((resolve, reject) => {
        picture.onload = () => resolve(picture);
        picture.onerror = () => reject(new Error('The picture could not be read'));
    });
    picture.src = url;
    const loading = { picture, ready };
    kept.set(url, loading);
    // Asked for again, it is loaded again.
    ready.catch(() => { if (kept.get(url) === loading) kept.delete(url); });
    return loading;
}

/** An image's photograph, loaded; `fresh` when what the page has of it may be out of date. */
export async function loadPicture(url: string, fresh: boolean): Promise<HTMLImageElement> {
    try {
        return await ((!fresh && kept.get(url)) || load(url, 'high')).ready;
    } catch (error) {
        if (await cameBack()) return load(url, 'high').ready;
        throw error;
    }
}

const whenIdle = (task: () => void): void => {
    // Safari has none.
    if ('requestIdleCallback' in window) window.requestIdleCallback(task);
    else setTimeout(task, 200);
};

/**
 * Have the browser decode a picture as it will be shown. It keeps what it
 * decoded for drawing apart from what `decode()` gives, so it has to be drawn.
 */
function decodeAhead(picture: HTMLImageElement): void {
    const context = document.createElement('canvas').getContext('2d');
    if (!context || picture.width * picture.height > DECODED_AHEAD || !viewport.width) return;
    context.canvas.width = viewport.width;
    context.canvas.height = viewport.height;
    const zoom = preferences.initial_zoom === 'actual' ? 1 : fitZoomOf(picture);
    context.drawImage(picture, 0, 0, picture.width * zoom, picture.height * zoom);
    // Drawing is put off until it is read.
    context.getImageData(0, 0, 1, 1);
}

/** `url` is asked for: let go of all pictures but it and those `beside` it, and stop those on their way. */
export function keepPictures(url: string, beside: readonly string[]): void {
    for (const [other, { picture }] of kept) {
        if (other === url || beside.includes(other)) continue;
        kept.delete(other);
        // Still on its way: not wanted any more.
        if (!picture.complete) picture.src = '';
    }
}

/** `url` is in view: get the pictures `beside` it ready, and let go of all others. */
export function preparePictures(url: string, beside: readonly string[]): void {
    keepPictures(url, beside);
    for (const near of beside) {
        if (kept.has(near)) continue;
        load(near, 'low').ready.then((picture) => {
            whenIdle(() => { if (kept.get(near)?.picture === picture) decodeAhead(picture); });
        // It costs nothing when it fails: it loads when it is opened.
        }).catch(() => {});
    }
}
