/**
 * The assistant's slice of the API: status, LLM endpoints, chat sessions and
 * the MCP setup, on top of the one client in `core/api.ts`.
 */

import { call } from '../core/api.js';
import { segment } from '../core/api/paths.js';
import type { Token } from '../core/types.js';

export interface Provider {
    id: number;
    name: string;
    base_url: string;
    model: string;
    vision: boolean;
    has_key: boolean;
    source: string;
    is_local: boolean;
}

export interface AgentStatus {
    agents_enabled: boolean;
    configured: boolean;
    chat_available: boolean;
    providers: Provider[];
    is_admin: boolean;
    mcp_enabled: boolean;
}

export interface Session {
    id: string;
    project: string | null;
    title: string;
    status: 'idle' | 'running' | 'waiting';
    running?: boolean;
    channel: string;
    prompt_tokens?: number;
    completion_tokens?: number;
    created_at?: string;
}

/** Files attached to a message, as the server describes them (the model sees only this). */
export interface UploadSummary {
    upload_id: string;
    files: number;
    images: number;
    videos: number;
    archives: number;
    annotation_files: number;
    names: string[];
}

/** What an undo restored, or would. */
export interface UndoResult {
    dry_run: boolean;
    restored: number[];
    skipped_human_edited: number[];
    objects_without_track: number;
    tracks_without_values: number[];
}

/** A destructive tool's dry run, as the tools return it. */
export interface Preview {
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

export interface ToolCall {
    id: string;
    name: string;
    arguments: Record<string, unknown>;
}

export interface ToolResult {
    tool_call_id: string;
    name: string;
    text?: string;
    is_error?: boolean;
    /** It changed what is stored, as the server says; not told by a conversation older than 2.0. */
    changes?: boolean;
    /** What the model looked at, as base64 JPEGs. */
    images?: string[];
}

export interface Approval {
    type: 'approval_required';
    tool_call_id: string;
    name: string;
    arguments: Record<string, unknown>;
    preview?: string | null;
    preview_data?: Preview | null;
    /** A rule of the organisation asks, and not VisioFirm by itself. */
    by_rule?: boolean;
}

export type AgentEvent = Approval | { type: 'error'; text: string } | { type: 'stopped' | 'approved' | 'rejected' };

/** A message of a conversation; what it holds follows from who said it. */
export type Message = { seq: number; created_at?: string } & (
    | { role: 'user'; content: { text: string; upload?: UploadSummary } }
    | { role: 'assistant'; content: { text?: string | null; tool_calls?: ToolCall[] | null } }
    | { role: 'tool'; content: ToolResult }
    | { role: 'event'; content: AgentEvent }
);

export interface McpClient {
    id: string;
    name: string;
    kind: string;
    detected: boolean;
    note: string;
    remote_ok: boolean;
    snippet: string | null;
}

export interface McpStatus {
    enabled: boolean;
    installed: boolean;
    version: string | null;
    source: string;
    local: boolean;
    can_install_server: boolean;
    can_configure_clients: boolean;
    server_url: string;
    clients: McpClient[];
    connected: Token[];
}

export const assistant = {
    status: () => call<AgentStatus>('GET', '/agent/status'),

    providers: () => call<Provider[]>('GET', '/agent/providers'),
    addProvider: (body: Record<string, unknown>) => call<Provider>('POST', '/agent/providers', body),
    removeProvider: (id: number) => call<void>('DELETE', `/agent/providers/${id}`),
    testProvider: (id: number) => call<{ ok: boolean; reply: string; tokens: number; reason: string | null }>('POST', `/agent/providers/${id}/test`),

    session: (id: string) => call<Session>('GET', `/agent/sessions/${id}`),
    createSession: (body: Record<string, unknown>) => call<Session>('POST', '/agent/sessions', body),
    messages: (id: string, after = 0, wait = 0) =>
        call<{ messages: Message[]; session: Session }>('GET', `/agent/sessions/${id}/messages`, undefined, { after, wait }),
    send: (id: string, text: string, providerId?: number, uploadId?: string) =>
        call<unknown>('POST', `/agent/sessions/${id}/messages`, { text, provider_id: providerId, upload_id: uploadId }),
    decide: (id: string, toolCallId: string, approve: boolean, providerId?: number) =>
        call<unknown>('POST', `/agent/sessions/${id}/approvals`, { tool_call_id: toolCallId, approve, provider_id: providerId }),
    stop: (id: string) => call<unknown>('POST', `/agent/sessions/${id}/stop`),
    undo: (project: string, sessionId: string, dryRun: boolean) =>
        call<UndoResult>('POST', `/projects/${segment(project)}/agent-sessions/${sessionId}/undo`, { dry_run: dryRun }),

    mcp: () => call<McpStatus>('GET', '/agent/mcp'),
    setMcp: (enabled: boolean) => call<{ enabled: boolean }>('PUT', '/agent/mcp', { enabled }),
    installMcpServer: () => call<{ installed: boolean; version: string }>('POST', '/agent/mcp/server'),
    connectClients: (clients: string[], project?: string) =>
        call<Array<{ client: string; ok: boolean; message: string; note?: string }>>('POST', '/agent/mcp/clients', { clients, project: project || null }),
    disconnectClient: (id: string) => call<{ message: string; revoked_tokens: number }>('DELETE', `/agent/mcp/clients/${id}`),
    snippets: (body: Record<string, unknown>) =>
        call<{ token: string; clients: McpClient[]; install: string }>('POST', '/agent/mcp/snippets', body),
};
