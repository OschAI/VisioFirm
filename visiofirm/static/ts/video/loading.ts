/** Opening a video of the list: its picture, its frames and what is annotated on them. */
import { api } from '../core/api.js';
import { queryAll, requireId } from '../core/dom.js';
import { showSavesOf } from '../editor/shared/saves.js';
import { failedLine, loadingLine } from '../ui/listState.js';
import { refreshShortcutsHelp } from '../ui/keyboard/shortcutsHelp.js';
import { notifyError } from '../ui/tray.js';
import { forgetEdits } from './edits.js';
import { leaveFields, loadFields } from './items/fields.js';
import { letGo } from './letGo.js';
import { loadSource, pause, requirePictures, seek } from './player.js';
import { askForVideo, readAnnotations, saveFrames, videoKey } from './saving.js';
import { clip, frameNumber, indexOf, lastIndex, openClip, setAtOnce, setFrames, setSize } from './state/clip.js';
import { clearFrames, inView } from './state/frames.js';
import { projectName } from './state/page.js';
import { setRange } from './state/range.js';
import { select } from './state/selection.js';
import { setEmptyTag } from './state/versions.js';
import { resetView } from './state/view.js';
import { showAll } from './timeline/scale.js';
import { pictureCame } from './waiting.js';

export const videoItems = queryAll('.video-item');
let shownItem: HTMLElement | null = null;

const itemOf = (videoId: number): HTMLElement | undefined =>
    videoItems.find((item) => Number(item.dataset.videoId) === videoId);
export const videoName = (videoId: number): string => itemOf(videoId)?.dataset.filename ?? 'a video';

/** Over the canvas until the video's frames and annotations are here. */
const overlay = requireId('loading-overlay');
export const isVideoReady = (): boolean => overlay.hidden;

/** Nothing to edit, or to save under the video's name: until the next one's frames are here, or when they did not come. */
function clearAll(): void {
    letGo('video');
    select(null);
    setFrames([]);
    clearFrames();
    forgetEdits();
    setRange(null);
}

function markShown(item: HTMLElement): void {
    shownItem = item;
    for (const other of videoItems) {
        other.classList.toggle('selected', other === item);
        other.setAttribute('aria-current', String(other === item));
    }
    openClip(Number(item.dataset.videoId), item.dataset.filename ?? '', Number(item.dataset.fps) || 30);
    showSavesOf(videoKey(Number(item.dataset.videoId)));
    requireId('video-name').textContent = clip.name;
}

/** Open a video, at a frame of it. */
async function loadVideo(item: HTMLElement, at = 0): Promise<void> {
    const isLatest = askForVideo();
    // At once, so that nothing more is done to a video that is being left.
    // Unsent frames are kept and retried, so the next video loads whatever the save does.
    pause();
    letGo('video');
    void saveFrames();
    clearAll();
    markShown(item);
    overlay.replaceChildren(loadingLine('the video'));
    overlay.hidden = false;
    pictureCame();
    const videoId = Number(item.dataset.videoId);
    await leaveFields();
    if (!isLatest()) return;
    try {
        await loadSource(item.dataset.url ?? '');
        if (!isLatest()) return;
        const [frames, videos] = await Promise.all([api.videos.frames(projectName, videoId), api.videos.list(projectName)]);
        if (!isLatest()) return;
        const about = videos.find(({ id }) => id === videoId);
        if (!about) throw new Error('it was deleted meanwhile');
        setEmptyTag(about.empty_frame_etag ?? '');
        setSize(about);
        setAtOnce(about.frames_at_once ?? 0);
        setFrames(frames);
        await readAnnotations();
        if (!isLatest()) return;
        await loadFields(videoId);
        if (!isLatest()) return;
        await requirePictures(indexOf(at) ?? 0);
        if (!isLatest()) return;
    } catch (error) {
        if (!isLatest()) return;
        // Nothing to draw on: what is drawn without its frames would replace what they hold.
        clearAll();
        const retry = (): void => void loadVideo(item, at);
        overlay.replaceChildren(failedLine('the video', retry));
        notifyError('Could not load the video', error, { retry });
        return;
    }
    // The event and segment tasks come with it.
    refreshShortcutsHelp();
    showAll();
    resetView();
    seek(indexOf(at) ?? 0);
    requireId('frame-total').textContent = String(frameNumber(lastIndex()));
    requireId<HTMLInputElement>('frame-input').max = String(frameNumber(lastIndex()));
    overlay.hidden = true;
}

/** Show a frame, by its number, of this or of another video. */
export async function openFrame(videoId: number, frame: number): Promise<void> {
    const item = itemOf(videoId);
    if (clip.id !== videoId && item) {
        await loadVideo(item, frame);
        return;
    }
    pause();
    seek(indexOf(frame) ?? inView.index);
}

/** Open the video after or before the one shown, around the ends of the list. */
export function navigateVideo(step: -1 | 1): void {
    if (!videoItems.length || !shownItem) return;
    void loadVideo(videoItems[(videoItems.indexOf(shownItem) + step + videoItems.length) % videoItems.length]);
}

/** A picture of each video, for the list. */
async function thumbnail(img: HTMLImageElement): Promise<void> {
    const probe = document.createElement('video');
    probe.muted = true;
    probe.preload = 'auto';
    probe.src = img.dataset.videoUrl ?? '';
    await new Promise<void>((resolve, reject) => {
        probe.addEventListener('loadeddata', () => resolve(), { once: true });
        probe.addEventListener('error', () => reject(new Error('unreadable')), { once: true });
    });
    const shot = document.createElement('canvas');
    shot.width = 128;
    shot.height = Math.round((128 * probe.videoHeight) / Math.max(1, probe.videoWidth));
    shot.getContext('2d')?.drawImage(probe, 0, 0, shot.width, shot.height);
    img.src = shot.toDataURL('image/jpeg', 0.8);
    probe.removeAttribute('src');
}

export function initVideos(): void {
    for (const item of videoItems) {
        item.addEventListener('click', () => void loadVideo(item));
        const img = item.querySelector<HTMLImageElement>('img');
        if (img) thumbnail(img).catch(() => img.removeAttribute('src'));
    }
    if (videoItems.length) void loadVideo(videoItems[0]);
}
