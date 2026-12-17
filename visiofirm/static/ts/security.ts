/**
 * Settings > Security: password, passkeys, two-step sign-in, sessions,
 * access tokens and the account API key. Every secret the server returns
 * (recovery codes, a token, an API key) is shown once, here, with a copy button.
 */

import { account, addPasskey, passkeysSupported, type TokenScope } from './account.js';
import { call, type Token } from './assistantApi.js';
import { errorText, flash, h, requireId } from './dom.js';
import { vfConfirm, vfPrompt } from './ui/dialog.js';
import { initSelects, refreshSelect } from './ui/select.js';

const ACCESS: Record<string, TokenScope[]> = {
    read: ['read'],
    write: ['read', 'write'],
    all: ['read', 'write', 'review', 'admin'],
};

const day = (iso: string): string => new Date(iso).toLocaleDateString();
const moment = (iso: string): string => new Date(iso).toLocaleString();

/** A secret shown once: read-only, with a copy button. */
function shownOnce(target: HTMLElement, label: string, secret: string): void {
    target.replaceChildren(
        h('div', { class: 'vf-flash vf-flash-ok' }, `${label} Copy it now; it will not be shown again.`),
        h('div', { class: 'vf-inline' },
            h('input', { class: 'vf-input vf-mono', readonly: true, value: secret, 'aria-label': label }),
            h('button', { class: 'vf-btn', type: 'button', onclick: () => void navigator.clipboard?.writeText(secret) }, 'Copy')));
}

function showCodes(target: HTMLElement, codes: string[]): void {
    target.replaceChildren(
        h('div', { class: 'vf-flash vf-flash-ok' },
            'Recovery codes: each signs you in once if you lose your phone. Keep them somewhere safe; they will not be shown again.'),
        h('div', { class: 'vf-codes', 'data-testid': 'recovery-codes' }, ...codes.map(code => h('span', {}, code))),
        h('button', { class: 'vf-btn', type: 'button', onclick: () => void navigator.clipboard?.writeText(codes.join('\n')) },
            'Copy codes'));
}

/** Ask for the password again before a change to how the account signs in. */
function askPassword(label: string): Promise<string | null> {
    const dialog = requireId<HTMLDialogElement>('password-dialog');
    const input = dialog.querySelector<HTMLInputElement>('input[name="password"]');
    if (!input) return Promise.resolve(null);
    requireId('password-dialog-label').textContent = label;
    input.value = '';
    dialog.showModal();
    return new Promise(resolve => {
        dialog.addEventListener('close', () => resolve(dialog.returnValue === 'ok' ? input.value : null), { once: true });
    });
}

// ------------------------------------------------------------------- password
function wirePassword(): void {
    const form = requireId<HTMLFormElement>('password-form');
    const feedback = requireId('password-feedback');
    form.addEventListener('submit', async event => {
        event.preventDefault();
        const data = new FormData(form);
        if (data.get('next') !== data.get('again')) {
            flash(feedback, 'The two new passwords differ.', 'error');
            return;
        }
        try {
            await account.changePassword(String(data.get('current')), String(data.get('next')));
            form.reset();
            flash(feedback, 'Password changed. Every other browser has been signed out.', 'ok');
            await renderSessions();
        } catch (error) {
            flash(feedback, errorText(error), 'error');
        }
    });
}

// ------------------------------------------------------------------- passkeys
async function renderPasskeys(): Promise<void> {
    const list = requireId('passkeys-list');
    const feedback = requireId('passkeys-feedback');
    const found = await account.passkeys();
    list.replaceChildren(...(found.length ? found.map(p => h('div', { class: 'vf-row' },
        h('div', { class: 'vf-row-main' }, h('strong', {}, p.name),
            h('div', { class: 'vf-muted' }, `added ${day(p.created_at)}`,
                p.last_used_at ? ` · last used ${moment(p.last_used_at)}` : ' · not used yet')),
        h('div', { class: 'vf-row-actions' },
            h('button', { class: 'vf-btn vf-btn--ghost', type: 'button', onclick: async () => {
                const name = await vfPrompt({
                    title: 'Rename this passkey', label: 'Name', value: p.name, confirm: 'Rename',
                    validate: (text) => (text ? null : 'Give it a name.'),
                });
                if (!name) return;
                await account.renamePasskey(p.id, name);
                await renderPasskeys();
            } }, 'Rename'),
            h('button', { class: 'vf-btn vf-btn--ghost', type: 'button', onclick: async () => {
                if (!(await vfConfirm({ title: `Remove “${p.name}”?`, body: 'It will no longer sign you in.', confirm: 'Remove', danger: true }))) return;
                try {
                    await account.removePasskey(p.id);
                    await renderPasskeys();
                } catch (error) {
                    flash(feedback, errorText(error), 'error');
                }
            } }, 'Remove'))))
        : [h('p', { class: 'vf-muted' }, 'No passkey yet.')]));
}

