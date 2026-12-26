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
 */
import { byId, h } from '../core/dom.js';
import { droppedFiles } from '../ui/fileDrop.js';
import { enhanceSelect } from '../ui/select.js';
import { assistant, type AgentStatus, type Provider } from './api.js';
import { ACCEPT, attach } from './attachments.js';
import { chat, pickProvider, remembered, setChatOpen, startChat } from './chat.js';
import { newSession, resumeSession, stop, submit, undo } from './conversation.js';
import { iconButton, note, view } from './view.js';

async function boot(): Promise<void> {
    const root = byId('vf-assistant');
    if (!root) return;
    let status: AgentStatus;
    try {
        status = await assistant.status();
    } catch {
        return; // signed out, or an old server: no panel
    }
    if (!status.chat_available) return; // openable only once configured in Settings
    const saved = remembered();
    startChat(status.providers.find(p => p.id === saved.provider) ?? status.providers[0], root.dataset.project ?? '', saved.session ?? null);
    root.hidden = false;
    build(root, status.providers, root.dataset.title ?? '');
    // Never open over the settings page's own controls, but remember the
    // choice for the pages where the panel belongs.
    if (location.pathname.startsWith('/settings/')) setChatOpen(false, { kept: false });
    else setOpen(root, saved.open);
    if (saved.session) await resumeSession(saved.session);
}

function setOpen(root: HTMLElement, open: boolean): void {
    setChatOpen(open);
    root.classList.toggle('open', open);
    if (!open) return;
    view.input.focus();
    view.log.scrollTop = view.log.scrollHeight; // rendered while hidden: jump to the latest
}

function modelPicker(providers: Provider[]): HTMLSelectElement {
    const select = h('select', { class: 'vf-assistant-provider vf-select', 'data-size': 'sm', 'aria-label': 'Model' },
        ...providers.map((p) => h('option', { value: String(p.id), selected: p.id === chat.provider?.id },
            `${p.name} · ${p.model}${p.source === 'org' ? ' (workspace)' : ''}`)));
    select.addEventListener('change', () => {
        const picked = providers.find((p) => p.id === Number(select.value));
        if (picked) pickProvider(picked);
    });
    return select;
}

/** The field a button opens to pick files; what is picked is attached. */
function filePicker(props: Record<string, string | boolean>): HTMLInputElement {
    const picker = h('input', { type: 'file', hidden: true, ...props });
    picker.addEventListener('change', () => {
        void attach(Array.from(picker.files ?? []));
        picker.value = '';
    });
    return picker;
}

function acceptDrops(panel: HTMLElement): void {
    panel.addEventListener('dragover', (event) => {
        event.preventDefault();
        panel.classList.add('is-dropping');
    });
    panel.addEventListener('dragleave', ({ relatedTarget }) => {
        if (!(relatedTarget instanceof Node && panel.contains(relatedTarget))) panel.classList.remove('is-dropping');
    });
    panel.addEventListener('drop', (event) => {
        event.preventDefault();
        panel.classList.remove('is-dropping');
        if (event.dataTransfer) void droppedFiles(event.dataTransfer).then(attach);
    });
}

/** `project`: what the page's project is called; empty on the pages of none. */
function build(root: HTMLElement, providers: Provider[], project: string): void {
    const provider = modelPicker(providers);
    const files = filePicker({ multiple: true, accept: ACCEPT, 'data-files': true });
    const folder = filePicker({ webkitdirectory: true, 'data-folder': true });
    view.input.placeholder = project
        ? `Ask about ${project}: "annotate the cars on images that have none and flag anything unsure"`
        : 'Ask the assistant (open a project to scope it)';
    view.input.addEventListener('keydown', (event) => {
        if (event.key !== 'Enter' || event.shiftKey) return;
        event.preventDefault();
        void submit();
    });
    view.send.addEventListener('click', () => void submit());
    view.stop.addEventListener('click', () => void stop());
    const panel = h('section', { class: 'vf-assistant-panel', 'aria-label': 'Assistant' },
        h('header', { class: 'vf-assistant-head' },
            h('strong', {}, 'Assistant'),
            project ? h('span', { class: 'vf-assistant-scope' }, project) : null,
            h('span', { class: 'vf-assistant-spacer' }),
            iconButton('New conversation', 'fa-plus', newSession),
            iconButton('Undo everything this conversation changed', 'fa-rotate-left', () => void undo()),
            h('a', { class: 'vf-icon-btn', href: '/settings/assistant', 'data-tip': 'Settings', 'aria-label': 'Assistant settings' },
                h('i', { class: 'fa-solid fa-gear', 'aria-hidden': 'true' })),
            iconButton('Close', 'fa-xmark', () => setOpen(root, false))),
        h('div', { class: 'vf-assistant-sub' }, provider, view.tokens),
        view.log,
        h('footer', { class: 'vf-assistant-foot' },
            view.attachment,
            view.input,
            h('div', { class: 'vf-assistant-actions' },
                iconButton('Attach files or a zip', 'fa-paperclip', () => files.click()),
                iconButton('Attach a folder', 'fa-folder-open', () => folder.click()),
                files, folder,
                h('span', { class: 'vf-assistant-spacer' }), view.status, view.stop, view.send)));
    acceptDrops(panel);
    root.append(h('button', {
        class: 'vf-assistant-launcher', type: 'button', 'data-tip': 'Assistant', 'aria-label': 'Open the assistant',
        onclick: () => setOpen(root, !chat.open),
    }, h('i', { class: 'vf-crow', 'aria-hidden': 'true' })), panel);
    enhanceSelect(provider);
    note(project ? 'Work lands as suggestions for you to review. Anything that deletes data asks you first.'
        : 'Open a project to work on it, or name the project in your message.');
}

void boot();
