/**
 * Settings > Assistant & MCP.
 *
 * Three ways in to the same tools, each on its own card:
 *  - **Chat in VisioFirm**: OpenAI-compatible endpoints (Ollama, LM Studio,
 *    vLLM, an API key...). Adding one is what makes the chat panel appear.
 *  - **MCP**: for agents that bring their own model (Claude Code, Codex, Grok
 *    Build, Qwen Code, opencode, Hermes, Claude Desktop...). Turning it on
 *    offers to install the server and register it with the agents found on
 *    this machine, one click each; from another machine, paste-ready snippets.
 * Administrators also get the install-wide switch for all of it.
 */

import { assistant, type McpClient, type McpStatus, type Provider } from './assistantApi.js';
import { errorText, flash, h, requireId } from './dom.js';
import { vfConfirm } from './ui/dialog.js';
import { initSelects } from './ui/select.js';

const PRESETS: Array<{ label: string; base_url: string; model: string; key: boolean; hint: string }> = [
    { label: 'Ollama (this machine)', base_url: 'http://localhost:11434/v1', model: 'qwen2.5vl:7b', key: false,
      hint: 'Free and local. Cloud models such as kimi-k2.7-code:cloud work too, through your Ollama sign-in.' },
    { label: 'LM Studio', base_url: 'http://localhost:1234/v1', model: '', key: false, hint: 'Start the server in LM Studio first.' },
    { label: 'OpenAI', base_url: 'https://api.openai.com/v1', model: 'gpt-5.2', key: true, hint: 'Needs an API key (a ChatGPT subscription is not an API key).' },
    { label: 'Anthropic', base_url: 'https://api.anthropic.com/v1', model: 'claude-sonnet-5-5', key: true, hint: 'Needs an API key; Claude subscriptions connect through MCP instead.' },
    { label: 'OpenRouter', base_url: 'https://openrouter.ai/api/v1', model: '', key: true, hint: 'One key for many models.' },
    { label: 'Qwen (DashScope)', base_url: 'https://dashscope-intl.aliyuncs.com/compatible-mode/v1', model: 'qwen-vl-max', key: true, hint: 'Alibaba Cloud API key.' },
    { label: 'Other', base_url: '', model: '', key: true, hint: 'Any OpenAI-compatible /v1 endpoint: vLLM, llama.cpp, Groq, Mistral…' },
];


// ------------------------------------------------------------------ providers
async function renderProviders(): Promise<void> {
    const list = requireId('providers-list');
    const feedback = requireId('providers-feedback');
    let providers: Provider[] = [];
    try {
        providers = await assistant.providers();
    } catch (error) {
        flash(feedback, errorText(error), 'error');
        return;
    }
    list.replaceChildren(...(providers.length ? providers.map(p => providerRow(p, feedback)) : [
        h('p', { class: 'vf-muted' }, 'No endpoint yet: the chat panel stays hidden until you add one.'),
    ]));
}

function providerRow(p: Provider, feedback: HTMLElement): HTMLElement {
    const own = p.source === 'user';
    return h('div', { class: 'vf-row' },
        h('div', { class: 'vf-row-main' },
            h('strong', {}, p.name), ' ', h('span', { class: 'vf-chip' }, p.model),
            p.is_local ? h('span', { class: 'vf-chip vf-chip-ok' }, 'local') : h('span', { class: 'vf-chip' }, 'remote'),
            !own ? h('span', { class: 'vf-chip' }, 'workspace') : null,
            p.vision ? null : h('span', { class: 'vf-chip vf-chip-warn' }, 'no vision'),
            h('div', { class: 'vf-muted vf-mono' }, p.base_url)),
        h('div', { class: 'vf-row-actions' },
            h('button', {
                class: 'vf-btn', type: 'button', onclick: async (e: Event) => {
                    const button = e.currentTarget as HTMLButtonElement;
                    button.disabled = true;
                    try {
                        const out = await assistant.testProvider(p.id);
                        flash(feedback, `${p.name} answered "${out.reply}" (${out.tokens} tokens).`, 'ok');
                    } catch (error) {
                        flash(feedback, errorText(error), 'error');
                    } finally {
                        button.disabled = false;
                    }
                },
            }, 'Test'),
            own ? h('button', {
                class: 'vf-btn vf-btn--ghost', type: 'button', onclick: async () => {
                    const sure = await vfConfirm({
                        title: `Remove ${p.name}?`, body: 'The chat stops using this endpoint.', confirm: 'Remove', danger: true,
                    });
                    if (!sure) return;
                    await assistant.removeProvider(p.id).catch(error => flash(feedback, errorText(error), 'error'));
                    await renderProviders();
                },
            }, 'Remove') : null));
}