function wirePasskeys(): void {
    const form = requireId<HTMLFormElement>('passkey-form');
    const feedback = requireId('passkeys-feedback');
    if (!passkeysSupported()) {
        form.hidden = true;
        requireId('passkeys-unsupported').hidden = false;
        return;
    }
    form.addEventListener('submit', async event => {
        event.preventDefault();
        const name = String(new FormData(form).get('name') || '').trim() || 'Passkey';
        try {
            const added = await addPasskey(name);
            form.reset();
            flash(feedback, `"${added.name}" added. You can now sign in with it.`, 'ok');
            await renderPasskeys();
        } catch (error) {
            // Closing the browser's prompt is a choice, not an error worth shouting about.
            const cancelled = error instanceof DOMException && error.name === 'NotAllowedError';
            flash(feedback, cancelled ? 'No passkey was added.' : errorText(error), cancelled ? 'note' : 'error');
        }
    });
}

// ------------------------------------------------------------ two-step sign-in
async function renderTwoFactor(): Promise<void> {
    const root = requireId('twofactor');
    const feedback = requireId('twofactor-feedback');
    const status = await account.twoFactor();
    if (!status.enabled) {
        root.replaceChildren(h('div', { class: 'vf-inline' },
            h('span', { class: 'vf-chip' }, 'Off'),
            h('button', { class: 'vf-btn vf-btn--primary', type: 'button', onclick: () => void enrol(root, feedback) },
                'Set up an authenticator app')));
        return;
    }
    root.replaceChildren(
        h('div', { class: 'vf-inline' },
            h('span', { class: 'vf-chip vf-chip-ok' }, 'On'),
            h('span', { class: 'vf-muted' }, `${status.recovery_codes_left} recovery codes left`),
            h('button', { class: 'vf-btn', type: 'button', onclick: async () => {
                const password = await askPassword('Your password, to replace the recovery codes:');
                if (password === null) return;
                try {
                    showCodes(feedback, (await account.newRecoveryCodes(password)).codes);
                    await renderTwoFactor();
                } catch (error) {
                    flash(feedback, errorText(error), 'error');
                }
            } }, 'New recovery codes'),
            h('button', { class: 'vf-btn vf-btn--ghost', type: 'button', onclick: async () => {
                const password = await askPassword('Your password, to turn two-step sign-in off:');
                if (password === null) return;
                try {
                    await account.disableTwoFactor(password);
                    flash(feedback, 'Two-step sign-in is off.', 'note');
                    await renderTwoFactor();
                } catch (error) {
                    flash(feedback, errorText(error), 'error');
                }
            } }, 'Turn off')));
}

async function enrol(root: HTMLElement, feedback: HTMLElement): Promise<void> {
    try {
        const found = await account.enrol();
        const qr = h('div', {});
        qr.innerHTML = found.qr_svg;  // an SVG the server rendered from the otpauth URI
        const code = h('input', { class: 'vf-input vf-mono', name: 'code', inputmode: 'numeric', autocomplete: 'one-time-code',
                                  maxlength: '6', placeholder: '123456', 'aria-label': 'Code from the app', required: true });
        const form = h('form', { class: 'vf-inline' }, code, h('button', { class: 'vf-btn vf-btn--primary', type: 'submit' }, 'Turn on'));
        form.addEventListener('submit', async event => {
            event.preventDefault();
            try {
                showCodes(feedback, (await account.confirm(code.value)).codes);
                await renderTwoFactor();
            } catch (error) {
                flash(feedback, errorText(error), 'error');
            }
        });
        root.replaceChildren(h('div', { class: 'vf-enrol' }, qr, h('div', { class: 'vf-grow' },
            h('p', {}, '1. Scan this code with your authenticator app.'),
            h('p', { class: 'vf-muted' }, 'Or type this key: ', h('code', { 'data-testid': 'totp-secret' }, found.secret)),
            h('p', {}, '2. Enter the 6-digit code it shows.'), form)));
        code.focus();
    } catch (error) {
        flash(feedback, errorText(error), 'error');
    }
}

// ------------------------------------------------------------------- sessions
function device(agent: string | null): string {
    if (!agent) return 'Unknown device';
    const browser = /Edg\//.test(agent) ? 'Edge' : /Firefox\//.test(agent) ? 'Firefox' : /Chrome\//.test(agent) ? 'Chrome'
        : /Safari\//.test(agent) ? 'Safari' : agent.split(/[ /]/)[0];
    const system = /Windows/.test(agent) ? 'Windows' : /Mac OS X/.test(agent) ? 'macOS' : /Android/.test(agent) ? 'Android'
        : /iPhone|iPad/.test(agent) ? 'iOS' : /Linux/.test(agent) ? 'Linux' : '';
    return system ? `${browser} on ${system}` : browser;
}

