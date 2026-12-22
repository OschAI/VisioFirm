/**
 * The assistant panel: a chat with an LLM that labels through VisioFirm's tools.
 *
 * It exists only when it can work. The launcher is added once
 * `/agent/status` says agents are on and an endpoint is configured (in
 * Settings > Assistant, or by the organisation); otherwise this module does
 * nothing at all. On an annotation page the chat is scoped to that project.
 *
 * Tool calls are shown as they run, images the model looked at as thumbnails,
 * and destructive actions wait for Approve / Reject with the dry run's
 * preview. Everything the agent writes is a prediction, by this session, so
 * "Undo session" reverts it in one go.
 *
 * Files dropped on the panel, or picked (files, a zip or a folder), go up
 * through the same chunked upload as the import dialog; the next message
 * carries the upload's id, so the model can create or extend a project from
 * it without ever receiving the files.
 */

const ACCEPT = '.jpg,.jpeg,.png,.webp,.avif,.mp4,.mov,.avi,.mkv,.zip,.tar,.json,.txt,.yaml,.yml';

interface Attachment {
    uploadId: string | null;
    files: number;
    busy: boolean;
}

import { api } from './api.js';
import {
    assistant, type AgentStatus, type Message, type Provider, type Session, type UploadSummary,
} from './assistantApi.js';
import { uploadFiles } from './chunkedUpload.js';
import { errorText, h, plural } from './dom.js';
import { vfConfirm } from './ui/dialog.js';
import { droppedFiles } from './ui/filedrop.js';
import { enhanceSelect } from './ui/select.js';

const STORAGE_KEY = 'vf-assistant';

interface State {
    status: AgentStatus;
    provider: Provider;
    project: string;
    session: Session | null;
    lastSeq: number;
    polling: boolean;
    open: boolean;
}

let state: State;
let root: HTMLElement;
let log: HTMLElement;
let input: HTMLTextAreaElement;
let sendButton: HTMLButtonElement;
let stopButton: HTMLButtonElement;
let statusLine: HTMLElement;
let tokenLine: HTMLElement;
let attachLine: HTMLElement;
let attachment: Attachment | null = null;

function remembered(): { session?: string; provider?: number; open?: boolean } {
    try {
        return JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
    } catch {
        return {};
    }
}

function remember(): void {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({
        session: state.session?.id, provider: state.provider.id, open: state.open,
    }));
}

async function boot(): Promise<void> {
    const mount = document.getElementById('vf-assistant');
    if (!mount) return;
    let status: AgentStatus;
    try {
        status = await assistant.status();
    } catch {
        return; // signed out, or an old server: no panel
    }
    if (!status.chat_available) return; // openable only once configured in Settings
    const saved = remembered();
    const provider = status.providers.find(p => p.id === saved.provider) ?? status.providers[0];
    state = {
        status, provider, project: mount.dataset.project || '', session: null, lastSeq: 0, polling: false,
        open: !!saved.open,
    };
    root = mount;
    root.hidden = false;
    build();
    if (saved.session) {
        try {
            const session = await assistant.session(saved.session);
            if (!state.project || session.project === state.project) await openSession(session);
        } catch {
            /* gone: start fresh when the user writes */
        }
    }
    if (location.pathname.startsWith('/settings/')) {
        // Never open over the settings page's own controls, but remember the
        // choice for the pages where the panel belongs.
        state.open = false;
        root.classList.remove('open');
    } else {
        setOpen(state.open);
    }
}

/** A round button with an icon, named by its tooltip. */
function iconButton(label: string, icon: string, onclick: () => void): HTMLButtonElement {
    return h('button', { class: 'vf-icon-btn', type: 'button', 'data-tip': label, 'aria-label': label, onclick },
        h('i', { class: `fa-solid ${icon}`, 'aria-hidden': 'true' }));
}

