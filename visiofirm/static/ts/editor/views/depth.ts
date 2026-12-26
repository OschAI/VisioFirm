/** An image's depth: estimated once, by the model picked beside the cloud. */
import { api } from '../../core/api.js';
import { byId } from '../../core/dom.js';
import type { DepthInfo, DepthModel } from '../../core/types.js';
import { loadCamera } from '../../scene3d/camera.js';
import { menuSays } from '../../ui/listState.js';
import { refreshSelect } from '../../ui/select.js';
import { notifyError } from '../../ui/tray.js';
import { projectName } from '../state/page.js';
import { shownName, viewChanges, views } from './state.js';
import { reloadCloud } from './viewer.js';

const depthByImage = new Map<string, DepthInfo>();
/** Which backend estimates depth. Empty until the catalogue has been read. */
let depthModel = '';
let modelsRead = false;

/** Another image: the last one's depth is read again if it comes back. */
export const forgetDepth = (): void => depthByImage.clear();

/** The depth map for the current image, estimating it the first time. */
export async function depthFor(name: string, refresh = false): Promise<DepthInfo> {
    const cached = depthByImage.get(name);
    if (cached && !refresh && (!depthModel || cached.model === depthModel)) return cached;
    const body = depthModel ? { model: depthModel, refresh } : { refresh };
    const info = await api.depth.estimate(projectName, name, body);
    depthByImage.set(name, info);
    if (name === shownName()) showCamera(info);
    return info;
}

/**
 * Say which camera the cloud is being built with.
 *
 * It matters more than it looks: unprojection is linear in 1/f, so a guessed
 * focal length shears the cloud and every box drawn in it leans with the
 * shear. MoGe infers the camera per image; the YOLO26 heads do not, and then
 * an assumed 60 degree lens is the best there is.
 */
function showCamera(info: DepthInfo): void {
    const line = byId('depth-camera');
    if (!line) return;
    const span = `${info.min_depth.toFixed(1)}-${info.max_depth.toFixed(1)} m`;
    line.textContent = info.camera
        ? `${span} - camera inferred, ${info.camera.hfov_degrees.toFixed(0)} degree lens`
        : `${span} - camera assumed, 60 degree lens`;
}

/** Fill the model picker once; the catalogue does not change under us. */
export async function loadDepthModels(): Promise<void> {
    const select = byId<HTMLSelectElement>('depth-model');
    if (!select || modelsRead) return;
    menuSays(select, 'Loading models…');
    let models: DepthModel[];
    try {
        models = await api.depth.models(projectName);
    } catch {
        // The server's own choice applies; opening the 3D view again asks again.
        if (!modelsRead) menuSays(select, 'Not loaded: the default is used');
        return;
    }
    // Asked for twice, by one image and the next.
    if (modelsRead) return;
    modelsRead = true;
    select.replaceChildren();
    for (const model of models) {
        const option = document.createElement('option');
        option.value = model.name;
        option.textContent = model.label;
        option.dataset.desc = model.note;
        option.selected = model.default;
        select.append(option);
        if (model.default) depthModel = model.name;
    }
    refreshSelect(select);
    select.addEventListener('change', () => {
        depthModel = select.value;
        void reestimate();
    });
    byId('depth-reestimate')?.addEventListener('click', () => void reestimate(true));
}

/** The depth map this image has already, computing nothing; null when it has none. */
export async function storedDepth(name: string): Promise<DepthInfo | null> {
    if (!(await loadCamera(projectName, name))?.has_depth) return null;
    const info = await api.depth.get(projectName, name);
    depthByImage.set(name, info);
    if (name === shownName()) showCamera(info);
    return info;
}

/** Re-run depth for the current image and rebuild the cloud from it. */
async function reestimate(force = false): Promise<void> {
    const name = shownName();
    const button = byId<HTMLButtonElement>('depth-reestimate');
    if (!name || !views.viewer) return;
    if (button) button.disabled = true;
    const isLatest = viewChanges.watch();
    try {
        await depthFor(name, force);
        if (isLatest()) await reloadCloud(name, isLatest);
    } catch (error) {
        notifyError('Could not re-estimate depth', error, { retry: () => { if (isLatest()) void reestimate(force); } });
    } finally {
        if (button) button.disabled = false;
    }
}
