/**
 * VisioFirm's select, drawn over a native `<select>` that stays in the page.
 *
 * The native element keeps the value, so forms, `change` listeners and tests
 * (Playwright's `selectOption`) work as before; this adds the WAI-ARIA
 * select-only combobox on top: a button and a listbox in the top layer, with
 * arrow keys, Home/End, type-ahead, a filter field above eight options,
 * option groups, descriptions, and disabled options that say why:
 *
 *     <select class="vf-select">
 *       <optgroup label="Zero-shot">
 *         <option value="tiny" data-desc="172 M · cached">Grounding DINO tiny</option>
 *         <option value="rtdetr" disabled data-reason="needs CUDA">RT-DETR</option>
 *
 * `<select multiple>` becomes chips with a field to filter and add.
 * Code that sets `select.value` calls `refreshSelect(select)` afterwards; a
 * change to the options themselves is noticed on its own.
 */
import { h } from '../dom.js';
import { placeNear, uid } from './place.js';
import { keyCaps } from './keyCaps.js';
const SEARCH_ABOVE = 8;
const TYPEAHEAD_MS = 600;
const enhanced = new WeakMap();
/** Make every `select.vf-select` under `root` a VisioFirm select. */
export function initSelects(root = document) {
    root.querySelectorAll('select.vf-select').forEach((select) => enhanceSelect(select));
}
/** Show the native select's current value again, after code assigned it. */
export function refreshSelect(select) {
    enhanced.get(select)?.render();
}
const label = (option) => option.label || option.text;
/** The ids of the select's labels, which name the control that replaces it. */
function labelIds(select) {
    return Array.from(select.labels ?? []).map((element) => {
        element.id ||= uid('vf-sel-label');
        return element.id;
    }).join(' ');
}
export function enhanceSelect(select) {
    if (enhanced.has(select))
        return;
    const multiple = select.multiple;
    const listId = uid('vf-sel-list');
    const wrap = h('div', { class: `vf-sel ${select.dataset.size === 'sm' ? 'vf-sel--sm' : ''}`.trim() });
    select.before(wrap);
    wrap.append(select);
    select.classList.add('vf-sel__native');
    select.tabIndex = -1;
    select.setAttribute('aria-hidden', 'true');
    // ----------------------------------------------------------- the trigger
    const value = h('span', { class: 'vf-sel__value' });
    const note = h('small');
    const chips = h('span', { class: 'vf-chipsel__chips' });
    const field = h('input', {
        type: 'text', autocomplete: 'off', placeholder: select.dataset.placeholder ?? 'Filter…',
        'aria-autocomplete': 'list',
    });
    const trigger = multiple
        ? field
        : h('button', { type: 'button', class: 'vf-sel__btn' }, value, note, h('i', { class: 'fas fa-chevron-down vf-sel__chev', 'aria-hidden': 'true' }));
    trigger.id = uid('vf-sel');
    trigger.setAttribute('role', 'combobox');
    trigger.setAttribute('aria-haspopup', 'listbox');
    trigger.setAttribute('aria-expanded', 'false');
    trigger.setAttribute('aria-controls', listId);
    const by = labelIds(select);
    if (by)
        trigger.setAttribute('aria-labelledby', by);
    else
        trigger.setAttribute('aria-label', select.getAttribute('aria-label') ?? select.name);
    if (multiple) {
        wrap.append(h('div', { class: 'vf-chipsel', onclick: () => field.focus() }, chips, field));
    }
    else {
        wrap.append(trigger);
    }
    // -------------------------------------------------------------- the list
    const list = h('ul', { class: 'vf-sel__list', id: listId, role: 'listbox' });
    if (multiple)
        list.setAttribute('aria-multiselectable', 'true');
    list.setAttribute('aria-labelledby', by || trigger.id);
    const searchInput = h('input', {
        type: 'text', autocomplete: 'off', placeholder: 'Filter', role: 'combobox',
        'aria-controls': listId, 'aria-expanded': 'true', 'aria-autocomplete': 'list', 'aria-label': 'Filter the options',
    });
    const search = h('div', { class: 'vf-sel__search' }, h('i', { class: 'fas fa-magnifying-glass', 'aria-hidden': 'true' }), searchInput, keyCaps('esc', { hidden: true }));
    const empty = h('div', { class: 'vf-sel__empty', role: 'status' });
    const pop = h('div', { class: 'vf-float vf-sel__pop' }, search, list, empty, h('div', { class: 'vf-sel__foot', 'aria-hidden': 'true' }, '↑ ↓ move', '↵ choose', 'type to filter'));
    pop.popover = 'manual';
    wrap.append(pop);
    let rows = [];
    let active = -1;
    let typed = '';
    let typedAt = 0;
    const isOpen = () => pop.matches(':popover-open');
    const keyTarget = () => (!multiple && !search.hidden ? searchInput : trigger);
    const visible = () => rows.filter(({ row, option }) => !row.hidden && !option.disabled);
    function buildList() {
        rows = [];
        const optionRow = (option) => {
            const reason = option.disabled ? option.dataset.reason : option.dataset.desc;
            const row = h('li', { class: 'vf-opt', role: 'option', id: uid('vf-opt') }, h('i', { class: 'fas fa-check vf-opt__tick', 'aria-hidden': 'true' }), h('span', {}, label(option)), reason ? h('small', {}, reason) : null);
            if (option.disabled)
                row.setAttribute('aria-disabled', 'true');
            row.addEventListener('pointerdown', (event) => event.preventDefault());
            row.addEventListener('click', () => choose(option));
            row.addEventListener('pointermove', () => setActive(rows.findIndex((r) => r.row === row)));
            rows.push({ option, row });
            return row;
        };
        list.replaceChildren(...Array.from(select.children).flatMap((child) => {
            if (child instanceof HTMLOptionElement)
                return [optionRow(child)];
            if (!(child instanceof HTMLOptGroupElement))
                return [];
            const headId = uid('vf-sel-group');
            return [h('li', { role: 'presentation' }, h('ul', { role: 'group', 'aria-labelledby': headId }, h('li', { class: 'vf-sel__grp', id: headId, role: 'presentation' }, child.label), ...Array.from(child.children)
                    .filter((option) => option instanceof HTMLOptionElement)
                    .map(optionRow)))];
        }));
        search.hidden = multiple || rows.length <= SEARCH_ABOVE;
    }
    function render() {
        const chosen = Array.from(select.selectedOptions);
        if (multiple) {
            chips.replaceChildren(...chosen.map((option) => h('span', { class: 'vf-chipsel__chip' }, label(option), h('button', {
                type: 'button', 'aria-label': `Remove ${label(option)}`, tabindex: '-1',
                onclick: (event) => { event.stopPropagation(); choose(option); },
            }, '×'))));
        }
        else {
            const option = chosen[0];
            value.textContent = option ? label(option) : '';
            note.textContent = option?.dataset.desc ? `· ${option.dataset.desc}` : '';
            trigger.disabled = select.disabled;
        }
        for (const { option, row } of rows)
            row.setAttribute('aria-selected', String(option.selected));
    }
    function setActive(index) {
        active = index;
        rows.forEach(({ row }, i) => row.classList.toggle('is-active', i === index));
        const row = rows[index]?.row;
        if (row) {
            keyTarget().setAttribute('aria-activedescendant', row.id);
            row.scrollIntoView({ block: 'nearest' });
        }
        else {
            keyTarget().removeAttribute('aria-activedescendant');
        }
    }
    function move(step) {
        const usable = visible();
        if (!usable.length)
            return;
        const at = usable.findIndex((r) => rows.indexOf(r) === active);
        const next = step === 'first' ? 0 : step === 'last' ? usable.length - 1
            : Math.max(0, Math.min(usable.length - 1, at < 0 ? 0 : at + step));
        setActive(rows.indexOf(usable[next]));
    }
    function filter(text) {
        const query = text.trim().toLowerCase();
        for (const { option, row } of rows) {
            row.hidden = Boolean(query) && !`${label(option)} ${option.dataset.desc ?? ''}`.toLowerCase().includes(query);
        }
        list.querySelectorAll('ul[role="group"]').forEach((group) => {
            group.hidden = !group.querySelector('[role="option"]:not([hidden])');
        });
        const left = visible().length;
        empty.textContent = left ? '' : `Nothing matches “${text.trim()}”`;
        empty.hidden = Boolean(left);
        move('first');
    }
    // Listening only while open: tables re-render their selects, and a listener would keep each alive.
    function outside(event) {
        if (!wrap.contains(event.target))
            close(false);
    }
    function open() {
        if (isOpen() || select.disabled)
            return;
        document.addEventListener('pointerdown', outside);
        buildList();
        render();
        searchInput.value = '';
        filter(multiple ? field.value : '');
        pop.style.minWidth = `${wrap.getBoundingClientRect().width}px`;
        pop.showPopover();
        placeNear(pop, multiple ? wrap : trigger, 'bottom', 6, 'start');
        trigger.setAttribute('aria-expanded', 'true');
        const selected = rows.findIndex(({ option }) => option.selected);
        if (selected >= 0 && !multiple)
            setActive(selected);
        if (!search.hidden)
            searchInput.focus();
    }
    function close(refocus = true) {
        if (!isOpen())
            return;
        document.removeEventListener('pointerdown', outside);
        pop.hidePopover();
        trigger.setAttribute('aria-expanded', 'false');
        trigger.removeAttribute('aria-activedescendant');
        if (refocus)
            trigger.focus();
    }
    function choose(option) {
        if (option.disabled)
            return;
        if (multiple) {
            option.selected = !option.selected;
            field.value = '';
        }
        else if (option.selected) {
            close();
            return;
        }
        else {
            option.selected = true;
        }
        render();
        select.dispatchEvent(new Event('input', { bubbles: true }));
        select.dispatchEvent(new Event('change', { bubbles: true }));
        if (multiple)
            filter('');
        else
            close();
    }
    function typeAhead(char) {
        const now = performance.now();
        typed = now - typedAt > TYPEAHEAD_MS ? char : typed + char;
        typedAt = now;
        const usable = rows.filter(({ option }) => !option.disabled);
        const start = Math.max(0, usable.findIndex((r) => rows.indexOf(r) === active) + (typed.length === 1 ? 1 : 0));
        const ordered = [...usable.slice(start), ...usable.slice(0, start)];
        const hit = ordered.find(({ option }) => label(option).toLowerCase().startsWith(typed.toLowerCase()));
        if (hit)
            setActive(rows.indexOf(hit));
    }
    function onKey(event) {
        const printable = event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey;
        if (!isOpen()) {
            if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(event.key) && !(multiple && event.key === ' ')) {
                event.preventDefault();
                open();
                if (multiple)
                    move(event.key === 'ArrowUp' ? 'last' : 'first');
            }
            else if (printable && !multiple) {
                open();
                if (search.hidden)
                    typeAhead(event.key);
                else {
                    searchInput.value = event.key;
                    filter(event.key);
                }
                event.preventDefault();
            }
            else if (multiple && event.key === 'Backspace' && !field.value) {
                const last = select.selectedOptions[select.selectedOptions.length - 1];
                if (last)
                    choose(last);
            }
            return;
        }
        switch (event.key) {
            case 'ArrowDown':
                event.preventDefault();
                move(1);
                break;
            case 'ArrowUp':
                event.preventDefault();
                if (event.altKey)
                    close();
                else
                    move(-1);
                break;
            case 'Home':
                if (search.hidden) {
                    event.preventDefault();
                    move('first');
                }
                break;
            case 'End':
                if (search.hidden) {
                    event.preventDefault();
                    move('last');
                }
                break;
            case 'PageDown':
                event.preventDefault();
                move(10);
                break;
            case 'PageUp':
                event.preventDefault();
                move(-10);
                break;
            case 'Enter':
                event.preventDefault();
                if (rows[active])
                    choose(rows[active].option);
                break;
            case 'Escape':
                event.preventDefault();
                event.stopPropagation();
                close();
                break;
            case 'Tab':
                if (!multiple && rows[active])
                    choose(rows[active].option);
                close(false);
                break;
            case ' ':
                if (search.hidden && !multiple) {
                    event.preventDefault();
                    if (rows[active])
                        choose(rows[active].option);
                }
                break;
            default:
                if (printable && search.hidden && !multiple) {
                    typeAhead(event.key);
                    // Spent on the list: the editor's own keys leave it alone.
                    event.preventDefault();
                }
        }
    }
    trigger.addEventListener('keydown', onKey);
    searchInput.addEventListener('keydown', onKey);
    searchInput.addEventListener('input', () => filter(searchInput.value));
    if (multiple) {
        field.addEventListener('input', () => { open(); filter(field.value); });
        field.addEventListener('blur', () => close(false));
    }
    else {
        trigger.addEventListener('click', () => (isOpen() ? close() : open()));
    }
    // A label pointed at the native select focuses the visible control instead.
    select.addEventListener('focus', () => trigger.focus());
    select.addEventListener('change', render);
    new MutationObserver(() => {
        if (isOpen())
            buildList();
        render();
    }).observe(select, { childList: true, subtree: true, attributes: true,
        attributeFilter: ['selected', 'disabled', 'label', 'data-desc', 'data-reason'] });
    enhanced.set(select, { render });
    buildList();
    render();
}
//# sourceMappingURL=select.js.map