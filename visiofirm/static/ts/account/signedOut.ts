/**
 * Asking a person whose session ended to sign in again, over the page they are
 * at (`core/session.ts`). They sign in in another tab, by whatever way they
 * have, so the page keeps what is not saved; back here, it goes on.
 */
import { h } from '../core/dom.js';
import { ApiError } from '../core/errorReporter.js';
import { send, SIGNED_OUT } from '../core/http.js';
import { askWith, isSignedOut, onSession, signedInInstead, signInAgain, whoIsIn } from '../core/session.js';
import { whileBusy } from '../ui/busy.js';
import { buildDialog, openDialog } from '../ui/dialog.js';
import { notify, notifyError, type Note } from '../ui/tray.js';
import { SIGN_INS } from './signIns.js';

const username = document.getElementById('vf-workspace')?.dataset.username ?? '';
let note: Note | null = null;
let shown: { dialog: HTMLDialogElement; said: HTMLElement } | null = null;

const signInLink = (): HTMLAnchorElement => h('a', {
    class: 'vf-btn vf-btn--primary', href: '/auth/login?next=/auth/signed-in', target: '_blank', rel: 'noopener',
}, 'Sign in');

/** What happened, and whose this page is. */
function what(): { title: string; body: string } {
    const other = signedInInstead();
    return {
        title: other ? `${other} is signed in now` : 'You are signed out',
        body: other ? `This page and what is not saved on it are ${username}'s. ` : 'Your session has ended. What is not saved is kept on this page. ',
    };
}

async function ask(): Promise<boolean> {
    note?.close();
    const { title, body } = what();
    const { dialog, form, acts } = buildDialog({ title, body: `${body}Sign in as ${username} in a new tab, and this page goes on where it was.` }, 'warn');
    const said = h('p', { class: 'vf-dialog__error', role: 'alert' });
    form.insertBefore(said, acts);
    const link = signInLink();
    acts.append(h('button', { type: 'button', class: 'vf-btn', onclick: () => dialog.close('') }, 'Not now'), link);
    shown = { dialog, said };
    await openDialog(dialog, link);
    shown = null;
    if (!isSignedOut()) return true;
    note = notify({
        tone: 'warn', title: what().title, stays: true,
        body: 'Nothing is saved until you sign in again.',
        actions: [{ label: 'Sign in', primary: true, run: () => void signInAgain() }],
    });
    return false;
}

/** The person may be back: signed in in another tab, whether this page's or not. */
async function lookAgain(): Promise<void> {
    if (!isSignedOut() || await whoIsIn() !== 'other' || !shown) return;
    shown.said.textContent = `Another account is signed in now. This page and what is not saved on it are ${username}'s: sign in as ${username} to go on.`;
}

askWith(ask);
onSession((isOut) => {
    if (isOut) return;
    note?.close();
    note = null;
    shown?.dialog.close('');
});
new BroadcastChannel(SIGN_INS).addEventListener('message', () => void lookAgain());
window.addEventListener('focus', () => void lookAgain());
document.addEventListener('visibilitychange', () => { if (!document.hidden) void lookAgain(); });

/** Send a form as the page's other requests are, and go where its answer leads. */
async function sendForm(form: HTMLFormElement, button: HTMLElement | null): Promise<void> {
    const { pathname, search } = new URL(form.action);
    const answer = await send('POST', pathname + search, { root: '', form: new FormData(form, button) });
    location.assign(answer.url);
}

// A form that the browser itself sends would leave the page for the refusal, and what was typed with it.
document.addEventListener('submit', (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || form.method !== 'post' || event.defaultPrevented) return;
    event.preventDefault();
    const { submitter } = event;
    const run = (): Promise<void> => sendForm(form, submitter).catch((error: unknown) => {
        // Of a session that ended, the page has a note of its own.
        if (!(error instanceof ApiError && error.code === SIGNED_OUT)) notifyError('Not sent', error);
    });
    void (submitter instanceof HTMLButtonElement ? whileBusy(submitter, run) : run());
});
