/**
 * Settings > Security: password, passkeys, two-step sign-in, sessions,
 * access tokens and the account API key. Every secret the server returns
 * (recovery codes, a token, an API key) is shown once, here, with a copy button.
 */

import { account, addPasskey, passkeysSupported, type TokenScope } from './credentials.js';
import { call } from '../core/api.js';
import { errorText, flash, flashRetry, h, requireId, requireQuery } from '../core/dom.js';
import type { Token } from '../core/types.js';
import { busyButton, onSubmit, whileBusy } from '../ui/busy.js';
import { copyFor } from '../ui/copy.js';
import { vfConfirm, vfPrompt } from '../ui/dialog.js';
import { loadingLine } from '../ui/listState.js';
import { initSelects, refreshSelect } from '../ui/select.js';
import { notifyError } from '../ui/tray.js';

const ACCESS: Record<string, TokenScope[]> = {
    read: ['read'],
    write: ['read', 'write'],
    all: ['read', 'write', 'review', 'admin'],
};

/** A button of a row: one press at a time, and what of it failed is said in the card. */
function rowButton(text: string, feedbackId: string, act: () => Promise<void>, look = ' vf-btn--ghost'): HTMLButtonElement {
    return busyButton(text, `vf-btn${look}`, act, (error) => flash(requireId(feedbackId), errorText(error), 'error'));
}

/** Show a list again after a change. When that fails, the change is made all the same, and what is shown once stays in view. */
const refresh = (render: () => Promise<void>): Promise<void> => render().catch((error: unknown) => {
    notifyError('The change is made, but the list could not be read again', error, { retry: () => void refresh(render) });
});

const day = (iso: string): string => new Date(iso).toLocaleDateString();
const moment = (iso: string): string => new Date(iso).toLocaleString();

/** A secret shown once: read-only, with a copy button. */
function shownOnce(target: HTMLElement, label: string, secret: string): void {
    target.replaceChildren(
        h('div', { class: 'vf-flash vf-flash-ok' }, `${label} Copy it now; it will not be shown again.`),
        h('div', { class: 'vf-inline' },
            h('input', { class: 'vf-input vf-mono', readonly: true, value: secret, 'aria-label': label }),
            h('button', { class: 'vf-btn', type: 'button', onclick: () => void copyFor(secret) }, 'Copy')));
}

function showCodes(target: HTMLElement, codes: string[]): void {
    target.replaceChildren(
        h('div', { class: 'vf-flash vf-flash-ok' },
            'Recovery codes: each signs you in once if you lose your phone. Keep them somewhere safe; they will not be shown again.'),
        h('div', { class: 'vf-codes', 'data-testid': 'recovery-codes' }, ...codes.map(code => h('span', {}, code))),
        h('button', { class: 'vf-btn', type: 'button', onclick: () => void copyFor(codes.join('\n')) },
            'Copy codes'));
}

/** Ask for the password again before a change to how the account signs in. */
function askPassword(label: string): Promise<string | null> {
    const dialog = requireId<HTMLDialogElement>('password-dialog');
    const input = requireQuery<HTMLInputElement>('input[name="password"]', dialog);
    requireId('password-dialog-label').textContent = label;
    input.value = '';
    // Left with Escape, a dialog keeps the answer it was left with before.
    dialog.returnValue = '';
    dialog.showModal();
    return new Promise(resolve => {
        dialog.addEventListener('close', () => resolve(dialog.returnValue === 'ok' ? input.value : null), { once: true });
    });
}

// ------------------------------------------------------------------- password
function wirePassword(): void {
    const form = requireId<HTMLFormElement>('password-form');
    const feedback = requireId('password-feedback');
    onSubmit(form, async () => {
        const data = new FormData(form);
        if (data.get('next') !== data.get('again')) {
            flash(feedback, 'The two new passwords differ.', 'error');
            return;
        }
        try {
            await account.changePassword(String(data.get('current')), String(data.get('next')));
            form.reset();
            flash(feedback, 'Password changed. Every other browser has been signed out.', 'ok');
            await refresh(renderSessions);
        } catch (error) {
            flash(feedback, errorText(error), 'error');
        }
    });
}

