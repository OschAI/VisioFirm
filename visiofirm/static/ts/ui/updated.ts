/** The note on a page of another version than the server. It reloads nothing by itself: there may be work not saved. */
import { onUpdate } from '../core/version.js';
import { notify } from './tray.js';

onUpdate(() => {
    notify({
        tone: 'info', title: 'VisioFirm was updated: reload', stays: true,
        body: 'This page and the server are of different versions. What you have not saved is kept until you reload: save it first.',
        // It stays when the page asks about unsaved work and the person goes back to it.
        actions: [{ label: 'Reload', primary: true, icon: 'fa-rotate-right', keep: true, run: () => location.reload() }],
    });
});
