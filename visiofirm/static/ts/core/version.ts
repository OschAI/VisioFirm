/**
 * The server's version, which every answer names: an upgrade leaves the pages
 * that are open as they were, scripts included, and those may ask for what is
 * no longer there.
 *
 * While an upgrade rolls over several servers, old and new ones answer in
 * turn, also a page that was just reloaded. So the tab remembers between which
 * two versions it told, whichever of them the page is of.
 */

const TOLD = 'vf:versions-told';

let isTold = false;
let tell: (() => void) | null = null;

/** Who says that the server is of another version now. Called once, whatever else is asked. */
export function onUpdate(says: () => void): void {
    tell = says;
}

/** Whether a browser may keep an answer: then it names the version that gave it, which may have been long ago. */
const isKept = (answer: Response): boolean => /max-age=[1-9]/.test(answer.headers.get('Cache-Control') ?? '');

/** Look at the version that an answer names. */
export function compareVersion(answer: Response): void {
    if (isTold || !tell || isKept(answer)) return;
    const now = answer.headers.get('X-VisioFirm-Version');
    const { version } = document.documentElement.dataset;
    if (!version || !now || now === version) return;
    const between = [version, now].sort().join(' ');
    if (sessionStorage.getItem(TOLD) === between) return;
    sessionStorage.setItem(TOLD, between);
    isTold = true;
    tell();
}