async function renderSessions(): Promise<void> {
    const list = requireId('sessions-list');
    const found = await account.sessions();
    list.replaceChildren(...found.map(s => h('div', { class: 'vf-row' },
        h('div', { class: 'vf-row-main' }, h('strong', {}, device(s.user_agent)), ' ',
            s.current ? h('span', { class: 'vf-chip vf-chip-ok' }, 'this browser') : null,
            h('div', { class: 'vf-muted' }, `${s.ip ?? 'unknown address'} · signed in with ${s.method} ${day(s.created_at)}`,
                ` · last active ${moment(s.last_seen_at)}`)),
        s.current ? null : h('div', { class: 'vf-row-actions' }, h('button', {
            class: 'vf-btn vf-btn--ghost', type: 'button', onclick: async () => {
                await account.signOut(s.id);
                await renderSessions();
            },
        }, 'Sign out')))));
}

function wireSessions(): void {
    const feedback = requireId('sessions-feedback');
    requireId('sign-out-others').addEventListener('click', async () => {
        try {
            const { revoked } = await account.signOutOthers();
            flash(feedback, revoked ? `Signed out of ${revoked} other ${revoked === 1 ? 'browser' : 'browsers'}.` : 'No other browser was signed in.', 'ok');
            await renderSessions();
        } catch (error) {
            flash(feedback, errorText(error), 'error');
        }
    });
}

// --------------------------------------------------------------------- tokens
function access(scopes: string[]): string {
    if (scopes.includes('admin')) return 'everything';
    if (scopes.includes('write')) return 'read and annotate';
    return 'read only';
}

async function renderTokens(): Promise<void> {
    const list = requireId('tokens-list');
    const found = (await account.tokens()).filter(t => !t.revoked);
    list.replaceChildren(...(found.length ? found.map((t: Token) => h('div', { class: 'vf-row' },
        h('div', { class: 'vf-row-main' }, h('strong', {}, t.name), ' ', h('span', { class: 'vf-chip' }, access(t.scopes)), ' ',
            h('span', { class: 'vf-chip' }, t.projects ? t.projects.join(', ') : 'all projects'),
            h('div', { class: 'vf-muted' }, `created ${day(t.created_at)}`,
                t.expires_at ? ` · expires ${day(t.expires_at)}` : ' · never expires',
                t.last_used_at ? ` · last used ${moment(t.last_used_at)}` : ' · never used')),
        h('div', { class: 'vf-row-actions' }, h('button', {
            class: 'vf-btn vf-btn--ghost', type: 'button', onclick: async () => {
                if (!(await vfConfirm({ title: `Revoke “${t.name}”?`, body: 'Anything using it stops working.', confirm: 'Revoke', danger: true }))) return;
                await account.revokeToken(t.id);
                await renderTokens();
            },
        }, 'Revoke'))))
        : [h('p', { class: 'vf-muted' }, 'No access tokens.')]));
}

async function wireTokens(): Promise<void> {
    const form = requireId<HTMLFormElement>('token-form');
    const shown = requireId('token-created');
    const picker = requireId('token-projects');
    const chosen = requireId<HTMLSelectElement>('token-project-list');
    const scope = form.elements.namedItem('scope') as HTMLSelectElement;
    scope.addEventListener('change', async () => {
        picker.hidden = scope.value !== 'some';
        if (picker.hidden || chosen.options.length) return;
        const projects = await call<Array<{ name: string }>>('GET', '/projects');
        chosen.append(...projects.map(p => new Option(p.name, p.name)));
    });
    form.addEventListener('submit', async event => {
        event.preventDefault();
        const data = new FormData(form);
        const projects = scope.value === 'some' ? data.getAll('project').map(String) : null;
        if (projects && !projects.length) {
            flash(shown, 'Pick at least one project, or choose all projects.', 'error');
            return;
        }
        try {
            const made = await account.createToken({
                name: String(data.get('name')),
                expires_in_days: Number(data.get('days')) || null,
                scopes: ACCESS[String(data.get('access'))],
                projects,
            });
            shownOnce(shown, `Token "${made.name}" created.`, made.token);
            form.reset();
            form.querySelectorAll('select').forEach(refreshSelect);
            picker.hidden = true;
            await renderTokens();
        } catch (error) {
            flash(shown, errorText(error), 'error');
        }
    });
}

// -------------------------------------------------------------------- API key
function wireApiKey(): void {
    const feedback = requireId('api-key-feedback');
    requireId('api-key-rotate').addEventListener('click', async () => {
        if (!(await vfConfirm({ title: 'Generate a new key?', body: 'The current one stops working at once.', confirm: 'Generate', danger: true }))) return;
        try {
            shownOnce(feedback, 'New API key.', (await account.rotateApiKey()).api_key);
        } catch (error) {
            flash(feedback, errorText(error), 'error');
        }
    });
}

async function main(): Promise<void> {
    initSelects();
    wirePassword();
    wirePasskeys();
    wireSessions();
    wireApiKey();
    await wireTokens();
    const loads = await Promise.allSettled([renderPasskeys(), renderTwoFactor(), renderSessions(), renderTokens()]);
    const failed = loads.find((r): r is PromiseRejectedResult => r.status === 'rejected');
    if (failed) flash(requireId('sessions-feedback'), errorText(failed.reason), 'error');
}

void main();
