/**
 * Workspace emblems: an uploaded logo, or a geometric mark drawn from the slug.
 *
 * The mark is a 3 by 3 grid mirrored about its middle column, each cell one
 * of a few flat shapes (quarter discs, half discs, triangles, squares, dots)
 * in one of VisioFirm's colour pairs. The same slug always draws the same
 * mark, two slugs rarely draw alike, and a symmetric mark reads as a sign
 * rather than noise at 24 pixels. A personal workspace's mark is round, an
 * organisation's square, so the two kinds are told apart at a glance.
 */

import type { Organisation } from '../core/types.js';

const SVG = 'http://www.w3.org/2000/svg';

/** Background and ink, from the brand's blue outwards; each pair passes WCAG AA for large shapes. */
const PALETTE: ReadonlyArray<readonly [string, string]> = [
    ['#1d4ed8', '#bfdbfe'],
    ['#0f766e', '#99f6e4'],
    ['#b45309', '#fde68a'],
    ['#6d28d9', '#ddd6fe'],
    ['#be123c', '#fecdd3'],
    ['#0f172a', '#93c5fd'],
    ['#15803d', '#bbf7d0'],
    ['#0369a1', '#bae6fd'],
];

/** The cell kinds that look the same mirrored: square, triangle, half disc, dot, empty. */
const SYMMETRIC = [0, 3, 4, 5, 6];

/** FNV-1a: a stable 32-bit hash, so a slug's mark never changes between releases. */
function hash(text: string): number {
    let value = 0x811c9dc5;
    for (let i = 0; i < text.length; i++) {
        value ^= text.charCodeAt(i);
        value = Math.imul(value, 0x01000193) >>> 0;
    }
    return value;
}

/** One cell's shape as SVG path data, in a 10 by 10 cell at (x, y); ``mirror`` flips it left to right. */
function cell(kind: number, x: number, y: number, mirror: boolean): string {
    const flip = (dx: number): number => x + (mirror ? 10 - dx : dx);
    switch (kind) {
        case 0: return `M${flip(0)} ${y}H${flip(10)}V${y + 10}H${flip(0)}Z`;
        case 1: return `M${flip(0)} ${y + 10}A10 10 0 0 ${mirror ? 0 : 1} ${flip(10)} ${y}V${y + 10}Z`;
        case 2: return `M${flip(0)} ${y}A10 10 0 0 ${mirror ? 1 : 0} ${flip(10)} ${y + 10}H${flip(0)}Z`;
        case 3: return `M${flip(0)} ${y + 10}L${flip(5)} ${y}L${flip(10)} ${y + 10}Z`;
        case 4: return `M${flip(0)} ${y + 5}A5 5 0 0 ${mirror ? 0 : 1} ${flip(10)} ${y + 5}Z`;
        case 5: return `M${flip(2)} ${y + 5}A3 3 0 1 0 ${flip(8)} ${y + 5}A3 3 0 1 0 ${flip(2)} ${y + 5}Z`;
        default: return '';
    }
}

export function emblemSvg(slug: string, personal: boolean): SVGSVGElement {
    const seed = hash(slug);
    const [background, ink] = PALETTE[seed % PALETTE.length];
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', '0 0 36 36');
    svg.setAttribute('aria-hidden', 'true');
    const backdrop = document.createElementNS(SVG, 'rect');
    backdrop.setAttribute('width', '36');
    backdrop.setAttribute('height', '36');
    backdrop.setAttribute('rx', personal ? '18' : '8');
    backdrop.setAttribute('fill', background);
    svg.append(backdrop);
    // Drawn from what the palette left of the hash: the left column from all
    // seven kinds (the seventh is empty), mirrored into the right one, and the
    // middle column from the kinds that are already symmetric.
    let bits = Math.floor(seed / PALETTE.length);
    const parts: string[] = [];
    for (let row = 0; row < 3; row++) {
        const y = 3 + row * 10;
        const side = bits % 7;
        bits = Math.floor(bits / 7);
        const middle = SYMMETRIC[bits % SYMMETRIC.length];
        bits = Math.floor(bits / SYMMETRIC.length);
        parts.push(cell(side, 3, y, false), cell(middle, 13, y, false), cell(side, 23, y, true));
    }
    const marks = document.createElementNS(SVG, 'path');
    marks.setAttribute('d', parts.join(''));
    marks.setAttribute('fill', ink);
    svg.append(marks);
    return svg;
}

/** The emblem for one workspace: its logo when it has one, else its mark. */
export function emblem(slug: string, options: { personal?: boolean; logo?: string | null; tip?: string } = {}): HTMLElement {
    const holder = document.createElement('span');
    holder.className = `vf-emblem${options.personal ? ' vf-emblem--personal' : ''}`;
    if (options.tip) holder.dataset.tip = options.tip;
    if (options.logo) {
        const image = document.createElement('img');
        image.src = options.logo;
        image.alt = '';
        holder.append(image);
    } else {
        holder.append(emblemSvg(slug, Boolean(options.personal)));
    }
    return holder;
}

/** Fill every ``[data-emblem]`` placeholder a server-rendered page left. */
export function paintEmblems(root: ParentNode = document): void {
    for (const placeholder of root.querySelectorAll<HTMLElement>('[data-emblem]:not(.vf-emblem)')) {
        placeholder.replaceWith(emblem(placeholder.dataset.emblem ?? '', {
            personal: placeholder.dataset.personal !== undefined,
            logo: placeholder.dataset.logo || null,
            tip: placeholder.dataset.tip,
        }));
    }
}

/** A workspace's emblem: its logo or generated mark, or the account's own for a personal one. */
export function workspaceEmblem(org: Organisation, username: string): HTMLElement {
    return emblem(org.personal ? username : org.slug, { personal: org.personal, logo: org.logo_url });
}
