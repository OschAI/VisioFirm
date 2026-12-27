import {
    adoptEtag, isFinished, readOf, readTab, saveDraft, showingFinal, type ReloadOptions, type TabRead,
} from './tabs.js';
import { copyShapes } from '../core/annotypes/identity.js';
import { api } from '../core/api.js';
import { query } from '../core/dom.js';
import type { Annotation, AnnotationPage } from '../core/types.js';
import { keepDraft } from './autosave.js';
import { saveImageFields } from './panels/fields.js';
import { endHistory, leaveForMerge, pushToUndoStack, redoable, undoable } from './annotations.js';
import { showImageDetails } from './panels/side.js';
import { askAndTurn, askWhose, isAsked } from './shared/conflict.js';
import { recognise } from './shared/matching.js';
import type { Merged, Side } from './shared/merging.js';
import { mergeImage } from './tools/mergeMasks.js';
import {
    changedSince, discardEdits, forgetFailure, isOnItsWay, markOf, noteEdit, pendingSaves, showSavesOf, unsavedEdits,
} from './shared/saves.js';
import { openTask } from './workflow.js';
import { latest } from '../core/latest.js';
import { notify, notifyError } from '../ui/tray.js';
import { inView, putInView, setAnnotations, setPicture } from './state/image.js';
import { filenameOf, media, projectName } from './state/page.js';
import { typeOf, work } from './state/task.js';
import { loadPicture } from './pictures.js';
import { inHand } from './state/tool.js';
import { resizeCanvas } from './canvasSize.js';
import { letGo } from './interaction.js';
import { forgetCamera, loadCamera } from '../scene3d/camera.js';
import { prepareSegmentor } from './tools/sam.js';
import { saveBox3DEdits } from './box3dSaves.js';
import { showScene } from './views/scenes.js';
import { enterChosenView, showsDepth } from './views/viewModes.js';
import { updateClassTags } from './classBar.js';
import { selectForTask } from './taskSwitcher.js';
import { resetReveal, updateAnnotationSummary } from './predictionFilter.js';
import { setImageStatus } from '../project/browser/images.js';
import { imageShown } from '../project/browser/opening.js';
import { updateKeypointsHint } from './tools/keypoints.js';

/** The page's copy of an image left with edits the server lacks, by edit key: it comes back with its image. */
const keptCopies = new Map<string, Annotation[]>();

/** Keep the current image's edits as a draft before it is shown in another tab, of a finished one in the page; false when they could not be. */
export async function keepCurrentEdits(): Promise<boolean> {
    saveImageFields();
    return !inView.editKey || !unsavedEdits(inView.editKey) || isFinished() || saveDraft();
}

/** Put these in place of an image's annotations, in view or not. */
function putMerged(editKey: string, annotations: Annotation[]): void {
    if (editKey !== inView.editKey) {
        keptCopies.set(editKey, annotations);
        return;
    }
    setAnnotations(annotations);
    selectForTask();
    updateClassTags();
    updateAnnotationSummary();
}

/** Where both decided, what one of the two did there, with the image open to see it. */
async function keepOne(editKey: string, merged: Merged, side: Side): Promise<boolean> {
    if (editKey !== inView.editKey) await selectImage(editKey.slice(0, editKey.lastIndexOf('#')), { tab: { kind: 'final' } });
    if (editKey !== inView.editKey || !pushToUndoStack()) return false;
    putMerged(editKey, merged.keep(side, inView.annotations));
    return true;
}

/**
 * Someone changed an image while the page held unsaved edits to it: the two
 * are made one (shared/merging.ts), the next save is checked against what they
 * saved, and what both decided is asked about. One undo takes all that back.
 */
export async function mergeServerCopy(editKey: string): Promise<Merged> {
    const filename = filenameOf(editKey);
    const page = await api.images.annotations(projectName, filename);
    const here = editKey === inView.editKey ? inView.annotations : keptCopies.get(editKey) ?? [];
    const server = [...page.annotations, ...page.preannotations];
    const read = readOf(filename);
    const merged = mergeImage(here, read.objects, server, (a) => typeOf(a).perItem);
    adoptEtag(filename, page.etag, copyShapes(server));
    forgetFailure(editKey);
    leaveForMerge(editKey, here, askAndTurn(
        read, () => readOf(filename), ({ etag, objects }) => adoptEtag(filename, etag, objects),
        () => askWhose(merged, editKey, filename, (side) => keepOne(editKey, merged, side)),
    ));
    noteEdit(editKey);
    putMerged(editKey, merged.annotations);
    return merged;
}

/**
 * Leave the image in view: its edits are saved as a draft when the person
 * wants that, and the page's copy is kept for as long as the server lacks it.
 */
function leaveImage(): void {
    if (!inView.editKey) return;
    // Moving on ends any 3D box edit.
    saveBox3DEdits();
    keepDraft();
    if (unsavedEdits(inView.editKey) > 0 || pendingSaves().has(inView.editKey)) keptCopies.set(inView.editKey, [...inView.annotations]);
    else keptCopies.delete(inView.editKey);
}

/**
 * The page takes the server's copy of an image. What it knew of it goes on as
 * the same shapes, for the steps back and for what is still asked about; a
 * copy that somebody else saved ends the steps back, which would undo theirs.
 */