function wireProviderForm(): void {
    const form = requireId<HTMLFormElement>('provider-form');
    const preset = requireId<HTMLSelectElement>('provider-preset');
    const hint = requireId('provider-hint');
    const feedback = requireId('providers-feedback');
    preset.replaceChildren(...PRESETS.map((p, i) => h('option', { value: String(i) }, p.label)));
    initSelects(form);
    const apply = () => {
        const chosen = PRESETS[Number(preset.value)];
        (form.elements.namedItem('name') as HTMLInputElement).value = chosen.label.replace(/ \(.*\)/, '');
        (form.elements.namedItem('base_url') as HTMLInputElement).value = chosen.base_url;
        (form.elements.namedItem('model') as HTMLInputElement).value = chosen.model;
        requireId('provider-key-row').hidden = !chosen.key;
        hint.textContent = chosen.hint;
    };
    preset.addEventListener('change', apply);
    apply();
    form.addEventListener('submit', async e => {
        e.preventDefault();
        const data = new FormData(form);
        const button = form.querySelector('button[type=submit]') as HTMLButtonElement;
        button.disabled = true;
        try {
            const made = await assistant.addProvider({
                name: data.get('name'), base_url: data.get('base_url'), model: data.get('model'),
                api_key: (data.get('api_key') as string) || null, vision: data.get('vision') === 'on',
            });
            (form.elements.namedItem('api_key') as HTMLInputElement).value = '';
            await renderProviders();
            try {
                const out = await assistant.testProvider(made.id);
                flash(feedback, `Added. ${made.name} answered "${out.reply}". The assistant button is now on every page.`, 'ok');
            } catch (error) {
                flash(feedback, `Added, but the test call failed: ${errorText(error)}`, 'error');
            }
        } catch (error) {
            flash(feedback, errorText(error), 'error');
        } finally {
            button.disabled = false;
        }
    });
}

// ------------------------------------------------------------------------ MCP
async function renderMcp(): Promise<void> {
    const body = requireId('mcp-body');
    const toggle = requireId<HTMLInputElement>('mcp-toggle');
    let status: McpStatus;
    try {
        status = await assistant.mcp();
    } catch (error) {
        body.replaceChildren(h('div', { class: 'vf-flash vf-flash-error' }, errorText(error)));
        toggle.disabled = true;
        return;
    }
    toggle.checked = status.enabled;
    toggle.disabled = false;
    if (!status.enabled) {
        body.replaceChildren(h('p', { class: 'vf-muted' },
            'Turn this on to use VisioFirm from Claude Code, Codex, Grok Build, Qwen Code, opencode, Hermes, Claude Desktop and other MCP clients, on their own subscriptions. ',
            'VisioFirm will offer to set them up for you.'));
        return;
    }
    const parts: HTMLElement[] = [];
    parts.push(serverStep(status));
    if (status.installed && status.can_configure_clients) parts.push(clientsStep(status));
    else if (status.installed) {
        parts.push(h('div', { class: 'vf-flash vf-flash-note' },
            'This browser is not on the machine VisioFirm runs on, so VisioFirm cannot edit your agents\' settings. Use the snippets below on your own machine.'));
    }
    parts.push(snippetsStep(status));
    if (status.connected.length) parts.push(connectedStep(status));
    body.replaceChildren(...parts);
}

