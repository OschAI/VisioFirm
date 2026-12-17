/** Scroll a strip to what is picked in it: the selected object's class before the one in hand, or the open tab. */
export function showPicked(strip) {
    (strip.querySelector('.highlighted') ?? strip.querySelector('.selected, .is-active'))
        ?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}
/**
 * Say where a strip that scrolls has more: it is marked `is-more-left`,
 * `is-more-right`, `is-more-up` or `is-more-down`, and fades out on that side
 * (theme.css). A mouse wheel scrolls one that lies across the page, and what is
 * picked stays in view when the strip takes another size.
 */
export function showOverflow(strip) {
    const update = () => {
        const { scrollLeft, scrollTop, clientWidth, clientHeight, scrollWidth, scrollHeight } = strip;
        strip.classList.toggle('is-more-left', scrollLeft > 1);
        strip.classList.toggle('is-more-right', scrollLeft + clientWidth < scrollWidth - 1);
        strip.classList.toggle('is-more-up', scrollTop > 1);
        strip.classList.toggle('is-more-down', scrollTop + clientHeight < scrollHeight - 1);
    };
    strip.addEventListener('scroll', update, { passive: true });
    strip.addEventListener('wheel', (event) => {
        if (strip.scrollWidth <= strip.clientWidth || !event.deltaY || event.ctrlKey)
            return;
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
//# sourceMappingURL=overflow.js.map