function takeServerCopy(editKey: string, server: Annotation[], etag: string | null | undefined): void {
    const filename = filenameOf(editKey);
    const read = readOf(filename);
    if (undoable(editKey) || redoable(editKey) || isAsked(editKey)) recognise(read.objects, server);
    if (read.etag !== etag && endHistory(editKey)) {
        notify({
            tone: 'info', title: `Undo starts anew in ${filename}`,
            body: 'It was changed on the server meanwhile, so the steps before that cannot be taken back.',
        });
    }
    adoptEtag(filename, etag, copyShapes(server));
}

/** The images asked for: one that loads after a later one is not shown. */
const imagesAsked = latest();

/** Show the image in view again, from the server, whatever image was asked for since. */
export const reloadCurrentImage = async (options: ReloadOptions = { fresh: true }): Promise<boolean> =>
    inView.url !== null && selectImage(inView.url, options);

/**
 * Let go of the image in view for the one just read under `editKey`; the
 * page's own copy of that one, when it is to be shown instead of the server's.
 */
function handOver(editKey: string, { fresh, newer, pending }: { fresh: boolean; newer: boolean; pending: boolean }): Annotation[] | null {
    // The same tab again, edited or saved meanwhile, or being saved: it stays as it is here.
    if (newer) return inView.annotations;
    if (!fresh) {
        leaveImage();
        return (pending || unsavedEdits(editKey) > 0 ? keptCopies.get(editKey) : null) ?? null;
    }
    for (const key of new Set([inView.editKey, editKey])) {
        keptCopies.delete(key);
        if (key) discardEdits(key);
    }
    return null;
}

/** What a 3D project and its tools need of the image just put in view. */
function prepareTools(filename: string, another: boolean): void {
    // The one-click tool is in hand: have the server encode this image.
    if (inHand.tool === 'magic') void prepareSegmentor();
    if (work.type.shape !== 'box3d') return;
    // The camera is per image, and the 2D canvas needs it to project
    // this image's 3D boxes. Not awaited: the boxes appear as soon as
    // it lands, and the photograph should not wait on a round trip.
    forgetCamera();
    void loadCamera(projectName, filename);
    if (another) enterChosenView();
}

/** What stands around the canvas follows the image just put in view. */
function showAround(filename: string, page: AnnotationPage): void {
    // Someone's own pass says nothing about the image's final status.
    const isAnnotated = page.annotations.length > 0 || page.reviewed;
    if (showingFinal()) setImageStatus(filename, isAnnotated, page.preannotations.length > 0 && !isAnnotated);
    const info = query('.image-info-text');
    const { picture } = inView;
    if (info) info.textContent = media !== 'scene' && picture ? `${filename} \u00b7 ${picture.width}\u00d7${picture.height}` : filename;
    resetReveal();
    updateAnnotationSummary();
    showImageDetails(filename);
    openTask(filename);
}

/**
 * Show an image; false when it was not, because another was asked for
 * meanwhile or it could not be read. The one before stays in view, whole and
 * editable, until this one is here: nothing is ever shown, or saved, under
 * another image's name. Unsaved edits come back with their image and tab;
 * `fresh` lets go of them for what the server has, for when something else
 * (the assistant, a reload after a conflict) changed it there. Edits made
 * while it is read, and those being saved, are newer than that, and stay.
 */
export async function selectImage(
    url: string, { fresh = false, tab, retry }: ReloadOptions & { retry?: () => void } = {},
): Promise<boolean> {
    const isLatest = imagesAsked.begin();
    const filename = filenameOf(url);
    // A 3D scene has no picture to load first: its points stream into the
    // viewer once its boxes are in.
    const scene = media === 'scene';
    // Saves that land while it is read are not in what was read.
    const pending = pendingSaves();
    const before = markOf(inView.editKey);
    let img: HTMLImageElement | null;
    let read: TabRead;
    try {
        [img, read] = await Promise.all([scene ? null : loadPicture(url, fresh), readTab(url, tab)]);
    } catch (error) {
        if (!isLatest()) return false;
        imageShown(null);
        notifyError(`Could not open ${filename}`, error, { retry: retry ?? (() => void selectImage(url, { fresh, tab })) });
        return false;
    }
    if (!isLatest()) return false;

    const { page, editKey } = read;
    if (editKey !== inView.editKey) letGo('image');
    const newer = editKey === inView.editKey && (changedSince(editKey, before) || isOnItsWay(editKey));
    const kept = handOver(editKey, { fresh, newer, pending: pending.has(editKey) });
    read.adopt();
    const another = url !== inView.url;
    putInView(url, editKey);
    imageShown(url);
    // The same image read again keeps its depth picture, when that is what is shown.
    if (img && (another || !showsDepth())) setPicture(img);
    // Saves are checked against the copy the page shows: the server's,
    // or the one kept from an earlier visit, read under an earlier ETag.
    const server = [...page.annotations, ...page.preannotations];
    if (!kept && showingFinal()) takeServerCopy(editKey, server, page.etag);
    setAnnotations(kept ?? server);
    showSavesOf(editKey);
    if (!scene) prepareTools(filename, another);
    selectForTask();
    updateKeypointsHint();
    updateClassTags();
    resizeCanvas();
    showAround(filename, page);
    if (scene) void showScene(filename);
    return true;
}
