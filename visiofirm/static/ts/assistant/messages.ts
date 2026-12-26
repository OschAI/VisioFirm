/** The messages of a conversation, drawn: tool calls as they run, with the images the model looked at. */
import { byId, h, plural } from '../core/dom.js';
import type { Message, ToolCall, ToolResult, UploadSummary } from './api.js';
import { approvalAnswered, askApproval } from './approvals.js';
import { messageShown } from './chat.js';
import { note, view } from './view.js';

const TOOL_TEXT = 1500;
export const annotationsChanged = (tool: string): boolean =>
    window.dispatchEvent(new CustomEvent('vf:annotations-changed', { detail: { tool } }));

function describeUpload(upload: UploadSummary): HTMLElement {
    const kinds = ([['images', 'image'], ['videos', 'video'], ['archives', 'archive'], ['annotation_files', 'annotation file']] as const)
        .filter(([key]) => upload[key] > 0)
        .map(([key, noun]) => plural(upload[key], noun));
    return h('span', { class: 'vf-msg-attachment', 'data-tip': upload.names.join(', ') },
        h('i', { class: 'fa-solid fa-paperclip' }), ` ${kinds.join(', ') || plural(upload.files, 'file')}`);
}

function summarise(args: Record<string, unknown>): string {
    const parts = Object.entries(args)
        .filter(([k]) => k !== 'project')
        .map(([k, v]) => `${k}=${typeof v === 'object' ? (Array.isArray(v) ? `[${v.length}]` : '{…}') : String(v)}`);
    const text = parts.join(' ');
    return text ? ` (${text.length > 60 ? text.slice(0, 57) + '…' : text})` : '';
}

const callId = (id: string): string => `vf-call-${id}`;

const toolCall = ({ id, name, arguments: args }: ToolCall): HTMLElement =>
    h('details', { class: 'vf-tool', id: callId(id), 'data-call': id },
        h('summary', {}, h('i', { class: 'fa-solid fa-wrench' }), ` ${name}`, h('span', { class: 'vf-tool-args' }, summarise(args ?? {}))),
        h('pre', {}, JSON.stringify(args, null, 2)));

function toolResult({ tool_call_id: id, name, text, is_error: failed, changes, images = [] }: ToolResult): void {
    const pictures = (look: string) => (images.length ? h('div', { class: `vf-tool-images${look}` }, ...images.map((data) => {
        const img = h('img', { src: `data:image/jpeg;base64,${data}`, alt: `${name} result`, loading: 'lazy' });
        if (!look) img.addEventListener('click', () => window.open(img.src, '_blank', 'noopener'));
        return img;
    })) : null);
    const block = h('div', {}, h('div', { class: `vf-tool-result${failed ? ' error' : ''}` }, (text ?? '').slice(0, TOOL_TEXT)), pictures(''));
    const host = byId(callId(id));
    if (host) {
        host.append(block);
        host.classList.toggle('error', Boolean(failed));
        const beside = pictures(' inline');
        if (beside) host.after(beside);
    } else view.log.append(block);
    // The page shows what is stored now.
    if (changes) annotationsChanged(name);
}

/** Add a message to the log; `decide` answers one that asks for an approval. */
export function showMessage(message: Message, decide: (toolCallId: string, approve: boolean) => Promise<boolean>): void {
    messageShown(message.seq);
    const { log } = view;
    if (message.role === 'user') {
        const { text, upload } = message.content;
        log.append(h('div', { class: 'vf-msg vf-msg-user' }, text, upload ? describeUpload(upload) : null));
    } else if (message.role === 'assistant') {
        const { text, tool_calls: calls } = message.content;
        if (text) log.append(h('div', { class: 'vf-msg vf-msg-assistant' }, text));
        log.append(...(calls ?? []).map(toolCall));
    } else if (message.role === 'tool') toolResult(message.content);
    else {
        const event = message.content;
        if (event.type === 'approval_required') log.append(askApproval(event, (approve) => decide(event.tool_call_id, approve)));
        else if (event.type === 'error') note(event.text, 'error');
        else if (event.type === 'stopped') note('Stopped.');
        else approvalAnswered(event.type);
    }
    log.scrollTop = log.scrollHeight;
}
