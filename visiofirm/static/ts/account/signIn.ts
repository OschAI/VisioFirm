/** The sign-in page: a passkey instead of the password, where the browser has them. */
import { passkeysSupported, signInWithPasskey } from './credentials.js';
import { requireId } from '../core/dom.js';

const button = requireId<HTMLButtonElement>('passkey-sign-in');
const error = requireId('passkey-error');
button.hidden = !passkeysSupported();
button.addEventListener('click', async () => {
    error.hidden = true;
    try {
        location.assign(await signInWithPasskey(button.dataset.next ?? ''));
    } catch (failure) {
        if (failure instanceof DOMException && failure.name === 'NotAllowedError') return;  // the prompt was closed
        error.textContent = failure instanceof Error ? failure.message : String(failure);
        error.hidden = false;
    }
});
