/** What is said in the panel, and the answers as they come. */
import { api, ApiError } from '../core/api.js';
import { errorText, flashRetry, h, plural } from '../core/dom.js';
import type { IsLatest } from '../core/latest.js';
import { placesOf } from '../core/tracks.js';
import { offerToAsk } from '../ui/askForChange.js';
import { vfConfirm } from '../ui/dialog.js';
import { notifyError } from '../ui/tray.js';
import { assistant, type Session, type UndoResult } from './api.js';
import { isUploading, returnAttachment, takeAttachment } from './attachments.js';
import { chat, conversations, enterSession, isRunning, sessionChanged, sessionMade } from './chat.js';
import { annotationsChanged, showMessage } from './messages.js';
import { note, view } from './view.js';

/** The conversation a request is for is still the one in the panel: else what failed is told in a note of the page. */
function told(isLatest: IsLatest, error: unknown): void {
    if (isLatest()) note(errorText(error), 'error');
    else notifyError('The assistant could not do that in the conversation you left', error);
}

let sending = false;
function showSession(): void {
    const { session } = chat;
    const running = isRunning();
    view.stop.hidden = !running;
    view.send.disabled = sending || running || session?.status === 'waiting';
    view.status.textContent = running ? 'Working…' : session?.status === 'waiting' ? 'Waiting for your approval' : '';
    const used = (session?.prompt_tokens ?? 0) + (session?.completion_tokens ?? 0);
    view.tokens.textContent = used ? `${used.toLocaleString()} tokens` : '';
}
function updateSession(change: Partial<Session>): void {
    sessionChanged(change);
    showSession();
}

export function newSession(): void {
    enterSession(null);
    view.log.replaceChildren();
    note('New conversation.');
    showSession();
}

/** Open the conversation of the page before, if it is of this project and is still there. */
export async function resumeSession(id: string): Promise<void> {
    const isLatest = conversations.watch();
    try {
        const session = await assistant.session(id);
        if (chat.project && session.project !== chat.project) return;
        const { messages } = await assistant.messages(id, 0, 0);
        // Something was said meanwhile, or is being sent: that is a conversation of its own.
        if (!isLatest() || sending || chat.session) return;
        enterSession(session);
        view.log.replaceChildren();
        for (const message of messages) showMessage(message, decide);
        showSession();
        if (session.status === 'running') void poll();
    } catch (error) {
        // Deleted: a new one starts with what is said next.
        if (!isLatest() || sending || chat.session || (error instanceof ApiError && error.status === 404)) return;
        const problem = h('div', {});
        view.log.append(problem);
        flashRetry(problem, 'Could not read your conversation', error, () => {
            problem.remove();
            void resumeSession(id);
        });
    }
}

async function ensureSession(firstMessage: string, isLatest: IsLatest): Promise<Session> {
    if (chat.session) return chat.session;
    const session = await assistant.createSession({
        project: chat.project || null, provider_id: chat.provider?.id, title: firstMessage.slice(0, 80),
    });
    // Another was opened meanwhile: this one is in the list, and gets its message.
    if (isLatest()) sessionMade(session);
    return session;
}

export async function submit(): Promise<void> {
    const text = view.input.value.trim();
    if (!text || sending || isUploading() || chat.session?.status === 'running') return;
    view.input.value = '';
    sending = true;
    showSession();
    const isLatest = conversations.watch();
    const files = takeAttachment();
    try {
        const session = await ensureSession(text, isLatest);
        await assistant.send(session.id, text, chat.provider?.id, files?.uploadId ?? undefined);
        if (isLatest()) {
            updateSession({ status: 'running' });
            void poll();
        }
    } catch (error) {
        view.input.value ||= text;  // to send again, unless something new was typed meanwhile
        returnAttachment(files);
        told(isLatest, error);
    } finally {
        sending = false;
        showSession();
    }
}

export async function stop(): Promise<void> {
    if (!chat.session) return;
    await assistant.stop(chat.session.id).catch((): undefined => undefined);
    void poll(); // a poll that failed, as when the server restarted, has left "Working…" on screen
}

let polling = false;
async function poll(): Promise<void> {
    const { session } = chat;
    if (polling || !session) return;
    polling = true;
    const isLatest = conversations.watch();
    try {
        while (isLatest()) {
            const found = await assistant.messages(session.id, chat.lastSeq, 25);
            if (!isLatest()) break;
            for (const message of found.messages) showMessage(message, decide);
            updateSession(found.session);
            if (!isRunning()) break;
        }
    } catch (error) {
        if (isLatest()) note(errorText(error), 'error');
    } finally {
        polling = false;
    }
    if (!isLatest() && isRunning()) void poll();
}

/** Answer an action that waits for approval; false when that failed. */
async function decide(toolCallId: string, approve: boolean): Promise<boolean> {
    if (!chat.session) return false;
    const isLatest = conversations.watch();
    try {
        await assistant.decide(chat.session.id, toolCallId, approve, chat.provider?.id);
        if (isLatest()) {
            updateSession({ status: 'running' });
            void poll();
        }
        return true;
    } catch (error) {
        told(isLatest, error);
        return false;
    }
}

/** What these tracks are called in the video editor, each with its video; the number the server has, for one that cannot be found. */
async function trackNames(project: string, ids: readonly number[]): Promise<string[]> {
    const names = new Map<number, string>();
    try {
        for (const { id: video, name } of await api.videos.list(project)) {
            const tracks = await api.videos.tracks(project, video);
            const places = placesOf(tracks);
            for (const { id, label } of tracks) names.set(id, `${label} #${places.get(id)} in ${name}`);
            if (ids.every((id) => names.has(id))) break;
        }
    } catch (error) {
        console.error('Could not read what the tracks are called:', error);
    }
    return ids.map((id) => names.get(id) ?? `track ${id}`);
}

/** What an undo could not bring back of a video's tracks. */
async function aboutTracks(project: string, { tracks_without_values: bare, objects_without_track: loose }: UndoResult): Promise<string[]> {
    const said = [];
    if (bare.length) said.push(`${plural(bare.length, 'track')} came back without the values set on ${bare.length === 1 ? 'it' : 'them'}: ${(await trackNames(project, bare)).join(', ')}.`);
    if (loose) said.push(`${plural(loose, 'object')} came back without a track: theirs has another class by now.`);
    return said;
}

/** Take back everything the conversation changed, after a dry run that says how much that is. */
export async function undo(): Promise<void> {
    const { session } = chat;
    if (!session?.project) {
        note('Nothing to undo in this conversation yet.');
        return;
    }
    const isLatest = conversations.watch();
    try {
        const preview = await assistant.undo(session.project, session.id, true);
        const count = preview.restored.length;
        const kept = preview.skipped_human_edited.length;
        if (!isLatest()) return;
        if (!count) {
            note(kept ? `Nothing to undo: a person has edited all ${kept} image(s) since.` : 'This conversation has not changed anything.');
            return;
        }
        const sure = await vfConfirm({
            title: `Restore ${plural(count, 'image')} to how they were before this conversation?`,
            body: kept ? `${plural(kept, 'image')} a person edited since are kept.` : undefined,
            confirm: 'Restore',
        });
        if (!sure) return;
        const done = await assistant.undo(session.project, session.id, false);
        annotationsChanged('undo');
        const tracks = await aboutTracks(session.project, done);
        if (isLatest()) note([`Restored ${done.restored.length} image(s).`, ...tracks].join(' '));
    } catch (error) {
        if (await offerToAsk(session.project, error)) return;
        told(isLatest, error);
    }
}
