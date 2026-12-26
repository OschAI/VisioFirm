/** What every page has, signed in or not: no stray page zoom, the tooltips, and the message a redirect carries. */
import '../core/noBrowserZoom.js';
import '../ui/tooltip.js';
import { loadPart } from '../core/loadPart.js';

if (new URLSearchParams(location.search).has('flash')) {
    // Without it the page works, and only a message is missed.
    void loadPart(() => import('../ui/flashNote.js')).catch((): void => undefined);
}