function serverStep(status: McpStatus): HTMLElement {
    if (status.installed) {
        return h('div', { class: 'vf-mcp-step done' }, h('span', { class: 'vf-mcp-step-n' }, '1'),
            h('div', {}, h('strong', {}, 'MCP server installed'), ` ${status.version ?? ''}`));
    }
    const feedback = h('div');
    const install = h('button', {
        class: 'vf-btn vf-btn--primary', type: 'button', onclick: async (e: Event) => {
            const button = e.currentTarget as HTMLButtonElement;
            button.disabled = true;
            button.textContent = 'Installing…';
            try {
                const out = await assistant.installMcpServer();
                flash(feedback, `Installed visiofirm-mcp ${out.version ?? ''}.`, 'ok');
                await renderMcp();
            } catch (error) {
                flash(feedback, errorText(error), 'error');
                button.disabled = false;
                button.textContent = 'Install the MCP server';
            }
        },
    }, 'Install the MCP server');
    return h('div', { class: 'vf-mcp-step' }, h('span', { class: 'vf-mcp-step-n' }, '1'),
        h('div', {},
            h('strong', {}, 'Install the MCP server'),
            h('p', { class: 'vf-muted' }, 'visiofirm-mcp is a small separate package. ',
                status.can_install_server ? `VisioFirm can install it now (pip install ${status.source}).`
                    : status.local ? 'Ask an administrator to install it, or run: ' : 'On your own machine, run: ',
                status.can_install_server ? null : h('code', {}, `pip install ${status.source}`),
                status.can_install_server ? null : h('span', {}, ' The snippets below need nothing installed: agents start the server with uvx (from uv).')),
            status.can_install_server ? install : null, feedback));
}

function clientsStep(status: McpStatus): HTMLElement {
    const feedback = requireId('mcp-feedback');
    const project = h('input', { type: 'text', placeholder: 'Default project (optional)', class: 'vf-input', 'aria-label': 'Default project' });
    const connectedIds = new Set(status.connected.map(t => (t.client_id || '').replace(/^mcp:/, '')));
    const sorted = [...status.clients].sort((a, b) => Number(b.detected) - Number(a.detected) || a.name.localeCompare(b.name));
    const rows = sorted.map(c => clientRow(c, connectedIds.has(c.id), project, feedback));
    const detected = sorted.filter(c => c.detected && !connectedIds.has(c.id));
    const all = detected.length > 1 ? h('button', {
        class: 'vf-btn vf-btn--primary', type: 'button', onclick: async () => {
            await connect(detected.map(c => c.id), project.value, feedback);
        },
    }, `Connect all ${detected.length} found here`) : null;
    return h('div', { class: 'vf-mcp-step' }, h('span', { class: 'vf-mcp-step-n' }, '2'),
        h('div', { class: 'vf-grow' },
            h('strong', {}, 'Connect your agents'),
            h('p', { class: 'vf-muted' }, 'Each agent gets its own access token, so you can disconnect one without touching the others.'),
            h('div', { class: 'vf-inline' }, project, all),
            h('div', { class: 'vf-clients' }, ...rows)));
}

function clientRow(c: McpClient, connected: boolean, project: HTMLInputElement, feedback: HTMLElement): HTMLElement {
    const action = connected
        ? h('button', {
            class: 'vf-btn vf-btn--ghost', type: 'button', onclick: async () => {
                try {
                    const out = await assistant.disconnectClient(c.id);
                    flash(feedback, `${c.name}: ${out.message} (${out.revoked_tokens} token revoked).`, 'ok');
                } catch (error) {
                    flash(feedback, errorText(error), 'error');
                }
                await renderMcp();
            },
        }, 'Disconnect')
        : h('button', {
            class: c.detected ? 'vf-btn vf-btn--primary' : 'vf-btn', type: 'button',
            onclick: () => void connect([c.id], project.value, feedback),
        }, c.detected ? 'Connect' : 'Connect anyway');
    return h('div', { class: `vf-client${c.detected ? ' found' : ''}` },
        h('div', {}, h('strong', {}, c.name), ' ',
            h('span', { class: `vf-chip${c.detected ? ' vf-chip-ok' : ''}` }, connected ? 'connected' : c.detected ? 'found' : 'not found'),
            h('span', { class: 'vf-chip' }, c.kind)),
        action);
}