// ------------------------------------------------------------------- passkeys
async function renderPasskeys(): Promise<void> {
    const list = requireId('passkeys-list');
    const found = await account.passkeys();
    list.replaceChildren(...(found.length ? found.map(p => h('div', { class: 'vf-row' },
        h('div', { class: 'vf-row-main' }, h('strong', {}, p.name),
            h('div', { class: 'vf-muted' }, `added ${day(p.created_at)}`,
                p.last_used_at ? ` · last used ${moment(p.last_used_at)}` : ' · not used yet')),
        h('div', { class: 'vf-row-actions' },
            rowButton('Rename', 'passkeys-feedback', async () => {
                const name = await vfPrompt({
                    title: 'Rename this passkey', label: 'Name', value: p.name, confirm: 'Rename',
                    validate: (text) => (text ? null : 'Give it a name.'),
                });
                if (!name) return;
                await account.renamePasskey(p.id, name);
                await refresh(renderPasskeys);
            }),
            rowButton('Remove', 'passkeys-feedback', async () => {
                if (!(await vfConfirm({ title: `Remove “${p.name}”?`, body: 'It will no longer sign you in.', confirm: 'Remove', danger: true }))) return;
                await account.removePasskey(p.id);
                await refresh(renderPasskeys);
            }))))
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
    onSubmit(form, async () => {
        const name = String(new FormData(form).get('name') || '').trim() || 'Passkey';
        try {
            const added = await addPasskey(name);
            form.reset();
            flash(feedback, `"${added.name}" added. You can now sign in with it.`, 'ok');
            await refresh(renderPasskeys);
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
            rowButton('Set up an authenticator app', 'twofactor-feedback', () => enrol(root, feedback), ' vf-btn--primary')));
        return;
    }
    root.replaceChildren(
        h('div', { class: 'vf-inline' },
            h('span', { class: 'vf-chip vf-chip-ok' }, 'On'),
            h('span', { class: 'vf-muted' }, `${status.recovery_codes_left} recovery codes left`),
            rowButton('New recovery codes', 'twofactor-feedback', async () => {
                const password = await askPassword('Your password, to replace the recovery codes:');
                if (password === null) return;
                showCodes(feedback, (await account.newRecoveryCodes(password)).codes);
                await refresh(renderTwoFactor);
            }, ''),
            rowButton('Turn off', 'twofactor-feedback', async () => {
                const password = await askPassword('Your password, to turn two-step sign-in off:');
                if (password === null) return;
                await account.disableTwoFactor(password);
                flash(feedback, 'Two-step sign-in is off.', 'note');
                await refresh(renderTwoFactor);
            })));
}

async function enrol(root: HTMLElement, feedback: HTMLElement): Promise<void> {
    const found = await account.enrol();
    const qr = h('div', {});
    qr.innerHTML = found.qr_svg;  // an SVG the server rendered from the otpauth URI
    const code = h('input', { class: 'vf-input vf-mono', name: 'code', inputmode: 'numeric', autocomplete: 'one-time-code',
                              maxlength: '6', placeholder: '123456', 'aria-label': 'Code from the app', required: true });
    const form = h('form', { class: 'vf-inline' }, code, h('button', { class: 'vf-btn vf-btn--primary', type: 'submit' }, 'Turn on'));
    onSubmit(form, async () => {
        try {
            showCodes(feedback, (await account.confirm(code.value)).codes);
            await refresh(renderTwoFactor);
        } catch (error) {
            flash(feedback, errorText(error), 'error');
        }
    });
    root.replaceChildren(h('div', { class: 'vf-enrol' }, qr, h('div', { class: 'vf-grow' },
        h('p', {}, '1. Scan this code with your authenticator app.'),
        h('p', { class: 'vf-muted' }, 'Or type this key: ', h('code', { 'data-testid': 'totp-secret' }, found.secret)),
        h('p', {}, '2. Enter the 6-digit code it shows.'), form)));
    code.focus();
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
        s.current ? null : h('div', { class: 'vf-row-actions' }, rowButton('Sign out', 'sessions-feedback', async () => {
            await account.signOut(s.id);
            await refresh(renderSessions);
        })))));
}