function build(): void {
    const launcher = h('button', {
        class: 'vf-assistant-launcher', type: 'button', 'data-tip': 'Assistant', 'aria-label': 'Open the assistant',
        onclick: () => setOpen(!state.open),
    }, h('i', { class: 'vf-crow', 'aria-hidden': 'true' }));

    const providerSelect = h('select', { class: 'vf-assistant-provider vf-select', 'data-size': 'sm', 'aria-label': 'Model' },
        ...state.status.providers.map(p => h('option', { value: String(p.id), ...(p.id === state.provider.id ? { selected: true } : {}) },
            `${p.name} · ${p.model}${p.source === 'org' ? ' (workspace)' : ''}`)));
    providerSelect.addEventListener('change', () => {
        state.provider = state.status.providers.find(p => p.id === Number(providerSelect.value)) ?? state.provider;
        remember();
    });

    log = h('div', { class: 'vf-assistant-log', role: 'log', 'aria-live': 'polite' });
    input = h('textarea', {
        class: 'vf-assistant-input', rows: '2', placeholder: state.project
            ? `Ask about ${state.project}: "label the cars on unlabelled images and flag anything unsure"`
            : 'Ask the assistant (open a project to scope it)',
    });
    input.addEventListener('keydown', e => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            void submit();
        }
    });
    sendButton = h('button', { class: 'vf-btn vf-btn--primary', type: 'button', onclick: () => void submit() }, 'Send');
    stopButton = h('button', { class: 'vf-btn', type: 'button', hidden: true, onclick: () => void stop() }, 'Stop');
    statusLine = h('span', { class: 'vf-assistant-status' });
    tokenLine = h('span', { class: 'vf-assistant-tokens' });
    attachLine = h('div', { class: 'vf-assistant-attachment', hidden: true });
    const filesInput = h('input', { type: 'file', multiple: true, accept: ACCEPT, hidden: true, 'data-files': true });
    const folderInput = h('input', { type: 'file', webkitdirectory: true, hidden: true, 'data-folder': true });
    for (const picker of [filesInput, folderInput]) {
        picker.addEventListener('change', () => {
            void attach(Array.from(picker.files ?? []));
            picker.value = '';
        });
    }

    const panel = h('section', { class: 'vf-assistant-panel', 'aria-label': 'Assistant' },
        h('header', { class: 'vf-assistant-head' },
            h('strong', {}, 'Assistant'),
            state.project ? h('span', { class: 'vf-assistant-scope' }, state.project) : null,
            h('span', { class: 'vf-assistant-spacer' }),
            iconButton('New conversation', 'fa-plus', () => newSession()),
            iconButton('Undo everything this conversation changed', 'fa-rotate-left', () => void undo()),
            h('a', { class: 'vf-icon-btn', href: '/settings/assistant', 'data-tip': 'Settings', 'aria-label': 'Assistant settings' },
                h('i', { class: 'fa-solid fa-gear', 'aria-hidden': 'true' })),
            iconButton('Close', 'fa-xmark', () => setOpen(false)),
        ),
        h('div', { class: 'vf-assistant-sub' }, providerSelect, tokenLine),
        log,
        h('footer', { class: 'vf-assistant-foot' },
            attachLine,
            input,
            h('div', { class: 'vf-assistant-actions' },
                iconButton('Attach files or a zip', 'fa-paperclip', () => filesInput.click()),
                iconButton('Attach a folder', 'fa-folder-open', () => folderInput.click()),
                filesInput, folderInput,
                h('span', { class: 'vf-assistant-spacer' }), statusLine, stopButton, sendButton),
        ),
    );
    panel.addEventListener('dragover', (event) => {
        event.preventDefault();
        panel.classList.add('is-dropping');
    });
    panel.addEventListener('dragleave', (event) => {
        if (!panel.contains(event.relatedTarget as Node | null)) panel.classList.remove('is-dropping');
    });
    panel.addEventListener('drop', (event) => {
        event.preventDefault();
        panel.classList.remove('is-dropping');
        if (event.dataTransfer) void droppedFiles(event.dataTransfer).then(attach);
    });
    root.append(launcher, panel);
    enhanceSelect(providerSelect);
    if (!state.project) note('Open a project to work on it, or name the project in your message.');
    else note(`Work lands as predictions for you to review. Anything that deletes data asks you first.`);
}

function setOpen(open: boolean): void {
    state.open = open;
    root.classList.toggle('open', open);
    if (open) {
        input.focus();
        log.scrollTop = log.scrollHeight; // rendered while hidden: jump to the latest
    }
    remember();
}

function note(text: string, kind = 'note'): void {
    log.append(h('div', { class: `vf-msg vf-msg-${kind}` }, text));
}

function newSession(): void {
    state.session = null;
    state.lastSeq = 0;
    log.replaceChildren();
    note('New conversation.');
    tokenLine.textContent = '';
    remember();
}

