/** The label search box of both editors, over their `.class-tag` buttons. */
/** Show only the labels whose name contains the search text. */
export function filterLabels(input, tags) {
    const search = input.value.trim().toLowerCase();
    for (const tag of tags)
        tag.hidden = !(tag.dataset.class ?? '').toLowerCase().includes(search);
}
/**
 * Type to filter, Enter picks the first match, Escape clears. `tags` is a
 * function because the image editor rebuilds its buttons.
 */
export function bindLabelSearch(input, tags, pick) {
    const filter = () => filterLabels(input, tags());
    input.addEventListener('input', filter);
    input.addEventListener('keydown', event => {
        if (event.key === 'Enter') {
            const first = tags().find(tag => !tag.hidden);
            if (first)
                pick(first);
            input.blur();
        }
        else if (event.key === 'Escape') {
            input.value = '';
            filter();
            input.blur();
        }
    });
}
//# sourceMappingURL=labelSearch.js.map