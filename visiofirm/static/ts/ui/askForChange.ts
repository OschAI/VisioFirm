/**
 * A locked class list: "Ask for this change" sends what was wanted to whoever decides on it.
 * A page that knows of the lock asks at once (`askForChanges`); one that learns of it from a
 * refusal passes that on (`offerToAsk`).
 */
import { api, ApiError } from '../core/api.js';
import { isRecord } from '../core/json.js';
import type { AskedChange, ClassLock } from '../core/types.js';
import { vfConfirm } from './dialog.js';
import { notify, notifyError } from './tray.js';

const listed = (names: readonly string[]): string => names.join(', ');

function words(change: AskedChange): string {
    switch (change.action) {
        case 'add': return `Add ${listed(change.classes)}`;
        case 'rename': return `Rename ${change.from} to ${change.to}`;
        case 'merge': return `Merge ${listed(change.sources)} into ${change.target}`;
        case 'delete': return `Delete ${change.name}${change.delete_annotations ? ' and its annotations' : ''}`;
        case 'reorder': return `Order: ${listed(change.classes)}`;
        case 'recolour': return change.stroke_color ? `Colour of ${change.name}: ${change.stroke_color}` : `Default colour for ${change.name}`;
    }
}

const sentence = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1);

/** Offer to ask for the changes, and send them; whether all of them were sent. */
export async function askForChanges(project: string, lock: ClassLock, changes: readonly AskedChange[]): Promise<boolean> {
    const decides = `${sentence(lock.decided_by)} decide.`;
    const ask = await vfConfirm({
        title: changes.length === 1 ? 'Ask for this change?' : 'Ask for these changes?',
        body: `${lock.reason} ${decides} Nothing changes until then.`,
        items: changes.map(words),
        confirm: changes.length === 1 ? 'Ask for this change' : 'Ask for these changes',
    });
    if (!ask) return false;
    let sent = 0;
    try {
        for (const change of changes) {
            await api.projects.askForClasses(project, change);
            sent += 1;
        }
    } catch (error) {
        notifyError(sent ? `Asked for ${sent} of ${changes.length} changes, not for the rest` : 'Could not ask for the change', error);
        return false;
    }
    notify({ tone: 'ok', title: `Request sent to ${lock.decided_by}`, body: 'They decide. The classes stay as they are until then.', stays: true });
    return true;
}

/** Whether `error` says that the class list is locked and the change can be asked for: then that was offered. */
export async function offerToAsk(project: string, error: unknown): Promise<boolean> {
    if (!(error instanceof ApiError) || error.code !== 'classes_locked' || !isRecord(error.context)) return false;
    const { can_ask: canAsk, decided_by: decidedBy, reason, changes } = error.context;
    if (!canAsk || !Array.isArray(changes) || typeof decidedBy !== 'string' || typeof reason !== 'string') return false;
    await askForChanges(project, { reason, can_ask: true, decided_by: decidedBy }, changes as AskedChange[]);
    return true;
}