async function ensureSession(firstMessage: string): Promise<Session> {
    if (state.session) return state.session;
    const session = await assistant.createSession({
        project: state.project || null, provider_id: state.provider.id, title: firstMessage.slice(0, 80),
    });
    state.session = session;
    state.lastSeq = 0;
    remember();
    return session;
}

async function openSession(session: Session): Promise<void> {
    state.session = session;
    log.replaceChildren();
    const { messages } = await assistant.messages(session.id, 0, 0);
    messages.forEach(render);
    updateSession(session);
    if (session.status === 'running') void poll();
}

/** Send files up now; the next message carries them. More files join the same upload. */
async function attach(files: File[]): Promise<void> {
    if (!files.length || attachment?.busy) return;
    const current: Attachment = attachment ?? { uploadId: null, files: 0, busy: false };
    attachment = { ...current, busy: true };
    showAttachment('Uploading…');
    try {
        const outcome = await uploadFiles(files, {
            uploadId: current.uploadId,
            signal: new AbortController().signal,
            onProgress: (p) => showAttachment(`Uploading ${p.filesDone} of ${plural(p.filesTotal, 'file')}…`),
        });
        attachment = { uploadId: outcome.uploadId, files: current.files + outcome.stored, busy: false };
        const skipped = outcome.rejected.length + outcome.failed.length;
        if (skipped) note(`${plural(skipped, 'file')} could not be attached.`, 'error');
    } catch (error) {
        attachment = { ...current, busy: false };
        note(errorText(error), 'error');
    }
    showAttachment();
    input.focus();
}

function showAttachment(progress?: string): void {
    const files = attachment?.files ?? 0;
    attachLine.hidden = !attachment || (!files && !progress);
    attachLine.replaceChildren(
        h('i', { class: 'fa-solid fa-paperclip' }),
        progress ?? `${plural(files, 'file')} attached`,
        progress ? null : iconButton('Remove the files', 'fa-xmark', () => void detach()),
    );
}

async function detach(): Promise<void> {
    const uploadId = attachment?.uploadId;
    attachment = null;
    showAttachment();
    if (uploadId) await api.uploads.discard(uploadId).catch((): undefined => undefined);
}

async function submit(): Promise<void> {
    const text = input.value.trim();
    if (!text || attachment?.busy || (state.session && state.session.status === 'running')) return;
    input.value = '';
    try {
        const session = await ensureSession(text);
        await assistant.send(session.id, text, state.provider.id, attachment?.uploadId ?? undefined);
        attachment = null;  // the message owns the upload now
        showAttachment();
        updateSession({ ...session, status: 'running' });
        void poll();
    } catch (error) {
        input.value ||= text;  // to send again, unless something new was typed meanwhile
        note(errorText(error), 'error');
    }
}

async function stop(): Promise<void> {
    if (!state.session) return;
    await assistant.stop(state.session.id).catch((): undefined => undefined);
    void poll(); // a poll that failed, as when the server restarted, has left "Working…" on screen
}

async function poll(): Promise<void> {
    if (state.polling || !state.session) return;
    state.polling = true;
    const sessionId = state.session.id;
    try {
        while (state.session && state.session.id === sessionId) {
            const { messages, session } = await assistant.messages(sessionId, state.lastSeq, 25);
            messages.forEach(render);
            updateSession(session);
            if (session.status !== 'running' && !session.running) break;
        }
    } catch (error) {
        note(errorText(error), 'error');
    } finally {
        state.polling = false;
    }
}

function updateSession(session: Session): void {
    state.session = { ...state.session, ...session };
    const running = session.status === 'running' || !!session.running;
    stopButton.hidden = !running;
    sendButton.disabled = running || session.status === 'waiting';
    statusLine.textContent = running ? 'Working…' : session.status === 'waiting' ? 'Waiting for your approval' : '';
    const used = (session.prompt_tokens ?? 0) + (session.completion_tokens ?? 0);
    tokenLine.textContent = used ? `${used.toLocaleString()} tokens` : '';
}