async function connect(ids: string[], project: string, feedback: HTMLElement): Promise<void> {
    flash(feedback, 'Connecting…');
    try {
        const results = await assistant.connectClients(ids, project);
        feedback.replaceChildren(...results.map(r => h('div', { class: `vf-flash vf-flash-${r.ok ? 'ok' : 'error'}` },
            `${r.ok ? '✓' : '✗'} ${r.client}: ${r.message}`, r.note ? h('div', { class: 'vf-muted' }, r.note) : null)));
    } catch (error) {
        flash(feedback, errorText(error), 'error');
    }
    await renderMcp();
}

function snippetsStep(status: McpStatus): HTMLElement {
    const out = h('div');
    const remote = h('input', { type: 'url', class: 'vf-input', placeholder: 'Remote MCP URL, e.g. https://mcp.example.com/mcp (optional)', 'aria-label': 'Remote MCP URL' });
    const show = h('button', {
        class: 'vf-btn', type: 'button', onclick: async () => {
            try {
                const found = await assistant.snippets({ remote_url: remote.value || null, token_name: 'MCP (manual)' });
                out.replaceChildren(
                    h('div', { class: 'vf-flash vf-flash-note' }, 'A new token was created for these snippets. It is shown only now; revoke it under Security, Access tokens.'),
                    h('p', {}, h('code', {}, found.install)),
                    ...found.clients.filter(c => c.snippet).map(c => h('details', {},
                        h('summary', {}, c.name),
                        c.note ? h('p', { class: 'vf-muted' }, c.note) : null,
                        h('pre', { class: 'vf-snippet' }, c.snippet))));
            } catch (error) {
                flash(out, errorText(error), 'error');
            }
        },
    }, 'Show configuration snippets');
    return h('div', { class: 'vf-mcp-step' }, h('span', { class: 'vf-mcp-step-n' }, status.can_configure_clients ? '3' : '2'),
        h('div', { class: 'vf-grow' },
            h('strong', {}, status.can_configure_clients ? 'Or set an agent up by hand' : 'Set your agents up'),
            h('p', { class: 'vf-muted' }, `Server: ${status.server_url}. For ChatGPT, run visiofirm-mcp serve --http behind HTTPS and enter its URL here.`),
            h('div', { class: 'vf-inline' }, remote, show), out));
}

function connectedStep(status: McpStatus): HTMLElement {
    return h('div', { class: 'vf-mcp-step done' }, h('span', { class: 'vf-mcp-step-n' }, h('i', { class: 'fa-solid fa-check' })),
        h('div', {}, h('strong', {}, 'Connected agents'),
            h('ul', {}, ...status.connected.map(t => h('li', {}, t.name,
                h('span', { class: 'vf-muted' }, t.last_used_at ? ` · last used ${new Date(t.last_used_at).toLocaleString()}` : ' · not used yet'))))));
}

function wireMcpToggle(): void {
    const toggle = requireId<HTMLInputElement>('mcp-toggle');
    toggle.addEventListener('change', async () => {
        toggle.disabled = true;
        try {
            await assistant.setMcp(toggle.checked);
        } catch (error) {
            toggle.checked = !toggle.checked;
            flash(requireId('mcp-body'), errorText(error), 'error');
        }
        await renderMcp();
    });
}

async function renderAgentsBanner(): Promise<void> {
    const banner = requireId('agents-banner');
    const status = await assistant.status().catch((): null => null);
    banner.hidden = !status || status.agents_enabled;
}

async function main(): Promise<void> {
    wireProviderForm();
    wireMcpToggle();
    await Promise.all([renderProviders(), renderMcp(), renderAgentsBanner()]);
}

void main();
