/**
 * Runs a guided tour: the page darkens, one control stays lit, and a bubble
 * beside it says what it is for. driver.js finds the place of the bubble; the
 * words are in steps.ts, and the controls are found by their data-tour name.
 */
import { driver, type PopoverDOM } from 'driver.js';
import { h, query, queryAll, requireId } from '../core/dom.js';
import { preferences, savePreferences } from '../core/preferences.js';
import { onDid, openView, type View } from '../core/tourHooks.js';
import { openSample } from './sample.js';
import { TOURS, type Step, type TourName } from './steps.js';

/** The control a step is about, if it is on screen: a page may hold several, one of them shown. */
const targetOf = (step: Step): HTMLElement | undefined =>
    queryAll(`[data-tour="${step.target}"]`).find((element) => element.checkVisibility({ visibilityProperty: true }));

/** The same for driver.js, which passes a step over when there is none; its types leave that answer out. */
function elementOf(step: Step): HTMLElement;
function elementOf(step: Step): HTMLElement | undefined {
    return targetOf(step);
}

/** "2 of 5", counting only the steps this page can show now. */
function progress(steps: readonly Step[], current: Step): string {
    const shown = steps.filter((step) => step === current || targetOf(step));
    return `${shown.indexOf(current) + 1} of ${shown.length}`;
}

/** What the header says of the page: a project that is not the sample, one the person can only look at. */
const page = requireId('vf-tutorial').dataset;
const own = page.own !== undefined;
const canChange = page.lookOnly === undefined;

/** The tour as it goes on this page: only what the person can do, and nothing urged in their own project. */
const stepsFor = (steps: readonly Step[]): Step[] => steps
    .filter((step) => canChange || !step.changes)
    .map((step) => (own && step.own ? { ...step, text: step.own, until: undefined } : step));

/** What the bubble says beyond the library's own: Skip in words, the hint of a hands-on step, the sample. */
function finish(bubble: PopoverDOM, step: Step, count: string, first: boolean): void {
    bubble.progress.textContent = count;
    bubble.closeButton.textContent = 'Skip';
    bubble.footerButtons.prepend(bubble.closeButton);
    if (step.until) {
        bubble.description.append(h('span', { class: 'vf-tour__try' }, `Try it now, or press ${bubble.nextButton.textContent}.${own && step.changes && step.until !== 'click' ? ' What you do is kept.' : ''}`));
    }
    const warn = first && own && canChange;
    if (warn) {
        bubble.description.append(h('span', { class: 'vf-tour__own' },
            'This is your own project: what you do here is kept. The sample project is there to practise on.'));
    }
    if (warn || (step.offersSample && document.querySelector('[data-can-create]'))) {
        const open = h('button', { type: 'button', class: 'vf-btn vf-btn--sm vf-tour__sample' }, 'Try a sample project');
        open.addEventListener('click', () => void openSample(open));
        bubble.description.after(open);
    }
}

/** The library marks every target as a button that opens the bubble, which a picture or a list is not. */
function unmark(target: Element | undefined): void {
    if (target?.getAttribute('aria-controls') !== 'driver-popover-content') return;
    for (const mark of ['aria-haspopup', 'aria-expanded', 'aria-controls']) target.removeAttribute(mark);
}

/** The focus goes back to what started the tour, or to the Tutorial button when that is gone (the offer's card). */
function returnFocus(from: Element): void {
    // A person who ended the tour in the page keeps their place in it.
    if (document.activeElement !== document.body) return;
    const back = from !== document.body && from.isConnected ? from : query('[data-tour="tutorial"]');
    if (back instanceof HTMLElement) back.focus();
}

/** Whether a key was pressed in a dialog over the page, whose Esc is not the tour's. */
const inDialog = (event: Event): boolean => event.target instanceof Element
    && event.target.closest('dialog, [aria-modal="true"]') !== null;

function remember(name: TourName): void {
    const seen = preferences.tours_seen;
    if (seen.includes(name) && !preferences.offer_tour) return;
    // Not worth a word when it fails: the tour is only not ticked in the menu.
    savePreferences({ offer_tour: false, tours_seen: [...new Set([...seen, name])] }).catch((): void => undefined);
}

/** How long a tour waits for its page to stand still. */
const SETTLE_MS = 2000;
const moving = (): Animation[] => document.getAnimations().filter((animation) => animation instanceof CSSTransition);

/** Bring the view a tour is about on screen, and wait until it stands still: a part may start to move after another. */
async function show(view: View): Promise<void> {
    await openView(view);
    const late = new Promise((resolve) => { setTimeout(resolve, SETTLE_MS); });
    const until = performance.now() + SETTLE_MS;
    for (let now = moving(); now.length && performance.now() < until; now = moving()) {
        await Promise.race([Promise.allSettled(now.map((animation) => animation.finished)), late]);
    }
}

export async function startTour(name: TourName): Promise<void> {
    const { view } = TOURS[name];
    const steps = stepsFor(TOURS[name].steps);
    const from = document.activeElement ?? document.body;
    if (view) await show(view);
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const over = new AbortController();
    let escaped = false;
    window.addEventListener('keydown', (event) => { escaped = inDialog(event); }, { capture: true, signal: over.signal });
    // A control that is hidden during its step, such as in a closed menu: the tour goes on without it.
    const watch = new ResizeObserver(([{ target }]) => {
        if (target.isConnected && !target.checkVisibility({ visibilityProperty: true })) guide.moveNext();
    });
    const guide = driver({
        animate: !calm,
        smoothScroll: !calm,
        duration: 250,
        // A click beside the light is a slip, not a wish to leave.
        overlayClickBehavior: 'none',
        overlayColor: 'var(--vf-ink)',
        overlayOpacity: 0.62,
        stageRadius: 8,
        skipMissingElement: true,
        // One that is taken out has a moment to be drawn again, as the picture grid does.
        waitForRemovedElement: 2000,
        onElementMissing: () => guide.moveNext(),
        showProgress: true,
        popoverClass: 'vf-tour',
        prevBtnText: 'Back',
        closeBtnLabel: 'Skip the tour',
        steps: steps.map((step) => ({
            element: () => elementOf(step),
            // Where nothing is to be done, a click would lead away from the tour.
            disableActiveInteraction: !step.until,
            advanceOn: step.until === 'click' ? 'click' : false,
            popover: { title: step.title, description: step.text },
        })),
        onPopoverRender: (bubble, { index }) => {
            // Without one it is no step of a tour.
            if (index === undefined) return;
            finish(bubble, steps[index], progress(steps, steps[index]), steps.slice(0, index).every((step) => !targetOf(step)));
        },
        onHighlighted: (target) => {
            unmark(target);
            if (target) watch.observe(target);
        },
        onDeselected: (target) => { if (target) watch.unobserve(target); },
        onDestroyStarted: (_target, _step, { reason }) => {
            if (reason !== 'escape' || !escaped) guide.destroy();
        },
        onDestroyed: () => {
            forget();
            watch.disconnect();
            over.abort();
            returnFocus(from);
        },
    });
    const forget = onDid((deed) => {
        const at = guide.getActiveIndex();
        if (at !== undefined && steps[at].until === deed) guide.advance();
    });
    guide.drive();
    remember(name);
}
