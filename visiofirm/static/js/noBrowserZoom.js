"use strict";
/**
 * No page zoom from Ctrl+scroll, a pinch, or Ctrl with +, - or 0, on any
 * page: in the editors Ctrl+scroll sizes the brush and a stray page zoom
 * throws the canvas out of scale, and the other pages follow so the app
 * behaves the same everywhere. The browser's menu still zooms the page.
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