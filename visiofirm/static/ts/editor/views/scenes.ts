/** Opening 3D scenes: converting them if need be, and streaming their points into the viewer. */
import { api } from '../../core/api.js';
import { formatBytes, requireId, requireQuery } from '../../core/dom.js';
import { latest, type IsLatest } from '../../core/latest.js';
import { PartMissing } from '../../core/loadPart.js';
import type { SceneInfo } from '../../core/types.js';
import type { View3D } from '../../scene3d/pointCloudView.js';
import { SceneCache, type ScenePayload } from '../../scene3d/sceneFile.js';
import { createLoaderMark } from '../../ui/spinner.js';
import { notifyError } from '../../ui/tray.js';
import { projectName } from '../state/page.js';
import { showBox } from './boxPanel.js';
import { reasonOf } from './newBox.js';
import { sceneFrame, showSceneInfo } from './scenePanel.js';
import { setScene, shownName, views } from './state.js';
import { emptyViewer, openViewer, pushBoxes, showUp, startViewer } from './viewer.js';

const scenes = new SceneCache();
/** The scenes opened: a slow load of the last one cannot land on this one. */
const scenesOpened = latest();
/** How often a conversion under way is asked after, in milliseconds. */
const CONVERSION_POLL_MS = 1000;

/** The loader inside the 3D view: the VisioFirm mark, what is happening, and how far it has got. */
function sceneLoader(): { root: HTMLElement; text: HTMLElement; bar: HTMLElement } {
    const root = requireId('scene-loader');
    if (!root.querySelector('.vf-loader')) root.prepend(createLoaderMark());
    return { root, text: requireQuery('.scene-loader__text', root), bar: requireQuery('.scene-loader__bar span', root) };
}

function showLoader(message: string, share: number | null, detail = false): void {
    const { root, text, bar } = sceneLoader();
    root.hidden = false;
    // Once the preview is up, only a thin bar says the rest is still coming.
    root.classList.toggle('is-detail', detail);
    text.textContent = message;
    bar.style.width = share === null ? '0' : `${Math.round(share * 100)}%`;
}

function hideLoader(): void {
    sceneLoader().root.hidden = true;
}

type ReadyScene = SceneInfo & { data_url: string };

/** A scene's state once it is converted, converting it first if nobody has. */
async function convertedScene(name: string, isLatest: IsLatest): Promise<ReadyScene | null> {
    for (;;) {
        const info = await api.scenes.get(projectName, name);
        if (!isLatest()) return null;
        if (info.ready && info.data_url) return { ...info, data_url: info.data_url };
        if (info.error) throw new Error(info.error);
        // Nothing is converting it: an import made without the job queue, or
        // a server restarted mid-way. Ask, and wait as for any other.
        const job = info.job ?? await api.scenes.convert(projectName, name, 'auto');
        showLoader(`Converting ${name}${job.detail ? `: ${job.detail}` : ''}`, job.progress);
        await new Promise((resolve) => setTimeout(resolve, CONVERSION_POLL_MS));
    }
}

let opened: Promise<unknown> = Promise.resolve();

/** Settles once the scene last opened has its box panel on screen, or has failed to open. */
export const panelReady = (): Promise<unknown> => opened;

/** The viewer with the current image's boxes, and its panel. */
async function openSceneViewer(): Promise<View3D> {
    const stage = requireId('view3d-stage');
    const view = await openViewer(stage);
    startViewer(view, stage);
    view.setPointSize(Number(requireId<HTMLInputElement>('scene-point-size').value));
    pushBoxes();
    showBox(null);
    return view;
}

/** A scene's points: a preview of them as soon as there is one, then all, with the loader saying how far it is. */
function download(url: string, isLatest: IsLatest): { preview: Promise<ScenePayload>; full: Promise<ScenePayload> } {
    const stream = scenes.open(url);
    stream.onProgress = (loaded, total) => {
        if (!isLatest()) return;
        const detail = stream.previewed !== null;
        showLoader(`${detail ? 'Full detail' : 'Loading'}: ${formatBytes(loaded)} of ${formatBytes(total)}`,
                   loaded / total, detail);
    };
    const preview = stream.previewed ? Promise.resolve(stream.previewed) : Promise.race([
        new Promise<ScenePayload>((resolve) => { stream.onPreview = resolve; }),
        stream.done,
    ]);
    return { preview, full: stream.done };
}

/** Show the scene behind the current image: its boxes at once, its points as they arrive. */
export async function showScene(name: string): Promise<void> {
    const isLatest = scenesOpened.begin();
    const stage = requireId('view3d-stage');
    // The last scene's points would take clicks and shapes that are saved to this one.
    emptyViewer();
    setScene(null);
    const opening = openSceneViewer();
    opened = Promise.allSettled([opening]);
    try {
        const view = await opening;
        if (!isLatest()) return;
        showLoader(`Opening ${name}`, null);
        const info = await convertedScene(name, isLatest);
        if (!info) return;
        setScene(info);
        showSceneInfo(info);
        const { preview, full } = download(info.data_url, isLatest);
        const first = await preview;
        if (!isLatest()) return;
        // Turned by hand meanwhile, it stands as it was turned.
        view.setScene(first, sceneFrame(views.scene ?? info));
        showUp(view);
        const detail = await full;
        if (!isLatest()) return;
        view.addDetail(detail);
        hideLoader();
        // What the GPU holds once the full scene has been drawn, for checking
        // that moving between scenes lets go of the last one.
        await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        stage.dataset.geometries = String(view.gpuGeometries());
        stage.dataset.scene = name;
    } catch (error) {
        if (!isLatest()) return;
        showLoader(`Could not open ${name}: ${reasonOf(error)}`, null);
        if (error instanceof PartMissing) notifyError(`Could not open ${name}`, error, { retry: () => void showScene(shownName()) });
    }
}

/** Start downloading a scene the annotator is likely to open next. */
export async function prefetchScene(name: string): Promise<void> {
    const info = await api.scenes.get(projectName, name);
    if (info.ready && info.data_url) scenes.prefetch(info.data_url, views.scene?.data_url ?? null);
}
