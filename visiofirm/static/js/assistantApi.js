/**
 * The assistant's slice of the API: status, LLM endpoints, chat sessions and
 * the MCP setup, on top of the one client in `api.ts`.
 */
import { request } from './api.js';
/** A JSON request to the API; failures raise the server's own message. */
export function call(method, path, body, query) {
    return request(method, path, { json: body, query });
}
export const assistant = {
    status: () => call('GET', '/agent/status'),
    providers: () => call('GET', '/agent/providers'),
    addProvider: (body) => call('POST', '/agent/providers', body),
    removeProvider: (id) => call('DELETE', `/agent/providers/${id}`),
    testProvider: (id) => call('POST', `/agent/providers/${id}/test`),
    models: (id) => call('GET', `/agent/providers/${id}/models`),
    sessions: () => call('GET', '/agent/sessions'),
    session: (id) => call('GET', `/agent/sessions/${id}`),
    createSession: (body) => call('POST', '/agent/sessions', body),
    deleteSession: (id) => call('DELETE', `/agent/sessions/${id}`),
    messages: (id, after = 0, wait = 0) => call('GET', `/agent/sessions/${id}/messages`, undefined, { after, wait }),
    send: (id, text, providerId, uploadId) => call('POST', `/agent/sessions/${id}/messages`, { text, provider_id: providerId, upload_id: uploadId }),
    decide: (id, toolCallId, approve, providerId) => call('POST', `/agent/sessions/${id}/approvals`, { tool_call_id: toolCallId, approve, provider_id: providerId }),
    stop: (id) => call('POST', `/agent/sessions/${id}/stop`),
    undo: (project, sessionId, dryRun) => call('POST', `/projects/${encodeURIComponent(project)}/agent-sessions/${sessionId}/undo`, { dry_run: dryRun }),
    usage: () => call('GET', '/agent/usage'),
    mcp: () => call('GET', '/agent/mcp'),
    setMcp: (enabled) => call('PUT', '/agent/mcp', { enabled }),
    installMcpServer: () => call('POST', '/agent/mcp/server'),
    connectClients: (clients, project) => call('POST', '/agent/mcp/clients', { clients, project: project || null }),
    disconnectClient: (id) => call('DELETE', `/agent/mcp/clients/${id}`),
    snippets: (body) => call('POST', '/agent/mcp/snippets', body),
    setAgents: (enabled) => call('PUT', '/admin/settings/agents', { enabled }),
};
//# sourceMappingURL=assistantApi.js.map