function render(message: Message): void {
    state.lastSeq = Math.max(state.lastSeq, message.seq);
    const c = message.content;
    if (message.role === 'user') {
        const upload = c.upload as UploadSummary | undefined;
        log.append(h('div', { class: 'vf-msg vf-msg-user' }, c.text, upload ? describeUpload(upload) : null));
    } else if (message.role === 'assistant') {
        if (c.text) log.append(h('div', { class: 'vf-msg vf-msg-assistant' }, c.text));
        for (const callItem of c.tool_calls ?? []) {
            log.append(h('details', { class: 'vf-tool', 'data-call': callItem.id },
                h('summary', {}, h('i', { class: 'fa-solid fa-wrench' }), ` ${callItem.name}`,
                    h('span', { class: 'vf-tool-args' }, summarise(callItem.arguments))),
                h('pre', {}, JSON.stringify(callItem.arguments, null, 2))));
        }
    } else if (message.role === 'tool') {
        const host = log.querySelector<HTMLElement>(`details[data-call="${CSS.escape(c.tool_call_id)}"]`);
        const result = h('div', { class: `vf-tool-result${c.is_error ? ' error' : ''}` }, (c.text || '').slice(0, 1500));
        const images = (c.images || []).map((b64: string) => {
            const img = h('img', { src: `data:image/jpeg;base64,${b64}`, alt: `${c.name} result`, loading: 'lazy' });
            img.addEventListener('click', () => window.open(img.src, '_blank'));
            return img;
        });
        const block = h('div', {}, result, images.length ? h('div', { class: 'vf-tool-images' }, ...images) : null);
        if (host) {
            host.append(block);
            host.classList.toggle('error', !!c.is_error);
            if (images.length) host.after(h('div', { class: 'vf-tool-images inline' }, ...images.map((i: HTMLImageElement) => i.cloneNode() as HTMLImageElement)));
        } else {
            log.append(block);
        }
        // wait_job: a background pre-annotation has finished writing predictions.
        if (!c.is_error && /write_predictions|accept|discard|update_annotation|delete_annotation|segment|detect|wait_job|undo|_class/.test(c.name)) {
            window.dispatchEvent(new CustomEvent('vf:annotations-changed', { detail: { tool: c.name } }));
        }
    } else if (message.role === 'event') {
        renderEvent(c);
    }
    log.scrollTop = log.scrollHeight;
}

function describeUpload(upload: UploadSummary): HTMLElement {
    const kinds = ([['images', 'image'], ['videos', 'video'], ['archives', 'archive'], ['annotation_files', 'annotation file']] as const)
        .filter(([key]) => upload[key] > 0)
        .map(([key, noun]) => plural(upload[key], noun));
    return h('span', { class: 'vf-msg-attachment', 'data-tip': upload.names.join(', ') },
        h('i', { class: 'fa-solid fa-paperclip' }), ` ${kinds.join(', ') || plural(upload.files, 'file')}`);
}

/** A destructive tool's dry run, as the tools return it. */
interface Preview {
    would_delete?: number;
    would_accept?: number;
    would_relabel?: number;
    to?: string;
    would_delete_images?: number;
    project?: string;
    would_remove_class?: string;
    would_delete_tag?: { name: string };
    blocked?: string;
    images?: string[];
    by_class?: Record<string, number>;
    frame?: number;
    would_replace?: { label: string }[];
    with?: { label: string }[];
}

/** The headline of a preview, or null when it is not one of the kinds told in words. */
function headline(d: Preview): string | null {
    const annotations = (n: number) => plural(n, 'annotation');
    if (d.would_delete_images != null) {
        const held = Object.values(d.by_class ?? {}).reduce((sum, n) => sum + n, 0);
        const what = `${plural(d.would_delete_images, 'image')}${held ? ` and their ${annotations(held)}` : ''}`;
        return d.project ? `Would delete the project “${d.project}”: ${what}` : `Would delete ${what}`;
    }
    if (d.would_remove_class != null) {
        return `Would remove the class “${d.would_remove_class}”`
            + (d.would_delete ? ` and delete its ${annotations(d.would_delete)}` : '');
    }
    if (d.frame != null && d.with != null) {
        const labels = d.with.length ? ` (${d.with.map(a => a.label).join(', ')})` : '';
        const replaced = d.would_replace?.length ?? 0;
        return `Would set frame ${d.frame} to ${annotations(d.with.length)}${labels}`
            + (replaced ? `, replacing ${annotations(replaced)}` : '');
    }
    if (d.would_delete_tag != null) return `Would delete the tag “${d.would_delete_tag.name}”`;
    if (d.would_delete != null) return `Would delete ${annotations(d.would_delete)}`;
    if (d.would_accept != null) return `Would accept ${annotations(d.would_accept)}`;
    if (d.would_relabel != null) return `Would relabel ${annotations(d.would_relabel)} as ${d.to}`;
    return null;
}

