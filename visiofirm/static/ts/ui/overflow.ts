/** Room beside what is picked, for the ring of the focus. */
const ROOM = 5;

/**
 * Scroll a strip to what is picked in it: the selected object's class before
 * the one in hand, or the open tab. Not `scrollIntoView`, which scrolls the page as well.
 */
export function showPicked(strip: HTMLElement): void {
    const picked = strip.querySelector('.highlighted') ?? strip.querySelector('.selected, .is-active');
    if (!picked) return;
    const [frame, box] = [strip.getBoundingClientRect(), picked.getBoundingClientRect()];
    strip.scrollLeft += Math.min(box.left - ROOM - frame.left, 0) || Math.max(box.right + ROOM - frame.right, 0);
    strip.scrollTop += Math.min(box.top - ROOM - frame.top, 0) || Math.max(box.bottom + ROOM - frame.bottom, 0);
}

/**
 * Say where a strip that scrolls has more: it is marked `is-more-left`,
 * `is-more-right`, `is-more-up` or `is-more-down`, and fades out on that side
 * (theme.css). A mouse wheel scrolls one that lies across the page, and what is
 * picked stays in view when the strip takes another size.
 */
export function showOverflow(strip: HTMLElement): void {
    const update = (): void => {
        const { scrollLeft, scrollTop, clientWidth, clientHeight, scrollWidth, scrollHeight } = strip;
        strip.classList.toggle('is-more-left', scrollLeft > 1);
        strip.classList.toggle('is-more-right', scrollLeft + clientWidth < scrollWidth - 1);
        strip.classList.toggle('is-more-up', scrollTop > 1);
        strip.classList.toggle('is-more-down', scrollTop + clientHeight < scrollHeight - 1);
    };
    strip.addEventListener('scroll', update, { passive: true });
    strip.addEventListener('wheel', (event) => {
        if (strip.scrollWidth <= strip.clientWidth || !event.deltaY || event.ctrlKey) return;
        event.preventDefault();
        strip.scrollLeft += event.deltaY;
    }, { passive: false });
    new ResizeObserver(() => {
        showPicked(strip);
        update();
    }).observe(strip);
    new MutationObserver(update).observe(strip, { childList: true, subtree: true, attributeFilter: ['hidden'] });
    update();
}