function wireSessions(): void {
    const feedback = requireId('sessions-feedback');
    const others = requireId<HTMLButtonElement>('sign-out-others');
    others.addEventListener('click', () => void whileBusy(others, async () => {
        try {
            const { revoked } = await account.signOutOthers();
            flash(feedback, revoked ? `Signed out of ${revoked} other ${revoked === 1 ? 'browser' : 'browsers'}.` : 'No other browser was signed in.', 'ok');
            await refresh(renderSessions);
        } catch (error) {
            flash(feedback, errorText(error), 'error');
        }
    }));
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
        h('div', { class: 'vf-row-actions' }, rowButton('Revoke', 'token-created', async () => {
            if (!(await vfConfirm({ title: `Revoke “${t.name}”?`, body: 'Anything using it stops working.', confirm: 'Revoke', danger: true }))) return;
            await account.revokeToken(t.id);
            await refresh(renderTokens);
        }))))
        : [h('p', { class: 'vf-muted' }, 'No access tokens.')]));
}

function wireTokens(): void {
    const form = requireId<HTMLFormElement>('token-form');
    const shown = requireId('token-created');
    const picker = requireId('token-projects');
    const chosen = requireId<HTMLSelectElement>('token-project-list');
    const scope = requireQuery<HTMLSelectElement>('[name="scope"]', form);
    /** The projects a token can be for: read once, when they are first asked for. */
    const readProjects = async (): Promise<void> => {
        try {
            const projects = await call<Array<{ name: string }>>('GET', '/projects');
            chosen.replaceChildren(...projects.map(p => new Option(p.name, p.name)));
        } catch (error) {
            flashRetry(shown, 'Could not read your projects', error, () => void readProjects());
        }
    };
    scope.addEventListener('change', () => {
        picker.hidden = scope.value !== 'some';
        if (!picker.hidden && !chosen.options.length) void readProjects();
    });
    onSubmit(form, async () => {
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
            await refresh(renderTokens);
        } catch (error) {
            flash(shown, errorText(error), 'error');
        }
    });
}

// -------------------------------------------------------------------- API key
function wireApiKey(): void {
    const feedback = requireId('api-key-feedback');
    const rotate = requireId<HTMLButtonElement>('api-key-rotate');
    rotate.addEventListener('click', () => void whileBusy(rotate, async () => {
        if (!(await vfConfirm({ title: 'Generate a new key?', body: 'The current one stops working at once.', confirm: 'Generate', danger: true }))) return;
        try {
            shownOnce(feedback, 'New API key.', (await account.rotateApiKey()).api_key);
        } catch (error) {
            flash(feedback, errorText(error), 'error');
        }
    }));
}

/** Show a card's list; one that cannot be read says so in its own card. */
async function load(feedbackId: string, what: string, render: () => Promise<void>): Promise<void> {
    const feedback = requireId(feedbackId);
    const loading = loadingLine(what);
    feedback.replaceChildren(loading);
    try {
        await render();
        // What was done meanwhile may have been said there.
        loading.remove();
    } catch (error) {
        flashRetry(feedback, `Could not read ${what}`, error, () => void load(feedbackId, what, render));
    }
}

initSelects();
wirePassword();
wirePasskeys();
wireSessions();
wireApiKey();
wireTokens();
void load('passkeys-feedback', 'your passkeys', renderPasskeys);
void load('twofactor-feedback', 'your two-step sign-in', renderTwoFactor);
void load('sessions-feedback', 'your sessions', renderSessions);
void load('token-created', 'your access tokens', renderTokens);
