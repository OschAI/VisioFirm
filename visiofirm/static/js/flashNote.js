/**
 * The message a redirect carries (`?flash=success&message=…`, after signing
 * in, deleting a project…), shown as a note in the activity tray. It leaves
 * the address once shown, so a reload does not show it again.
 */
import { notify } from './ui/tray.js';
const TONES = { success: 'ok', error: 'error' };
const url = new URL(location.href);
const kind = url.searchParams.get('flash');
const message = url.searchParams.get('message');
if (kind && message)
    notify({ tone: TONES[kind] ?? 'info', title: message });
url.searchParams.delete('flash');
url.searchParams.delete('message');
history.replaceState(history.state, '', url);
//# sourceMappingURL=flashNote.js.map