"use strict";
/**
 * Ctrl+scroll and Ctrl with +, - or 0 are VisioFirm's own (canvas zoom, brush
 * size), so the browser's page zoom does not take them on any page. Its menu
 * still zooms the page.
 */
window.addEventListener('wheel', (e) => {
    if (e.ctrlKey)
        e.preventDefault();
}, { passive: false });
window.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && ['+', '=', '-', '_', '0'].includes(e.key))
        e.preventDefault();
});
//# sourceMappingURL=noBrowserZoom.js.map