/**
 * A date range: presets (today, the last 7, 14 or 30 days, this month) and a
 * month calendar for any other span. For the audit log, incidents, usage and
 * the data manager's "updated between" filter.
 *
 * The calendar is the WAI-ARIA date grid: arrows move by a day or a week,
 * Page Up and Down by a month, Home and End to the week's ends, Enter picks.
 * The first pick starts the range, the second ends it.
 *
 *     toolbar.append(dateRange({ label: 'When', onChange: ({ from, to }) => load(from, to) }));
 */
import { h } from '../core/dom.js';
import { placeNear, uid } from '../core/place.js';

export interface DateSpan {
    /** The first day, at local midnight. */
    from: Date;
    /** The last day, included, at local midnight. */
    to: Date;
}

export interface DateRangeOptions {
    label: string;
    value?: DateSpan;
    /** No day after this one can be picked; today by default. */
    latest?: Date;
    onChange: (span: DateSpan) => void;
}

const WEEKDAYS = ['M', 'T', 'W', 'T', 'F', 'S', 'S'];

const midnight = (date: Date): Date => new Date(date.getFullYear(), date.getMonth(), date.getDate());
const addDays = (date: Date, days: number): Date => new Date(date.getFullYear(), date.getMonth(), date.getDate() + days);
const sameDay = (a: Date, b: Date): boolean => a.getTime() === b.getTime();
const dayName = (date: Date): string => date.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });

interface Preset {
    label: string;
    span: (today: Date) => DateSpan;
}

const PRESETS: Preset[] = [
    { label: 'Today', span: (today) => ({ from: today, to: today }) },
    { label: 'Last 7 days', span: (today) => ({ from: addDays(today, -6), to: today }) },
    { label: 'Last 14 days', span: (today) => ({ from: addDays(today, -13), to: today }) },
    { label: 'Last 30 days', span: (today) => ({ from: addDays(today, -29), to: today }) },
    { label: 'This month', span: (today) => ({ from: new Date(today.getFullYear(), today.getMonth(), 1), to: today }) },
];

/** What the button says about a span: a preset's name, or its two days. */
export function describeSpan(span: DateSpan, today = midnight(new Date())): string {
    const preset = PRESETS.find((p) => {
        const s = p.span(today);
        return sameDay(s.from, span.from) && sameDay(s.to, span.to);
    });
    if (preset) return preset.label;
    return sameDay(span.from, span.to) ? dayName(span.from) : `${dayName(span.from)} – ${dayName(span.to)}`;
}

