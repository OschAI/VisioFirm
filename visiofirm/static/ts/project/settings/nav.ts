/** The menu beside the settings marks the section that is read: the one chosen while it is in view, else the one at the top. */
import { queryAll, requireQuery } from '../../core/dom.js';

/** From how far down a section counts as the one at the top, in pixels. */
const TOP = 120;

function mark(links: ReadonlyMap<HTMLAnchorElement, HTMLElement>): void {
    const sections = [...links].map(([link, section]) => ({ link, top: section.getBoundingClientRect().top }));
    const chosen = sections.find(({ link, top }) => link.hash === location.hash && top >= 0 && top < innerHeight - TOP);
    const current = chosen ?? sections.filter(({ top }) => top <= TOP).at(-1) ?? sections[0];
    for (const { link } of sections) {
        link.classList.toggle('is-active', link === current.link);
        if (link === current.link) link.setAttribute('aria-current', 'true');
        else link.removeAttribute('aria-current');
    }
}

export function initNav(): void {
    const links = new Map(queryAll<HTMLAnchorElement>('a[href^="#"]', requireQuery('.vf-settings-nav')).flatMap((link) => {
        const section = document.getElementById(link.hash.slice(1));
        return section ? [[link, section] as const] : [];
    }));
    const follow = (): void => { mark(links); };
    // Whatever scrolls, also a part of the page.
    document.addEventListener('scroll', follow, { capture: true, passive: true });
    window.addEventListener('hashchange', follow);
    follow();
}
