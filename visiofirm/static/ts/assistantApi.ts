/**
 * The assistant's slice of the API: status, LLM endpoints, chat sessions and
 * the MCP setup, on top of the one client in `api.ts`.
 */

import { request, type RequestOptions } from './api.js';

/** A JSON request to the API; failures raise the server's own message. */
export function call<T>(method: string, path: string, body?: unknown, query?: RequestOptions['query']): Promise<T> {
    return request<T>(method, path, { json: body, query });
}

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

export interface Message {
    seq: number;
    role: 'user' | 'assistant' | 'tool' | 'event';
    content: Record<string, any>;
    created_at?: string;
}

export interface McpClient {
    id: string;
    name: string;
    kind: string;
    detected: boolean;
    note: string;
    remote_ok: boolean;
    snippet: string | null;
}

export interface Token {
    id: number;
    kind: string;
    name: string;
    scopes: string[];
    projects: string[] | null;
    client_id: string | null;
    expires_at: string | null;
    created_at: string;
    last_used_at: string | null;
    revoked: boolean;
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
    testProvider: (id: number) => call<{ ok: boolean; reply: string; tokens: number }>('POST', `/agent/providers/${id}/test`),
    models: (id: number) => call<string[]>('GET', `/agent/providers/${id}/models`),

    sessions: () => call<Session[]>('GET', '/agent/sessions'),
    session: (id: string) => call<Session>('GET', `/agent/sessions/${id}`),
    createSession: (body: Record<string, unknown>) => call<Session>('POST', '/agent/sessions', body),
    deleteSession: (id: string) => call<void>('DELETE', `/agent/sessions/${id}`),
    messages: (id: string, after = 0, wait = 0) =>
        call<{ messages: Message[]; session: Session }>('GET', `/agent/sessions/${id}/messages`, undefined, { after, wait }),
    send: (id: string, text: string, providerId?: number, uploadId?: string) =>
        call<unknown>('POST', `/agent/sessions/${id}/messages`, { text, provider_id: providerId, upload_id: uploadId }),
    decide: (id: string, toolCallId: string, approve: boolean, providerId?: number) =>
        call<unknown>('POST', `/agent/sessions/${id}/approvals`, { tool_call_id: toolCallId, approve, provider_id: providerId }),
    stop: (id: string) => call<unknown>('POST', `/agent/sessions/${id}/stop`),
    undo: (project: string, sessionId: string, dryRun: boolean) =>
        call<{ dry_run: boolean; restored: number[]; skipped_human_edited: number[] }>('POST', `/projects/${encodeURIComponent(project)}/agent-sessions/${sessionId}/undo`, { dry_run: dryRun }),
    usage: () => call<{ total: { prompt_tokens: number; completion_tokens: number; calls: number } }>('GET', '/agent/usage'),

    mcp: () => call<McpStatus>('GET', '/agent/mcp'),
    setMcp: (enabled: boolean) => call<{ enabled: boolean }>('PUT', '/agent/mcp', { enabled }),
    installMcpServer: () => call<{ installed: boolean; version: string }>('POST', '/agent/mcp/server'),
    connectClients: (clients: string[], project?: string) =>
        call<Array<{ client: string; ok: boolean; message: string; note?: string }>>('POST', '/agent/mcp/clients', { clients, project: project || null }),
    disconnectClient: (id: string) => call<{ message: string; revoked_tokens: number }>('DELETE', `/agent/mcp/clients/${id}`),
    snippets: (body: Record<string, unknown>) =>
        call<{ token: string; clients: McpClient[]; install: string }>('POST', '/agent/mcp/snippets', body),

    setAgents: (enabled: boolean) => call<{ agents_enabled: boolean }>('PUT', '/admin/settings/agents', { enabled }),
};