export function dateRange(options: DateRangeOptions): HTMLElement {
    const today = midnight(new Date());
    const latest = midnight(options.latest ?? today);
    let span: DateSpan = options.value ?? PRESETS[1].span(today);
    let anchor: Date | null = null;
    let focused = span.to;
    let shown = new Date(focused.getFullYear(), focused.getMonth(), 1);

    const panelId = uid('vf-date');
    const titleId = uid('vf-date-title');
    const text = h('span', { class: 'vf-sel__value' });
    const trigger = h('button', {
        type: 'button', class: 'vf-sel__btn', 'aria-haspopup': 'dialog', 'aria-expanded': 'false',
        popovertarget: panelId,
    }, h('i', { class: 'far fa-calendar', 'aria-hidden': 'true' }),
    // Named "Range: Last 7 days", so the name holds the words on screen.
    h('span', { class: 'vf-sr-only' }, `${options.label}: `), text,
    h('i', { class: 'fas fa-chevron-down vf-sel__chev', 'aria-hidden': 'true' }));
    const title = h('span', { id: titleId, 'aria-live': 'polite' });
    const grid = h('table', { class: 'vf-date__grid', role: 'grid', 'aria-labelledby': titleId });
    const presets = PRESETS.map((preset) => h('button', {
        type: 'button', 'aria-pressed': 'false',
        onclick: () => commit(preset.span(today)),
    }, preset.label));
    const panel = h('div', { class: 'vf-float vf-date__pop', id: panelId, role: 'dialog', 'aria-label': options.label },
        h('div', { class: 'vf-date__presets' }, ...presets),
        h('div', {},
            h('div', { class: 'vf-date__head' },
                h('button', { type: 'button', 'aria-label': 'Previous month', onclick: () => month(-1) }, '‹'),
                title,
                h('button', { type: 'button', 'aria-label': 'Next month', onclick: () => month(1) }, '›')),
            grid));
    panel.popover = 'auto';

    function commit(next: DateSpan): void {
        span = next;
        anchor = null;
        focused = next.to;
        renderButton();
        panel.hidePopover();
        trigger.focus();
        options.onChange(span);
    }

    function renderButton(): void {
        text.textContent = describeSpan(span, today);
        presets.forEach((button, i) => {
            const s = PRESETS[i].span(today);
            button.setAttribute('aria-pressed', String(sameDay(s.from, span.from) && sameDay(s.to, span.to)));
        });
    }

    function month(step: number): void {
        shown = new Date(shown.getFullYear(), shown.getMonth() + step, 1);
        focused = new Date(shown.getFullYear(), shown.getMonth(), Math.min(focused.getDate(), 28));
        renderGrid(false);
    }

    function pick(day: Date): void {
        if (day > latest) return;
        if (!anchor) {
            anchor = day;
            span = { from: day, to: day };
            focused = day;
            renderGrid(true);
            return;
        }
        commit(day < anchor ? { from: day, to: anchor } : { from: anchor, to: day });
    }

    function renderGrid(focus: boolean): void {
        title.textContent = shown.toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
        // Weeks start on Monday; the grid shows whole weeks around the month.
        const first = addDays(shown, -((shown.getDay() + 6) % 7));
        const rows: HTMLTableRowElement[] = [];
        for (let week = 0; week < 6; week++) {
            const cells: HTMLTableCellElement[] = [];
            for (let weekday = 0; weekday < 7; weekday++) {
                const day = addDays(first, week * 7 + weekday);
                const inSpan = day >= span.from && day <= span.to;
                const cell = h('td', {
                    role: 'gridcell',
                    tabindex: sameDay(day, focused) ? '0' : '-1',
                    'aria-selected': String(inSpan),
                    'aria-label': dayName(day),
                    'aria-disabled': day > latest ? 'true' : false,
                }, String(day.getDate()));
                cell.classList.toggle('is-out', day.getMonth() !== shown.getMonth());
                cell.classList.toggle('is-in', inSpan);
                cell.classList.toggle('is-edge', sameDay(day, span.from) || sameDay(day, span.to));
                cell.classList.toggle('is-today', sameDay(day, today));
                cell.addEventListener('click', () => pick(day));
                cell.dataset.day = String(day.getTime());
                cells.push(cell);
            }
            rows.push(h('tr', {}, ...cells));
        }
        grid.replaceChildren(
            h('thead', {}, h('tr', {}, ...WEEKDAYS.map((d) => h('th', { scope: 'col', 'aria-hidden': 'true' }, d)))),
            h('tbody', {}, ...rows));
        if (focus) grid.querySelector<HTMLElement>('td[tabindex="0"]')?.focus();
    }

    grid.addEventListener('keydown', (event) => {
        const moves: Record<string, () => Date> = {
            ArrowLeft: () => addDays(focused, -1),
            ArrowRight: () => addDays(focused, 1),
            ArrowUp: () => addDays(focused, -7),
            ArrowDown: () => addDays(focused, 7),
            Home: () => addDays(focused, -((focused.getDay() + 6) % 7)),
            End: () => addDays(focused, 6 - ((focused.getDay() + 6) % 7)),
            PageUp: () => new Date(focused.getFullYear(), focused.getMonth() - 1, focused.getDate()),
            PageDown: () => new Date(focused.getFullYear(), focused.getMonth() + 1, focused.getDate()),
        };
        if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            pick(focused);
            return;
        }
        const move = moves[event.key];
        if (!move) return;
        event.preventDefault();
        focused = move();
        shown = new Date(focused.getFullYear(), focused.getMonth(), 1);
        renderGrid(true);
    });

    panel.addEventListener('toggle', (event) => {
        const open = (event as ToggleEvent).newState === 'open';
        trigger.setAttribute('aria-expanded', String(open));
        if (!open) {
            anchor = null;
            return;
        }
        focused = span.to;
        shown = new Date(focused.getFullYear(), focused.getMonth(), 1);
        renderGrid(false);
        placeNear(panel, trigger, 'bottom', 6, 'start');
        const preset = presets.find((b) => b.getAttribute('aria-pressed') === 'true');
        (preset ?? grid.querySelector<HTMLElement>('td[tabindex="0"]'))?.focus();
    });

    renderButton();
    return h('div', { class: 'vf-date' }, trigger, panel);
}

