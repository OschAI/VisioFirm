/** Put text on the clipboard. On a page served over plain http, browsers have no `navigator.clipboard`: the old way does it there. */
export async function copyText(text: string): Promise<void> {
    // Not there on such a page, whatever its type says.
    const clipboard: Clipboard | undefined = navigator.clipboard;
    if (clipboard) {
        await clipboard.writeText(text);
        return;
    }
    const field = document.createElement('textarea');
    field.value = text;
    field.readOnly = true;
    field.style.cssText = 'position: fixed; opacity: 0';
    const focused = document.activeElement;
    // A page under an open dialog cannot be selected in: the field goes into it.
    (focused?.closest('dialog') ?? document.body).append(field);
    field.select();
    const copied = document.execCommand('copy');
    field.remove();
    if (focused instanceof HTMLElement) focused.focus();
    if (!copied) throw new Error('The browser did not allow it. Select the text and copy it by hand.');
}
