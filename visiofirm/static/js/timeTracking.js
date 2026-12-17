import { api } from './api.js';
/**
 * Active time per image visit, reported to `annotation_time`.
 *
 * The timer counts wall time while the person is interacting with the page
 * (pointer, keyboard, wheel, typing). A gap above a minute without activity
 * is idle and is not counted; the visit is flushed when the image changes,
 * when the browser returns to the grid, and when the page is hidden or closed.
 */
const IDLE_MS = 60_000;
const FLUSH_EVERY_S = 15;
const TICK_MS = 1000;
let project = '';
let current = null;
let active = 0;
let lastActivity = Date.now();
let lastTick = Date.now();
let timer = 0;
let started = false;
function addElapsed() {
    const now = Date.now();
    const delta = Math.max(0, (now - lastTick) / 1000);
    lastTick = now;
    if (current && now - lastActivity <= IDLE_MS)
        active += delta;
}
function flush(keepalive) {
    if (!current || !project)
        return;
    addElapsed();
    const filename = current;
    const seconds = Math.round(active * 100) / 100;
    active = 0;
    if (seconds < 0.1)
        return;
    void api.images.logTime(project, filename, seconds, keepalive).catch(() => {
        // Counting time must never disturb annotating; the next visit still reports.
    });
}
function touch() {
    lastActivity = Date.now();
}
function tick() {
    addElapsed();
    if (current && active >= FLUSH_EVERY_S)
        flush(false);
}
/** Begin a visit on an image; the previous visit, if any, is flushed first. */
export function startVisit(filename) {
    flush(false);
    current = filename;
    active = 0;
    lastTick = Date.now();
    lastActivity = Date.now();
}
/** Leave the editor: flush the visit and stop counting until the next image opens. */
export function stopVisit() {
    flush(false);
    current = null;
    active = 0;
}
/** Install the activity listeners and the timer, once per page. */
export function initTimeTracking(projectName) {
    project = projectName;
    if (started)
        return;
    started = true;
    for (const event of ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart', 'input']) {
        document.addEventListener(event, touch, { passive: true, capture: true });
    }
    timer = window.setInterval(tick, TICK_MS);
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') {
            flush(true);
            window.clearInterval(timer);
            timer = 0;
        }
        else {
            lastActivity = Date.now();
            lastTick = Date.now();
            if (!timer)
                timer = window.setInterval(tick, TICK_MS);
        }
    });
    window.addEventListener('pagehide', () => {
        flush(true);
        window.clearInterval(timer);
        timer = 0;
    });
}
//# sourceMappingURL=timeTracking.js.map