/**
 * A destructive tool's dry run, in words: what would change, per class, and
 * where. Null when the preview is not one of the counted kinds, so the raw
 * text is shown instead.
 */
function describePreview(d: Preview | null | undefined): HTMLElement | null {
    const title = d ? headline(d) : null;
    if (!d || title === null) return null;
    const images = Array.isArray(d.images) ? d.images : [];
    const classes = Object.entries(d.by_class ?? {});
    const shown = images.slice(0, 4).join(', ') + (images.length > 4 ? `, +${images.length - 4} more` : '');
    return h('div', { class: 'vf-approval-preview' },
        h('div', {}, h('strong', {}, title),
            images.length && d.would_delete_images == null ? ` on ${plural(images.length, 'image')}` : ''),
        classes.length ? h('div', { class: 'vf-approval-classes' },
            ...classes.map(([name, n]) => h('span', { class: 'vf-approval-class' }, `${name} ${n}`))) : null,
        images.length ? h('div', { class: 'vf-approval-images' }, shown) : null,
        d.blocked ? h('div', { class: 'vf-approval-blocked' }, `Refused as asked: ${d.blocked}`) : null);
}

function renderEvent(c: Record<string, any>): void {
    if (c.type === 'approval_required') {
        const described = describePreview(c.preview_data);
        const box = h('div', { class: 'vf-approval' },
            h('div', {}, h('strong', {}, 'Approve '), h('code', {}, c.name), '?'),
            described ?? (c.preview ? h('div', { class: 'vf-approval-preview' }, c.preview) : null),
            h('details', {}, h('summary', {}, 'Arguments'), h('pre', {}, JSON.stringify(c.arguments, null, 2))));
        const decide = async (approve: boolean) => {
            const buttons = box.querySelectorAll('button');
            buttons.forEach(b => { b.disabled = true; });
            try {
                await assistant.decide(state.session.id, c.tool_call_id, approve, state.provider.id);
                box.classList.add(approve ? 'approved' : 'rejected');
                updateSession({ ...state.session, status: 'running' });
                void poll();
            } catch (error) {
                buttons.forEach(b => { b.disabled = false; });
                note(errorText(error), 'error');
            }
        };
        box.append(h('div', { class: 'vf-approval-actions' },
            h('button', { class: 'vf-btn vf-btn--danger-solid', type: 'button', onclick: () => void decide(true) }, 'Approve'),
            h('button', { class: 'vf-btn', type: 'button', onclick: () => void decide(false) }, 'Reject')));
        log.append(box);
    } else if (c.type === 'error') {
        note(c.text, 'error');
    } else if (c.type === 'stopped') {
        note('Stopped.');
    } else if (c.type === 'approved' || c.type === 'rejected') {
        const pending = [...log.querySelectorAll<HTMLElement>('.vf-approval:not(.approved):not(.rejected)')].pop();
        pending?.classList.add(c.type);
        pending?.querySelectorAll('button').forEach(b => { (b as HTMLButtonElement).disabled = true; });
    }
}

function summarise(args: Record<string, unknown>): string {
    const parts = Object.entries(args || {})
        .filter(([k]) => k !== 'project')
        .map(([k, v]) => `${k}=${typeof v === 'object' ? (Array.isArray(v) ? `[${v.length}]` : '{…}') : String(v)}`);
    const text = parts.join(' ');
    return text ? ` (${text.length > 60 ? text.slice(0, 57) + '…' : text})` : '';
}

async function undo(): Promise<void> {
    const session = state.session;
    if (!session?.project) {
        note('Nothing to undo in this conversation yet.');
        return;
    }
    try {
        const preview = await assistant.undo(session.project, session.id, true);
        const count = preview.restored.length;
        const kept = preview.skipped_human_edited.length;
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
        note(`Restored ${done.restored.length} image(s).`);
        window.dispatchEvent(new CustomEvent('vf:annotations-changed', { detail: { tool: 'undo' } }));
    } catch (error) {
        note(errorText(error), 'error');
    }
}

void boot();
