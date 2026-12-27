import { copyShapes } from '../core/annotypes/identity.js';
import { inView, keepAnnotations } from './state/image.js';
import { filenameOf } from './state/page.js';
import { select, selection } from './state/selection.js';
import { passesPredictionSelection } from './state/visible.js';
import { updateAnnotationSummary } from './predictionFilter.js';
import { setImageStatus } from '../project/browser/images.js';
import { currentImageSummary } from '../project/browser/opening.js';
import { plural, requireId } from '../core/dom.js';
import { box3DSaved } from './box3dSaves.js';
import { adoptEtag, saveDraft, saveFinal, submitter } from './tabs.js';
import { editState, noteEdit, trackSave, unsavedEdits, type EditState } from './shared/saves.js';
import { reloadCurrentImage } from './imageLoading.js';
import { approvableAgain, approved, shownStage } from './workflow.js';
import { did } from '../core/tourHooks.js';
import { blockApproveForMissingRequired } from './panels/object.js';
import { blockApproveForFieldIssues, fieldsVersion, fillFinalFields, saveImageFields, saveImageFieldsForApprove } from './panels/fields.js';
import { notify, notifyError } from '../ui/tray.js';
import type { Annotation, JsonValue, Stage } from '../core/types.js';

/** An image as it was approved, from the press until it is approved again. */
interface Approval {
    state: EditState;
    fields: number;
    stage: Stage | null;
    /** The page's copy: the image opened again is another one. */
    items: Annotation[];
    /** Its save is on its way. */
    saving: boolean;
}

/** The last approval of each image and tab; `checking` while its fields are looked at. */
const approvals = new Map<string, Approval | 'checking'>();

/**
 * A press that would only repeat the last one: its fields are still being
 * checked, or nothing was changed since. Sent twice, a submission would be
 * accepted by the person who made it.
 */
function repeats(key: string): boolean {
    const last = approvals.get(key);
    if (!last || last === 'checking') return last === 'checking';
    return last.state === editState(key) && last.fields === fieldsVersion() && (last.saving || last.items === inView.annotations)
        && !approvableAgain(last.stage);
}

/** The predictions the filter selects are accepted with what people drew; reveal-on-demand only hides them from the canvas. */
const accepted = (): Annotation[] => inView.annotations.filter(passesPredictionSelection);

/** What a press of Approve is for: one image as one tab edits it. */
interface Press {
    key: string;
    filename: string;
    /** Still what is in view. */
    stays: () => boolean;
}

/** Look at what may stop it: `blocked`, or the stage the image is approved at. */
async function check({ key, stays }: Press): Promise<{ blocked: boolean; stage: Stage | null }> {
    const seen = shownStage();
    const listed = currentImageSummary().catch((): undefined => undefined);
    // A required attribute left empty blocks Approve, with the field in view.
    if (blockApproveForMissingRequired(accepted())) return { blocked: true, stage: null };
    // Item fields and their required/count rules block Approve too.
    approvals.set(key, 'checking');
    try {
        const blocked = await blockApproveForFieldIssues(stays);
        // Its claim may not be answered yet: then as the list has it.
        return { blocked, stage: seen ?? (await listed)?.stage ?? null };
    } finally {
        approvals.delete(key);
    }
}

/**
 * Accept what is kept on the page, and send it. Approving accepts the
 * predictions the filter selects and drops the rest.
 */
function send({ key, filename, stays }: Press, stage: Stage | null): void {
    if (inView.annotations.some((anno) => anno.isPreannotation)) noteEdit(key);
    // The same objects, not copies: one selected, or whose text is being read, is still on the image.
    const kept = accepted();
    for (const anno of kept) anno.isPreannotation = false;
    // As approved: what is edited before they are sent is the next save's.
    const sent = copyShapes(kept);
    keepAnnotations(kept);
    // A proposal the filter left out is gone, and no longer in hand.
    if (selection.annotation && !kept.includes(selection.annotation)) select(null);
    updateAnnotationSummary();

    // In your own pass, the button submits it; the final annotation is left alone.
    const submit = submitter(filename, sent);
    const approval: Approval = { state: editState(key), fields: fieldsVersion(), stage, items: inView.annotations, saving: true };
    approvals.set(key, approval);
    void trackSave(key, `Approved, ${plural(kept.length, 'object')}`, false, async () => {
        // The item's field values are saved with the annotation, or were when the image was left.
        if (stays()) await saveImageFieldsForApprove(stays);
        if (submit) {
            await submit();
            return;
        }
        // api.js converts each annotation to the wire shape.
        await saveFinal(filename, sent, { stage });
        setImageStatus(filename, true, false);
    }).then((saved) => {
        approval.saving = false;
        // Not saved: the next press tries again.
        if (!saved && approvals.get(key) === approval) approvals.delete(key);
        // In a queue, on to the next task.
        if (!saved || !stays()) return;
        // Submitting may show what blind mode kept from you.
        if (submit && !unsavedEdits(key)) void reloadCurrentImage();
        approved();
        did('approved');
    });
}

async function approve(): Promise<void> {
    const { url, editKey: key } = inView;
    if (!url || inView.readOnly || repeats(key)) return;
    const press: Press = { key, filename: filenameOf(url), stays: () => inView.editKey === key };
    const { blocked, stage } = await check(press);
    // It was left before its fields were in: say so, rather than drop it.
    if (!press.stays()) {
        const other = inView.url === url ? 'tab' : 'image';
        notify({ tone: 'warn', title: `${press.filename} was not approved`, body: `Another ${other} was opened before it could be checked.` });
        return;
    }
    if (!blocked) send(press, stage);
}

/** The reviewer's merge becomes the image's final annotation, approved; what most passes answered fills the fields it leaves empty. */
export async function approveMerge(filename: string, kept: Annotation[], fields: Record<string, JsonValue>): Promise<void> {
    try {
        await fillFinalFields(fields);
        // It replaces what the passes were merged beside, whoever wrote that.
        adoptEtag(filename, null);
        await saveFinal(filename, kept);
        notify({ tone: 'ok', title: 'The final annotation is approved' });
        await reloadCurrentImage({ tab: { kind: 'final' }, fresh: true });
        approved();
    } catch (error) {
        notifyError('Could not approve the merge', error);
    }
}

/** Save stores the work as it stands: suggestions stay suggestions, and only Approve says the image is done. */
function save(): void {
    saveImageFields({ byHand: true });
    if (inView.readOnly || !unsavedEdits(inView.editKey)) return;
    box3DSaved();
    void saveDraft();
}

export function initSaveHandling(): void {
    requireId('save-btn').addEventListener('click', save);
    requireId('approve-btn').addEventListener('click', (event) => {
        event.preventDefault();
        void approve();
    });
}
